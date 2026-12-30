"""State machine, U-1/U-2 approval verification, budgets, cancellation, retries, and U-5 timeout.

Covers QA-M01-20 through QA-M01-29.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from jaios_core.audit import AuditEmitter
from jaios_core.contracts import (
    ApprovalRequest,
    RunBudgets,
    RunStatus,
    StepExecution,
    StepStatus,
    Task,
    ToolManifest,
    WorkflowRun,
)
from jaios_core.policy import (
    DEFAULT_ENVIRONMENT,
    ApprovalEvaluator,
    compute_action_hash,
)
from jaios_core.runtime import (
    JaiosRuntimeError,
    MockAgentAdapter,
    ProposedToolCall,
    RuntimeErrorCode,
    RuntimeResponse,
    RuntimeUsage,
)
from jaios_core.storage import SqliteAuditStore
from jaios_core.tools import ToolRegistry, build_default_registry
from jaios_core.workflow import (
    InvalidStateTransitionError,
    WorkflowRunner,
    WorkflowStateMachine,
)
from tests.conftest import FakeClock


def _sample_task(workspace: Path, clock: FakeClock) -> Task:
    return Task(
        task_id=uuid4(),
        correlation_id=uuid4(),
        workflow_name="architecture-summary",
        title="Workflow test task",
        source="fixture",
        workspace_root=str(workspace.resolve()),
        created_at=clock.utc_now(),
    )


def _seed_run(
    store: SqliteAuditStore,
    task: Task,
    *,
    run_status: RunStatus,
    step_status: StepStatus = "PENDING",
    clock: FakeClock,
) -> WorkflowRun:
    store.save_task(task)
    run = WorkflowRun(
        run_id=uuid4(),
        task_id=task.task_id,
        correlation_id=task.correlation_id,
        workflow_name=task.workflow_name,
        status=run_status,
        runtime_adapter="mock",
        current_step_index=0,
        steps=[
            StepExecution(
                step_id="step-1",
                name="Test step",
                kind="agent_call",
                status=step_status,
            )
        ],
        created_at=clock.utc_now(),
        updated_at=clock.utc_now(),
    )
    store.save_run(run)
    return run


# --- QA-M01-20 & QA-M01-21: Illegal run & step state transitions ---


@pytest.mark.parametrize(
    ("from_state", "to_state"),
    [
        ("QUEUED", "COMPLETED"),
        ("QUEUED", "RUNNING"),
        ("PLANNING", "COMPLETED"),
        ("AWAITING_APPROVAL", "COMPLETED"),
        ("VERIFYING", "RUNNING"),
        ("COMPLETED", "RUNNING"),
        ("FAILED", "RUNNING"),
        ("CANCELLED", "PLANNING"),
    ],
)
def test_qa_m01_20_illegal_run_transitions_raise_and_audit(
    tmp_path: Path,
    sample_repo: Path,
    fake_clock: FakeClock,
    from_state: RunStatus,
    to_state: RunStatus,
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        audit = AuditEmitter(store, utc_now=fake_clock.utc_now)
        sm = WorkflowStateMachine(store, audit, utc_now=fake_clock.utc_now)
        run = _seed_run(
            store, _sample_task(sample_repo, fake_clock), run_status=from_state, clock=fake_clock
        )

        with pytest.raises(InvalidStateTransitionError):
            sm.transition_run(run, to_state)

        persisted = store.get_run(run.run_id)
        assert persisted is not None
        assert persisted.status == from_state

        events = store.list_events(run_id=run.run_id)
        assert any(
            e.event_type == "workflow.invalid_transition" and e.severity == "warning"
            for e in events
        )
    finally:
        store.close()


@pytest.mark.parametrize(
    ("from_state", "to_state"),
    [
        ("PENDING", "SUCCEEDED"),
        ("AWAITING_APPROVAL", "SUCCEEDED"),
        ("SUCCEEDED", "RUNNING"),
        ("DENIED", "RUNNING"),
        ("FAILED", "RUNNING"),
        ("SKIPPED", "RUNNING"),
        ("CANCELLED", "RUNNING"),
    ],
)
def test_qa_m01_21_illegal_step_transitions_raise_and_audit(
    tmp_path: Path,
    sample_repo: Path,
    fake_clock: FakeClock,
    from_state: StepStatus,
    to_state: StepStatus,
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        audit = AuditEmitter(store, utc_now=fake_clock.utc_now)
        sm = WorkflowStateMachine(store, audit, utc_now=fake_clock.utc_now)
        run = _seed_run(
            store,
            _sample_task(sample_repo, fake_clock),
            run_status="RUNNING",
            step_status=from_state,
            clock=fake_clock,
        )

        with pytest.raises(InvalidStateTransitionError):
            sm.transition_step(run, 0, to_state)

        persisted_steps = store.list_steps(run.run_id)
        assert persisted_steps[0].status == from_state
        events = store.list_events(run_id=run.run_id)
        assert any(e.event_type == "workflow.invalid_transition" for e in events)
    finally:
        store.close()


# --- QA-M01-22, QA-M01-23, QA-M01-24: Approvals (U-1, U-2, U-3) ---


def _build_approval_gated_registry() -> tuple[ToolRegistry, list[dict[str, Any]]]:
    """Fixture-only local_write tool (never shipped in build_default_registry)."""
    executed: list[dict[str, Any]] = []
    manifest = ToolManifest(
        schema_version="1.0.0",
        name="fixture_gated_action",
        tool_version="1.0.0",
        description="Fixture-only approval-gated tool for state-machine tests.",
        transport="local_python",
        risk_tier="local_write",
        requires_approval=True,
        idempotent=False,
        timeout_seconds=5,
        input_schema={
            "type": "object",
            "additionalProperties": False,
            "required": ["target", "mode"],
            "properties": {
                "target": {"type": "string"},
                "mode": {"type": "string"},
            },
        },
    )

    def _handler(**kwargs: Any) -> dict[str, Any]:
        executed.append(dict(kwargs["arguments"]))
        return {"ok": True}

    reg = build_default_registry()
    reg.register(manifest, _handler)
    return reg, executed


def test_qa_m01_22_expired_approval_past_and_exact_boundary_fails_run(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock
) -> None:
    reg, executed = _build_approval_gated_registry()
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        # Test exact boundary now_utc == expires_at and past now_utc > expires_at.
        for offset_seconds in (0, -60):
            script = [
                RuntimeResponse(
                    kind="tool_proposals",
                    proposed_tool_calls=(
                        ProposedToolCall(
                            call_id="c1",
                            tool_name="fixture_gated_action",
                            arguments={"target": "a.txt", "mode": "safe"},
                        ),
                    ),
                )
            ]
            runner = WorkflowRunner(
                store=store,
                runtime=MockAgentAdapter(script=script),
                registry=reg,
                utc_now=fake_clock.utc_now,
                monotonic_clock=fake_clock.monotonic,
            )

            def _supply_expired(
                req: ApprovalRequest, delta: int = offset_seconds
            ) -> ApprovalRequest:
                return req.model_copy(
                    update={
                        "status": "APPROVED",
                        "expires_at": fake_clock.utc_now() + timedelta(seconds=delta),
                    }
                )

            outcome = runner.run_task(
                _sample_task(sample_repo, fake_clock),
                approval_provider=_supply_expired,
            )
            assert outcome.run.status == "FAILED"  # U-2 resolved: FAILED, not CANCELLED
            assert outcome.run.error is not None
            assert outcome.run.error.code == "APPROVAL_INVALID"
            assert any(s.status == "DENIED" for s in outcome.run.steps)
            assert executed == []

            approvals = store.list_approvals_for_run(outcome.run.run_id)
            assert approvals[0].status == "EXPIRED"
            events = store.list_events(run_id=outcome.run.run_id)
            assert any(e.event_type == "approval.expired" for e in events)
    finally:
        store.close()


def test_qa_m01_23_five_tuple_action_hash_canonical_and_mismatch_denials(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock
) -> None:
    # Verify exact U-1 canonical JSON array SHA-256 digest & key-order equivalence.
    args_a = {"b": 2, "a": 1}
    args_b = {"a": 1, "b": 2}
    ws = str(sample_repo.resolve())
    expected_canonical = json.dumps(
        ["fixture_gated_action", args_a, ws, "1.0.0", DEFAULT_ENVIRONMENT],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    expected_digest = hashlib.sha256(expected_canonical).hexdigest()

    h1 = compute_action_hash(
        tool_name="fixture_gated_action",
        arguments=args_a,
        workspace_root=ws,
        tool_manifest_version="1.0.0",
    )
    h2 = compute_action_hash(
        tool_name="fixture_gated_action",
        arguments=args_b,
        workspace_root=ws,
        tool_manifest_version="1.0.0",
        environment="local",
    )
    assert h1 == expected_digest
    assert h1 == h2

    # Mutate each of the 5 elements one at a time -> must fail closed with APPROVAL_INVALID.
    mutations: list[dict[str, Any]] = [
        {"tool_name": "other_tool"},
        {"arguments": {"a": 1, "b": 999}},
        {"workspace_root": ws + "/other"},
        {"tool_manifest_version": "2.0.0"},
        {"environment": "production"},
    ]
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        audit = AuditEmitter(store, utc_now=fake_clock.utc_now)
        evaluator = ApprovalEvaluator(store, audit, utc_now=fake_clock.utc_now)
        task = _sample_task(sample_repo, fake_clock)
        run = _seed_run(
            store,
            task,
            run_status="AWAITING_APPROVAL",
            step_status="AWAITING_APPROVAL",
            clock=fake_clock,
        )

        for mut in mutations:
            approval = ApprovalRequest(
                approval_id=uuid4(),
                run_id=run.run_id,
                step_id="step-1",
                correlation_id=run.correlation_id,
                tool_name="fixture_gated_action",
                risk_tier="local_write",
                action_summary="Test approval",
                action_hash=h1,
                status="APPROVED",
                requested_at=fake_clock.utc_now(),
                expires_at=fake_clock.utc_now() + timedelta(minutes=5),
            )
            store.save_approval(approval)

            params: dict[str, Any] = {
                "tool_name": "fixture_gated_action",
                "arguments": args_a,
                "workspace_root": ws,
                "tool_manifest_version": "1.0.0",
                "environment": "local",
            }
            params.update(mut)
            res = evaluator.verify_and_consume(approval=approval, **params)
            assert res.allowed is False
            assert res.error_code == "APPROVAL_INVALID"

        events = store.list_events(run_id=run.run_id)
        policy_denials = [e for e in events if e.event_type == "policy.denied"]
        tool_denials = [e for e in events if e.event_type == "tool.denied"]
        assert len(policy_denials) == 5
        assert len(tool_denials) == 5
    finally:
        store.close()


def test_qa_m01_24_revoked_rejected_and_replay_approvals_fail_closed(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        audit = AuditEmitter(store, utc_now=fake_clock.utc_now)
        evaluator = ApprovalEvaluator(store, audit, utc_now=fake_clock.utc_now)
        task = _sample_task(sample_repo, fake_clock)
        run = _seed_run(
            store,
            task,
            run_status="AWAITING_APPROVAL",
            step_status="AWAITING_APPROVAL",
            clock=fake_clock,
        )
        ws = str(sample_repo.resolve())
        args = {"target": "a.txt", "mode": "safe"}
        valid_hash = compute_action_hash(
            tool_name="fixture_gated_action",
            arguments=args,
            workspace_root=ws,
            tool_manifest_version="1.0.0",
        )

        # (a) REVOKED and REJECTED fail closed.
        for bad_status in ("REVOKED", "REJECTED"):
            req = ApprovalRequest(
                approval_id=uuid4(),
                run_id=run.run_id,
                step_id="step-1",
                correlation_id=run.correlation_id,
                tool_name="fixture_gated_action",
                risk_tier="local_write",
                action_summary="Test",
                action_hash=valid_hash,
                status=bad_status,  # type: ignore[arg-type]
                requested_at=fake_clock.utc_now(),
                expires_at=fake_clock.utc_now() + timedelta(minutes=5),
            )
            store.save_approval(req)
            res = evaluator.verify_and_consume(
                approval=req,
                tool_name="fixture_gated_action",
                arguments=args,
                workspace_root=ws,
                tool_manifest_version="1.0.0",
            )
            assert res.allowed is False
            assert res.error_code == "APPROVAL_INVALID"

        # (b) Valid single-use approval succeeds once, then replay is rejected.
        single = ApprovalRequest(
            approval_id=uuid4(),
            run_id=run.run_id,
            step_id="step-1",
            correlation_id=run.correlation_id,
            tool_name="fixture_gated_action",
            risk_tier="local_write",
            action_summary="Single use",
            action_hash=valid_hash,
            status="APPROVED",
            requested_at=fake_clock.utc_now(),
            expires_at=fake_clock.utc_now() + timedelta(minutes=5),
        )
        store.save_approval(single)
        first = evaluator.verify_and_consume(
            approval=single,
            tool_name="fixture_gated_action",
            arguments=args,
            workspace_root=ws,
            tool_manifest_version="1.0.0",
        )
        assert first.allowed is True

        replay = evaluator.verify_and_consume(
            approval=single,
            tool_name="fixture_gated_action",
            arguments=args,
            workspace_root=ws,
            tool_manifest_version="1.0.0",
        )
        assert replay.allowed is False
        assert replay.error_code == "APPROVAL_INVALID"
    finally:
        store.close()


# --- QA-M01-25 & QA-M01-26: Budget exhaustion across all 5 ceilings ---


def test_qa_m01_25_step_and_tool_call_budget_exhaustion(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        # (a) max_steps=1 on 3-step workflow
        runner_steps = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(),
            registry=build_default_registry(),
            utc_now=fake_clock.utc_now,
            monotonic_clock=fake_clock.monotonic,
        )
        out_steps = runner_steps.run_task(
            _sample_task(sample_repo, fake_clock),
            budgets=RunBudgets(max_steps=1, max_tool_calls=10, wall_clock_seconds=60),
        )
        assert out_steps.run.status == "FAILED"
        assert out_steps.run.error is not None
        assert out_steps.run.error.code == "BUDGET_EXCEEDED"
        assert any(s.error_code == "BUDGET_EXCEEDED" for s in out_steps.run.steps)
        assert any(
            e.event_type == "budget.exceeded" and e.severity == "error"
            for e in store.list_events(run_id=out_steps.run.run_id)
        )

        # (b) max_tool_calls=1 when adapter proposes 2 tool calls
        script = [
            RuntimeResponse(
                kind="tool_proposals",
                proposed_tool_calls=(
                    ProposedToolCall(
                        call_id="c1",
                        tool_name="read_workspace_file",
                        arguments={"path": "README.md"},
                    ),
                    ProposedToolCall(
                        call_id="c2",
                        tool_name="read_workspace_file",
                        arguments={"path": "docs/README.md"},
                    ),
                ),
            )
        ]
        runner_tools = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=script),
            registry=build_default_registry(),
            utc_now=fake_clock.utc_now,
            monotonic_clock=fake_clock.monotonic,
        )
        out_tools = runner_tools.run_task(
            _sample_task(sample_repo, fake_clock),
            budgets=RunBudgets(max_steps=10, max_tool_calls=1, wall_clock_seconds=60),
        )
        assert out_tools.run.status == "FAILED"
        assert out_tools.run.error is not None
        assert out_tools.run.error.code == "BUDGET_EXCEEDED"
        assert any(
            e.event_type == "budget.exceeded"
            for e in store.list_events(run_id=out_tools.run.run_id)
        )
    finally:
        store.close()


def test_qa_m01_26_wall_clock_token_and_cost_budget_exhaustion(
    tmp_path: Path, sample_repo: Path
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        # (a) wall_clock_seconds via injectable FakeClock (U-3)
        clock = FakeClock()

        class _ClockAdvancingAdapter:
            @property
            def adapter_id(self) -> str:
                return "mock"

            def invoke(self, _request: Any) -> RuntimeResponse:
                clock.advance(61.0)
                return RuntimeResponse(
                    kind="structured_output",
                    structured_output={
                        "repository_name": "sample_repo",
                        "files_inspected": [],
                        "top_level_directories": [],
                        "key_components": [],
                        "summary": "late",
                        "read_only_verified": True,
                    },
                )

        runner_wall = WorkflowRunner(
            store=store,
            runtime=_ClockAdvancingAdapter(),
            registry=build_default_registry(),
            utc_now=clock.utc_now,
            monotonic_clock=clock.monotonic,
        )
        out_wall = runner_wall.run_task(
            _sample_task(sample_repo, clock),
            budgets=RunBudgets(wall_clock_seconds=60),
        )
        assert out_wall.run.status == "FAILED"
        assert out_wall.run.error is not None
        assert out_wall.run.error.code == "BUDGET_EXCEEDED"
        assert any(
            e.event_type == "budget.exceeded"
            and e.metadata.get("limit_name") == "wall_clock_seconds"
            for e in store.list_events(run_id=out_wall.run.run_id)
        )

        # (b) max_tokens exceeded
        clock2 = FakeClock()
        token_script = [
            RuntimeResponse(
                kind="structured_output",
                structured_output={
                    "repository_name": "sample_repo",
                    "files_inspected": [],
                    "top_level_directories": [],
                    "key_components": [],
                    "summary": "ok",
                    "read_only_verified": True,
                },
                usage=RuntimeUsage(total_tokens=11, input_tokens=6, output_tokens=5),
            )
        ]
        runner_tok = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=token_script),
            registry=build_default_registry(),
            utc_now=clock2.utc_now,
            monotonic_clock=clock2.monotonic,
        )
        out_tok = runner_tok.run_task(
            _sample_task(sample_repo, clock2),
            budgets=RunBudgets(max_tokens=10),
        )
        assert out_tok.run.status == "FAILED"
        assert out_tok.run.error is not None
        assert out_tok.run.error.code == "BUDGET_EXCEEDED"

        # (c) max_cost_usd exceeded
        cost_script = [
            RuntimeResponse(
                kind="structured_output",
                structured_output={
                    "repository_name": "sample_repo",
                    "files_inspected": [],
                    "top_level_directories": [],
                    "key_components": [],
                    "summary": "ok",
                    "read_only_verified": True,
                },
                usage=RuntimeUsage(estimated_cost_usd=0.02),
            )
        ]
        runner_cost = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=cost_script),
            registry=build_default_registry(),
            utc_now=clock2.utc_now,
            monotonic_clock=clock2.monotonic,
        )
        out_cost = runner_cost.run_task(
            _sample_task(sample_repo, clock2),
            budgets=RunBudgets(max_cost_usd=0.01),
        )
        assert out_cost.run.status == "FAILED"
        assert out_cost.run.error is not None
        assert out_cost.run.error.code == "BUDGET_EXCEEDED"
    finally:
        store.close()


# --- QA-M01-27: Cancellation from EVERY non-terminal state (U-6) ---


@pytest.mark.parametrize(
    "cancel_at_state",
    ["QUEUED", "PLANNING", "RUNNING", "AWAITING_APPROVAL", "VERIFYING"],
)
def test_qa_m01_27_cancellation_from_every_non_terminal_state(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock, cancel_at_state: str
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / f"state_{cancel_at_state}")
    try:
        cancelled = False

        if cancel_at_state == "AWAITING_APPROVAL":
            reg, _ = _build_approval_gated_registry()
            script = [
                RuntimeResponse(
                    kind="tool_proposals",
                    proposed_tool_calls=(
                        ProposedToolCall(
                            call_id="c1",
                            tool_name="fixture_gated_action",
                            arguments={"target": "a.txt", "mode": "safe"},
                        ),
                    ),
                )
            ]
            runtime: Any = MockAgentAdapter(script=script)
        else:
            reg = build_default_registry()
            runtime = MockAgentAdapter()

        # Trigger cancellation deterministically via U-6 cancel_check at target state.
        call_count = 0

        def _cancel_check() -> bool:
            nonlocal call_count, cancelled
            call_count += 1
            if (
                (cancel_at_state == "QUEUED" and call_count >= 1)
                or (cancel_at_state == "PLANNING" and call_count >= 2)
                or (cancel_at_state == "RUNNING" and call_count >= 3)
            ):
                cancelled = True
            elif cancel_at_state == "AWAITING_APPROVAL":
                # Cancel after approval request is persisted in PENDING state.
                if store._conn.execute("SELECT COUNT(*) FROM approval_requests").fetchone()[0] > 0:
                    cancelled = True
            elif cancel_at_state == "VERIFYING":
                # Cancel once run enters VERIFYING.
                rows = store._conn.execute("SELECT status FROM workflow_runs").fetchall()
                if any(r[0] == "VERIFYING" for r in rows):
                    cancelled = True
            return cancelled

        runner = WorkflowRunner(
            store=store,
            runtime=runtime,
            registry=reg,
            utc_now=fake_clock.utc_now,
            monotonic_clock=fake_clock.monotonic,
            cancel_check=_cancel_check,
        )
        outcome = runner.run_task(
            _sample_task(sample_repo, fake_clock),
            approval_provider=(lambda req: req) if cancel_at_state == "AWAITING_APPROVAL" else None,
        )

        assert outcome.run.status == "CANCELLED"
        for s in outcome.run.steps:
            assert s.status in ("SUCCEEDED", "CANCELLED")
        events = store.list_events(run_id=outcome.run.run_id)
        assert any(e.event_type == "run.cancelled" and e.severity == "warning" for e in events)

        if cancel_at_state == "AWAITING_APPROVAL":
            approvals = store.list_approvals_for_run(outcome.run.run_id)
            assert len(approvals) == 1
            assert approvals[0].status == "REVOKED"
            assert any(e.event_type == "approval.revoked" for e in events)
    finally:
        store.close()


# --- QA-M01-28: Retries (idempotent vs non-idempotent) & slow-tool timeout seam (U-5) ---


def test_qa_m01_28_retry_invariants_and_slow_tool_timeout_seam(
    tmp_path: Path, sample_repo: Path
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        clock = FakeClock()
        valid_out = RuntimeResponse(
            kind="structured_output",
            structured_output={
                "repository_name": "sample_repo",
                "files_inspected": [],
                "top_level_directories": [],
                "key_components": [],
                "summary": "recovered after retries",
                "read_only_verified": True,
            },
        )

        # (a) Idempotent step retries transient TIMEOUT up to max_retries=2 and succeeds.
        retry_script: list[RuntimeResponse | Exception] = [
            JaiosRuntimeError(RuntimeErrorCode.TIMEOUT, "transient timeout 1"),
            JaiosRuntimeError(RuntimeErrorCode.PROVIDER_ERROR, "transient provider err 2"),
            valid_out,
        ]
        runner_ok = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=retry_script),
            registry=build_default_registry(),
            utc_now=clock.utc_now,
            monotonic_clock=clock.monotonic,
        )
        out_ok = runner_ok.run_task(
            _sample_task(sample_repo, clock),
            step_idempotent=True,
            step_max_retries=2,
        )
        assert out_ok.run.status == "COMPLETED"
        retry_events = [
            e
            for e in store.list_events(run_id=out_ok.run.run_id)
            if e.event_type == "step.failed" and e.metadata.get("retrying") is True
        ]
        assert len(retry_events) == 2
        assert all("backoff_seconds" in e.metadata for e in retry_events)

        # (b) Non-idempotent step performs ZERO retries even on transient TIMEOUT.
        no_retry_script: list[RuntimeResponse | Exception] = [
            JaiosRuntimeError(RuntimeErrorCode.TIMEOUT, "transient timeout"),
            valid_out,
        ]
        runner_non_idem = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=no_retry_script),
            registry=build_default_registry(),
            utc_now=clock.utc_now,
            monotonic_clock=clock.monotonic,
        )
        out_non_idem = runner_non_idem.run_task(
            _sample_task(sample_repo, clock),
            step_idempotent=False,
            step_max_retries=2,
        )
        assert out_non_idem.run.status == "FAILED"
        assert out_non_idem.run.error is not None
        assert out_non_idem.run.error.code == "TIMEOUT"
        assert not any(
            e.metadata.get("retrying") is True
            for e in store.list_events(run_id=out_non_idem.run.run_id)
        )

        # (c) U-5 slow-tool test double exceeding manifest.timeout_seconds -> TIMEOUT + tool.failed.
        slow_reg = ToolRegistry()
        slow_manifest = ToolManifest(
            schema_version="1.0.0",
            name="slow_read_double",
            tool_version="1.0.0",
            description="U-5 slow tool test double.",
            transport="local_python",
            risk_tier="read",
            requires_approval=False,
            idempotent=True,
            timeout_seconds=10,
            input_schema={"type": "object", "additionalProperties": False},
        )

        def _slow_handler(**_kwargs: Any) -> dict[str, Any]:
            clock.advance(11.0)
            return {"ok": True}

        slow_reg.register(slow_manifest, _slow_handler)
        slow_script = [
            RuntimeResponse(
                kind="tool_proposals",
                proposed_tool_calls=(
                    ProposedToolCall(call_id="s1", tool_name="slow_read_double", arguments={}),
                ),
            )
        ]
        runner_slow = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=slow_script),
            registry=slow_reg,
            utc_now=clock.utc_now,
            monotonic_clock=clock.monotonic,
        )
        out_slow = runner_slow.run_task(_sample_task(sample_repo, clock))
        assert out_slow.run.status == "FAILED"
        assert out_slow.run.error is not None
        assert out_slow.run.error.code == "TIMEOUT"
        assert any(
            e.event_type == "tool.failed" for e in store.list_events(run_id=out_slow.run.run_id)
        )
    finally:
        store.close()


# --- QA-M01-29: Runtime structured_output schema validation ---


def test_qa_m01_29_invalid_runtime_structured_output_fails_closed(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        bad_script = [
            RuntimeResponse(
                kind="structured_output",
                structured_output={"bogus": "violates output_schema"},
            )
        ]
        runner = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=bad_script),
            registry=build_default_registry(),
            utc_now=fake_clock.utc_now,
            monotonic_clock=fake_clock.monotonic,
        )
        outcome = runner.run_task(_sample_task(sample_repo, fake_clock))
        assert outcome.run.status == "FAILED"
        assert outcome.run.error is not None
        assert outcome.run.error.code == "VALIDATION_ERROR"
        assert outcome.structured_output is None
        assert any(
            e.event_type == "step.failed" for e in store.list_events(run_id=outcome.run.run_id)
        )
    finally:
        store.close()
