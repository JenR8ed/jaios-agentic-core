"""Deterministic synchronous WorkflowRunner with budgets, cancellation, retries, and approvals."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError

from jaios_core.audit.emitter import AuditEmitter, default_utc_now
from jaios_core.contracts.models import (
    ApprovalRequest,
    BudgetUsage,
    RunBudgets,
    RunError,
    RunVerification,
    StepExecution,
    Task,
    UntrustedInput,
    VerificationCheck,
    WorkflowRun,
)
from jaios_core.contracts.validation import (
    validate_against_raw_schema,
    validate_payload_against_schema,
)
from jaios_core.policy.approvals import DEFAULT_ENVIRONMENT, ApprovalEvaluator
from jaios_core.policy.engine import PolicyEngine
from jaios_core.runtime.errors import (
    RETRYABLE_ERROR_CODES,
    JaiosRuntimeError,
    RuntimeErrorCode,
)
from jaios_core.runtime.port import (
    AgentRuntime,
    ProposedToolCall,
    RuntimeRequest,
    RuntimeResponse,
    ToolResultEnvelope,
)
from jaios_core.storage.sqlite_store import SqliteAuditStore
from jaios_core.tools.registry import ToolRegistry
from jaios_core.workflow.architecture_summary import (
    ARCHITECTURE_SUMMARY_OUTPUT_SCHEMA,
    WORKFLOW_ARCHITECTURE_SUMMARY,
    build_architecture_summary_steps,
    collect_workspace_inventory,
)
from jaios_core.workflow.state_machine import (
    TERMINAL_RUN_STATES,
    WorkflowStateMachine,
)

ApprovalProvider = Callable[[ApprovalRequest], ApprovalRequest | None]


@dataclass(frozen=True)
class RunOutcome:
    run: WorkflowRun
    structured_output: dict[str, Any] | None = None


class WorkflowRunner:
    """Synchronous local M0.1 workflow orchestrator with injectable seams (U-3, U-5, U-6)."""

    def __init__(
        self,
        *,
        store: SqliteAuditStore,
        runtime: AgentRuntime,
        registry: ToolRegistry,
        utc_now: Callable[[], datetime] = default_utc_now,
        monotonic_clock: Callable[[], float] = time.monotonic,
        cancel_check: Callable[[], bool] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        environment: str = DEFAULT_ENVIRONMENT,
        scrub_pii: bool = False,
    ) -> None:
        self._store = store
        self._runtime = runtime
        self._registry = registry
        self._utc_now = utc_now
        self._monotonic = monotonic_clock
        self._cancel_check = cancel_check or (lambda: False)
        self._sleep = sleep_fn or (lambda _secs: None)
        self._environment = environment

        self._audit = AuditEmitter(store, utc_now=utc_now, scrub_pii=scrub_pii)
        self._approvals = ApprovalEvaluator(store, self._audit, utc_now=utc_now)
        self._policy = PolicyEngine(
            manifests=registry.manifests(),
            audit=self._audit,
            approvals=self._approvals,
            environment=environment,
        )
        self._sm = WorkflowStateMachine(store, self._audit, utc_now=utc_now)

    @property
    def audit(self) -> AuditEmitter:
        return self._audit

    @property
    def state_machine(self) -> WorkflowStateMachine:
        return self._sm

    @property
    def policy(self) -> PolicyEngine:
        return self._policy

    @property
    def approvals(self) -> ApprovalEvaluator:
        return self._approvals

    def validate_and_accept_task(self, payload: Task | dict[str, Any]) -> Task:
        """Validate Task against task.schema.json + Pydantic; emit task.rejected on fail."""
        raw: dict[str, Any]
        if isinstance(payload, Task):
            raw = payload.to_contract_dict()
        elif isinstance(payload, dict):
            raw = payload
        else:
            raw = {}

        corr_id = _extract_uuid_or_new(raw.get("correlation_id"))
        schema_errors = validate_payload_against_schema(raw, "task")
        if schema_errors:
            self._audit.emit(
                correlation_id=corr_id,
                event_type="task.rejected",
                severity="warning",
                source_component="jaios-agentic-core.workflow.runner",
                actor="jaios-runner",
                summary="Task intake rejected: schema validation failed.",
                metadata={"error_count": len(schema_errors), "error_code": "VALIDATION_ERROR"},
            )
            raise JaiosRuntimeError(
                RuntimeErrorCode.VALIDATION_ERROR,
                f"Task failed schema validation ({len(schema_errors)} error(s)).",
                retryable=False,
            )

        try:
            task = Task.model_validate(raw)
        except ValidationError as exc:
            self._audit.emit(
                correlation_id=corr_id,
                event_type="task.rejected",
                severity="warning",
                source_component="jaios-agentic-core.workflow.runner",
                actor="jaios-runner",
                summary="Task intake rejected: model validation failed.",
                metadata={"error_code": "VALIDATION_ERROR"},
            )
            raise JaiosRuntimeError(
                RuntimeErrorCode.VALIDATION_ERROR,
                "Task failed Pydantic validation.",
                retryable=False,
            ) from exc

        self._store.save_task(task)
        self._audit.emit(
            correlation_id=task.correlation_id,
            task_id=task.task_id,
            event_type="task.accepted",
            severity="info",
            source_component="jaios-agentic-core.workflow.runner",
            actor="jaios-runner",
            summary=f"Accepted task '{task.title}' for workflow '{task.workflow_name}'.",
            metadata={"workflow_name": task.workflow_name, "source": task.source},
        )
        return task

    def run_task(
        self,
        task_input: Task | dict[str, Any],
        *,
        budgets: RunBudgets | None = None,
        approval_provider: ApprovalProvider | None = None,
        step_idempotent: bool = True,
        step_max_retries: int = 0,
        custom_steps: list[StepExecution] | None = None,
        output_schema: dict[str, Any] | None = None,
    ) -> RunOutcome:
        """Execute a validated task synchronously with full state, budget, and audit tracking."""
        task = self.validate_and_accept_task(task_input)

        if task.workflow_name != WORKFLOW_ARCHITECTURE_SUMMARY and custom_steps is None:
            raise JaiosRuntimeError(
                RuntimeErrorCode.VALIDATION_ERROR,
                f"Unknown workflow '{task.workflow_name}'. Only '{WORKFLOW_ARCHITECTURE_SUMMARY}' "
                "is registered in M0.1.",
                retryable=False,
            )

        effective_budgets = budgets or RunBudgets()
        usage = BudgetUsage()
        start_mono = self._monotonic()
        now = self._utc_now()
        run_id = uuid4()

        run = WorkflowRun(
            run_id=run_id,
            task_id=task.task_id,
            correlation_id=task.correlation_id,
            workflow_name=task.workflow_name,
            status="QUEUED",
            runtime_adapter=self._runtime.adapter_id,
            current_step_index=0,
            budgets=effective_budgets,
            budget_usage=usage,
            steps=[],
            created_at=now,
            updated_at=now,
        )
        self._store.save_run(run)

        if self._cancel_check():
            return RunOutcome(run=self._cancel_run(run, usage, start_mono))

        # QUEUED -> PLANNING
        run = self._sm.transition_run(run, "PLANNING")
        if self._cancel_check():
            return RunOutcome(run=self._cancel_run(run, usage, start_mono))

        steps = (
            list(custom_steps)
            if custom_steps is not None
            else build_architecture_summary_steps()
        )
        run = run.model_copy(update={"steps": steps, "updated_at": self._utc_now()})
        self._store.save_run(run)

        # PLANNING -> RUNNING
        run = self._sm.transition_run(run, "RUNNING")

        workspace_root = Path(task.workspace_root).resolve(strict=False)
        target_output_schema = output_schema or ARCHITECTURE_SUMMARY_OUTPUT_SCHEMA
        untrusted_inputs: list[UntrustedInput] = list(task.untrusted_inputs)
        final_output: dict[str, Any] | None = None

        for idx, step in enumerate(run.steps):
            if self._cancel_check():
                return RunOutcome(run=self._cancel_run(run, usage, start_mono))

            if step.kind == "verification":
                # Handled after loop in VERIFYING state.
                break

            budget_breach = self._check_budget(
                effective_budgets,
                usage,
                start_mono,
                add_step=1,
            )
            if budget_breach is not None:
                run = self._fail_budget(run, idx, usage, start_mono, budget_breach)
                return RunOutcome(run=run)

            usage = usage.model_copy(
                update={
                    "steps_executed": usage.steps_executed + 1,
                    "elapsed_seconds": max(0.0, self._monotonic() - start_mono),
                }
            )
            run = run.model_copy(update={"budget_usage": usage})
            run = self._sm.transition_step(run, idx, "RUNNING", increment_attempt=True)
            self._audit.emit(
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                task_id=run.task_id,
                step_id=step.step_id,
                event_type="step.started",
                severity="info",
                source_component="jaios-agentic-core.workflow.runner",
                actor="jaios-runner",
                summary=f"Started step '{step.step_id}'.",
                metadata={"step_kind": step.kind, "attempt": run.steps[idx].attempt},
            )

            if step.kind == "deterministic":
                inv_input = collect_workspace_inventory(workspace_root)
                untrusted_inputs.append(inv_input)
                run = self._sm.transition_step(
                    run,
                    idx,
                    "SUCCEEDED",
                    output_summary="Collected read-only workspace inventory.",
                )
                self._audit.emit(
                    correlation_id=run.correlation_id,
                    run_id=run.run_id,
                    task_id=run.task_id,
                    step_id=step.step_id,
                    event_type="step.completed",
                    severity="info",
                    source_component="jaios-agentic-core.workflow.runner",
                    actor="jaios-runner",
                    summary=f"Completed step '{step.step_id}'.",
                )
                continue

            if step.kind == "agent_call":
                run, usage, final_output, halted = self._execute_agent_step(
                    run=run,
                    step_index=idx,
                    workspace_root=workspace_root,
                    untrusted_inputs=tuple(untrusted_inputs),
                    output_schema=target_output_schema,
                    budgets=effective_budgets,
                    usage=usage,
                    start_mono=start_mono,
                    approval_provider=approval_provider,
                    idempotent=step_idempotent,
                    max_retries=step_max_retries,
                )
                if halted:
                    return RunOutcome(run=run)
                continue

        # Transition to VERIFYING
        if run.status in TERMINAL_RUN_STATES:
            return RunOutcome(run=run)

        wall_breach = self._check_budget(effective_budgets, usage, start_mono)
        if wall_breach is not None:
            last_idx = max(0, len(run.steps) - 1)
            run = self._fail_budget(run, last_idx, usage, start_mono, wall_breach)
            return RunOutcome(run=run)

        run = self._sm.transition_run(run, "VERIFYING")
        verify_idx = _find_verification_step_index(run.steps)
        if verify_idx is not None:
            if self._cancel_check():
                return RunOutcome(run=self._cancel_run(run, usage, start_mono))
            budget_breach = self._check_budget(effective_budgets, usage, start_mono, add_step=1)
            if budget_breach is not None:
                run = self._fail_budget(run, verify_idx, usage, start_mono, budget_breach)
                return RunOutcome(run=run)
            usage = usage.model_copy(
                update={
                    "steps_executed": usage.steps_executed + 1,
                    "elapsed_seconds": max(0.0, self._monotonic() - start_mono),
                }
            )
            run = run.model_copy(update={"budget_usage": usage})
            run = self._sm.transition_step(run, verify_idx, "RUNNING", increment_attempt=True)

        if self._cancel_check():
            return RunOutcome(run=self._cancel_run(run, usage, start_mono))

        checks: list[VerificationCheck] = []
        if final_output is None:
            checks.append(
                VerificationCheck(
                    name="structured_output_present",
                    passed=False,
                    details="Workflow produced no structured output.",
                )
            )
        else:
            out_errors = validate_against_raw_schema(final_output, target_output_schema)
            checks.append(
                VerificationCheck(
                    name="structured_output_schema_valid",
                    passed=not out_errors,
                    details="Valid against output_schema." if not out_errors else "; ".join(
                        out_errors[:3]
                    ),
                )
            )
            checks.append(
                VerificationCheck(
                    name="read_only_toolset_enforced",
                    passed=all(m.risk_tier == "read" for m in self._registry.manifest_tuple()),
                    details="All registered tools are read-only.",
                )
            )

        all_passed = all(c.passed for c in checks)
        elapsed_now = max(0.0, self._monotonic() - start_mono)
        usage = usage.model_copy(update={"elapsed_seconds": elapsed_now})
        run = run.model_copy(
            update={
                "verification": RunVerification(passed=all_passed, checks=checks),
                "budget_usage": usage,
            }
        )
        self._store.save_run(run)

        if all_passed:
            if verify_idx is not None:
                run = self._sm.transition_step(
                    run,
                    verify_idx,
                    "SUCCEEDED",
                    output_summary="All verification checks passed.",
                )
                self._audit.emit(
                    correlation_id=run.correlation_id,
                    run_id=run.run_id,
                    task_id=run.task_id,
                    step_id=run.steps[verify_idx].step_id,
                    event_type="step.completed",
                    severity="info",
                    source_component="jaios-agentic-core.workflow.runner",
                    actor="jaios-runner",
                    summary="Verification step succeeded.",
                )
            run = self._sm.transition_run(run, "COMPLETED")
            return RunOutcome(run=run, structured_output=final_output)

        if verify_idx is not None:
            run = self._sm.transition_step(
                run,
                verify_idx,
                "FAILED",
                error_code="VALIDATION_ERROR",
                error_message="Verification checks failed.",
            )
        run = self._sm.transition_run(
            run,
            "FAILED",
            error=RunError(code="VALIDATION_ERROR", message="Workflow verification failed."),
        )
        return RunOutcome(run=run, structured_output=final_output)

    def _execute_agent_step(
        self,
        *,
        run: WorkflowRun,
        step_index: int,
        workspace_root: Path,
        untrusted_inputs: tuple[UntrustedInput, ...],
        output_schema: dict[str, Any],
        budgets: RunBudgets,
        usage: BudgetUsage,
        start_mono: float,
        approval_provider: ApprovalProvider | None,
        idempotent: bool,
        max_retries: int,
    ) -> tuple[WorkflowRun, BudgetUsage, dict[str, Any] | None, bool]:
        step = run.steps[step_index]
        tool_results: list[ToolResultEnvelope] = []
        max_turns = max(2, budgets.max_tool_calls + 2)

        for _turn in range(max_turns):
            if self._cancel_check():
                return self._cancel_run(run, usage, start_mono), usage, None, True

            breach = self._check_budget(budgets, usage, start_mono)
            if breach is not None:
                failed_run = self._fail_budget(run, step_index, usage, start_mono, breach)
                return failed_run, usage, None, True

            request = RuntimeRequest(
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                step_id=step.step_id,
                trusted_instructions=(
                    "Inspect the workspace read-only using allowlisted tools and return a "
                    "valid structured JSON summary conforming to output_schema."
                ),
                untrusted_inputs=untrusted_inputs,
                tool_manifests=self._registry.manifest_tuple(),
                output_schema=output_schema,
                budgets=budgets,
                timeout_seconds=10,
                previous_tool_results=tuple(tool_results),
            )

            response, run, failed = self._invoke_runtime_with_retries(
                run=run,
                step_index=step_index,
                request=request,
                idempotent=idempotent,
                max_retries=max_retries,
            )
            if failed or response is None:
                return run, usage, None, True

            usage = usage.model_copy(
                update={
                    "total_tokens": usage.total_tokens + response.usage.total_tokens,
                    "estimated_cost_usd": round(
                        usage.estimated_cost_usd + response.usage.estimated_cost_usd, 6
                    ),
                    "elapsed_seconds": max(0.0, self._monotonic() - start_mono),
                }
            )
            run = run.model_copy(update={"budget_usage": usage})
            self._store.save_run(run)

            post_breach = self._check_budget(budgets, usage, start_mono)
            if post_breach is not None:
                return (
                    self._fail_budget(run, step_index, usage, start_mono, post_breach),
                    usage,
                    None,
                    True,
                )

            if response.kind == "structured_output":
                out = response.structured_output
                out_errors = (
                    validate_against_raw_schema(out, output_schema)
                    if out is not None
                    else ["<root>: structured_output is None"]
                )
                if out_errors:
                    err_msg = f"Runtime structured_output failed schema validation: {out_errors[0]}"
                    run = self._sm.transition_step(
                        run,
                        step_index,
                        "FAILED",
                        error_code=RuntimeErrorCode.VALIDATION_ERROR.value,
                        error_message=err_msg,
                    )
                    self._audit.emit(
                        correlation_id=run.correlation_id,
                        run_id=run.run_id,
                        task_id=run.task_id,
                        step_id=step.step_id,
                        event_type="step.failed",
                        severity="error",
                        source_component="jaios-agentic-core.workflow.runner",
                        actor="jaios-runner",
                        summary=err_msg,
                        metadata={"error_code": RuntimeErrorCode.VALIDATION_ERROR.value},
                    )
                    run = self._sm.transition_run(
                        run,
                        "FAILED",
                        error=RunError(
                            code=RuntimeErrorCode.VALIDATION_ERROR.value,
                            message=err_msg,
                        ),
                    )
                    return run, usage, None, True

                run = self._sm.transition_step(
                    run,
                    step_index,
                    "SUCCEEDED",
                    output_summary="Produced validated structured architecture summary.",
                )
                self._audit.emit(
                    correlation_id=run.correlation_id,
                    run_id=run.run_id,
                    task_id=run.task_id,
                    step_id=step.step_id,
                    event_type="step.completed",
                    severity="info",
                    source_component="jaios-agentic-core.workflow.runner",
                    actor="jaios-runner",
                    summary=f"Completed agent step '{step.step_id}'.",
                )
                return run, usage, out, False

            # Handle proposed tool calls
            for call in response.proposed_tool_calls:
                if self._cancel_check():
                    return self._cancel_run(run, usage, start_mono), usage, None, True

                tc_breach = self._check_budget(budgets, usage, start_mono, add_tool_call=1)
                if tc_breach is not None:
                    return (
                        self._fail_budget(run, step_index, usage, start_mono, tc_breach),
                        usage,
                        None,
                        True,
                    )

                usage = usage.model_copy(
                    update={
                        "tool_calls": usage.tool_calls + 1,
                        "elapsed_seconds": max(0.0, self._monotonic() - start_mono),
                    }
                )
                run = run.model_copy(update={"budget_usage": usage})
                self._store.save_run(run)

                run, envelope, halted = self._execute_proposed_tool(
                    run=run,
                    step_index=step_index,
                    call=call,
                    workspace_root=workspace_root,
                    approval_provider=approval_provider,
                    usage=usage,
                    start_mono=start_mono,
                )
                if halted:
                    return run, usage, None, True
                if envelope is not None:
                    tool_results.append(envelope)

        return (
            self._fail_budget(run, step_index, usage, start_mono, "max_tool_calls"),
            usage,
            None,
            True,
        )

    def _invoke_runtime_with_retries(
        self,
        *,
        run: WorkflowRun,
        step_index: int,
        request: RuntimeRequest,
        idempotent: bool,
        max_retries: int,
    ) -> tuple[RuntimeResponse | None, WorkflowRun, bool]:
        step = run.steps[step_index]
        attempts_allowed = (1 + max_retries) if idempotent else 1

        for attempt_num in range(1, attempts_allowed + 1):
            try:
                response = self._runtime.invoke(request)
                return response, run, False
            except Exception as exc:
                if isinstance(exc, JaiosRuntimeError):
                    err = exc
                else:
                    err = JaiosRuntimeError(
                        RuntimeErrorCode.PROVIDER_ERROR,
                        f"Runtime adapter raised {type(exc).__name__}.",
                    )

                can_retry = (
                    idempotent
                    and err.retryable
                    and err.code in RETRYABLE_ERROR_CODES
                    and attempt_num < attempts_allowed
                )
                if can_retry:
                    backoff_seconds = float(0.1 * (2 ** (attempt_num - 1)))
                    self._audit.emit(
                        correlation_id=run.correlation_id,
                        run_id=run.run_id,
                        task_id=run.task_id,
                        step_id=step.step_id,
                        event_type="step.failed",
                        severity="warning",
                        source_component="jaios-agentic-core.workflow.runner",
                        actor="jaios-runner",
                        summary=(
                            f"Transient error ({err.code.value}); "
                            f"retrying attempt {attempt_num + 1}."
                        ),
                        metadata={
                            "error_code": err.code.value,
                            "attempt": attempt_num,
                            "retrying": True,
                            "backoff_seconds": backoff_seconds,
                        },
                    )
                    self._sleep(backoff_seconds)
                    updated_steps = list(run.steps)
                    updated_steps[step_index] = updated_steps[step_index].model_copy(
                        update={"attempt": attempt_num + 1}
                    )
                    run = run.model_copy(update={"steps": updated_steps})
                    self._store.save_run(run)
                    continue

                run = self._sm.transition_step(
                    run,
                    step_index,
                    "FAILED",
                    error_code=err.code.value,
                    error_message=err.message,
                )
                self._audit.emit(
                    correlation_id=run.correlation_id,
                    run_id=run.run_id,
                    task_id=run.task_id,
                    step_id=step.step_id,
                    event_type="step.failed",
                    severity="error",
                    source_component="jaios-agentic-core.workflow.runner",
                    actor="jaios-runner",
                    summary=err.message,
                    metadata={
                        "error_code": err.code.value,
                        "attempt": attempt_num,
                        "retrying": False,
                    },
                )
                run = self._sm.transition_run(
                    run,
                    "FAILED",
                    error=RunError(code=err.code.value, message=err.message),
                )
                return None, run, True

        return None, run, True

    def _execute_proposed_tool(
        self,
        *,
        run: WorkflowRun,
        step_index: int,
        call: ProposedToolCall,
        workspace_root: Path,
        approval_provider: ApprovalProvider | None,
        usage: BudgetUsage,
        start_mono: float,
    ) -> tuple[WorkflowRun, ToolResultEnvelope | None, bool]:
        step = run.steps[step_index]
        decision = self._policy.evaluate_tool_call(
            tool_name=call.tool_name,
            arguments=call.arguments,
            workspace_root=workspace_root,
            correlation_id=run.correlation_id,
            run_id=run.run_id,
            task_id=run.task_id,
            step_id=step.step_id,
            actor=self._runtime.adapter_id,
        )

        if not decision.allowed and decision.error_code == RuntimeErrorCode.APPROVAL_REQUIRED.value:
            manifest = decision.manifest
            assert manifest is not None
            run = self._sm.transition_step(run, step_index, "AWAITING_APPROVAL")
            run = self._sm.transition_run(run, "AWAITING_APPROVAL")

            if self._cancel_check():
                return self._cancel_run(run, usage, start_mono), None, True

            if approval_provider is None:
                run = self._sm.transition_step(
                    run,
                    step_index,
                    "DENIED",
                    error_code=RuntimeErrorCode.APPROVAL_INVALID.value,
                    error_message="No approval supplied for approval-gated tool.",
                )
                run = self._sm.transition_run(
                    run,
                    "FAILED",
                    error=RunError(
                        code=RuntimeErrorCode.APPROVAL_INVALID.value,
                        message="No approval supplied for approval-gated tool.",
                    ),
                )
                return run, None, True

            from jaios_core.audit.redactor import redact_value
            from jaios_core.policy.approvals import compute_action_hash

            now = self._utc_now()
            req = ApprovalRequest(
                approval_id=uuid4(),
                run_id=run.run_id,
                step_id=step.step_id,
                correlation_id=run.correlation_id,
                tool_name=call.tool_name,
                risk_tier=(
                    manifest.risk_tier
                    if manifest.risk_tier != "read"
                    else "local_write"
                ),
                action_summary=f"Execute tool '{call.tool_name}'",
                redacted_arguments=(
                    redact_value(call.arguments)
                    if isinstance(call.arguments, dict)
                    else {}
                ),
                action_hash=compute_action_hash(
                    tool_name=call.tool_name,
                    arguments=call.arguments,
                    workspace_root=str(workspace_root.resolve(strict=False)),
                    tool_manifest_version=manifest.tool_version,
                    environment=self._environment,
                ),
                status="PENDING",
                requested_at=now,
                expires_at=now,
            )
            self._store.save_approval(req)
            run = run.model_copy(update={"pending_approval_id": req.approval_id})
            self._store.save_run(run)

            if self._cancel_check():
                return self._cancel_run(run, usage, start_mono), None, True

            supplied = approval_provider(req)
            if supplied is not None:
                self._store.save_approval(supplied)

            recheck = self._policy.evaluate_tool_call(
                tool_name=call.tool_name,
                arguments=call.arguments,
                workspace_root=workspace_root,
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                task_id=run.task_id,
                step_id=step.step_id,
                actor=self._runtime.adapter_id,
                approval=supplied,
            )
            if not recheck.allowed:
                # U-2 resolved: APPROVAL_INVALID transitions step -> DENIED and run -> FAILED.
                run = self._sm.transition_step(
                    run,
                    step_index,
                    "DENIED",
                    error_code=recheck.error_code or RuntimeErrorCode.APPROVAL_INVALID.value,
                    error_message=recheck.message or "Approval check failed.",
                )
                run = self._sm.transition_run(
                    run,
                    "FAILED",
                    error=RunError(
                        code=recheck.error_code or RuntimeErrorCode.APPROVAL_INVALID.value,
                        message=recheck.message or "Approval check failed.",
                    ),
                )
                return run, None, True

            run = self._sm.transition_step(run, step_index, "RUNNING")
            run = self._sm.transition_run(run, "RUNNING")
            decision = recheck

        if not decision.allowed:
            return (
                run,
                ToolResultEnvelope(
                    call_id=call.call_id,
                    tool_name=call.tool_name,
                    allowed=False,
                    result={
                        "allowed": False,
                        "error_code": decision.error_code or "POLICY_DENIED",
                        "message": decision.message or "Tool call denied by policy.",
                        "audit_event_id": (
                            str(decision.audit_event_id) if decision.audit_event_id else None
                        ),
                    },
                ),
                False,
            )

        manifest = decision.manifest
        assert manifest is not None
        tool_start = self._monotonic()
        try:
            raw_result = self._registry.execute(
                name=call.tool_name,
                arguments=call.arguments,
                workspace_root=workspace_root,
                audit=self._audit,
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                task_id=run.task_id,
                step_id=step.step_id,
                actor=self._runtime.adapter_id,
            )
            elapsed_tool = self._monotonic() - tool_start
            if elapsed_tool > manifest.timeout_seconds:
                raise TimeoutError(
                    f"Tool '{call.tool_name}' exceeded timeout_seconds={manifest.timeout_seconds}"
                )
        except TimeoutError as exc:
            err_msg = f"Tool '{call.tool_name}' timed out after {manifest.timeout_seconds}s."
            self._audit.emit(
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                task_id=run.task_id,
                step_id=step.step_id,
                event_type="tool.failed",
                severity="error",
                source_component="jaios-agentic-core.workflow.runner",
                actor="jaios-runner",
                summary=err_msg,
                metadata={"tool_name": call.tool_name, "error_code": "TIMEOUT"},
            )
            run = self._sm.transition_step(
                run,
                step_index,
                "FAILED",
                error_code=RuntimeErrorCode.TIMEOUT.value,
                error_message=err_msg,
            )
            run = self._sm.transition_run(
                run,
                "FAILED",
                error=RunError(code=RuntimeErrorCode.TIMEOUT.value, message=err_msg),
            )
            _ = exc
            return run, None, True

        allowed = bool(raw_result.get("allowed", True))
        return (
            run,
            ToolResultEnvelope(
                call_id=call.call_id,
                tool_name=call.tool_name,
                allowed=allowed,
                result=raw_result,
            ),
            False,
        )

    def _check_budget(
        self,
        budgets: RunBudgets,
        usage: BudgetUsage,
        start_mono: float,
        *,
        add_step: int = 0,
        add_tool_call: int = 0,
    ) -> str | None:
        if usage.steps_executed + add_step > budgets.max_steps:
            return "max_steps"
        if usage.tool_calls + add_tool_call > budgets.max_tool_calls:
            return "max_tool_calls"
        elapsed = max(0.0, self._monotonic() - start_mono)
        if elapsed > budgets.wall_clock_seconds:
            return "wall_clock_seconds"
        if usage.total_tokens > budgets.max_tokens:
            return "max_tokens"
        if usage.estimated_cost_usd > budgets.max_cost_usd:
            return "max_cost_usd"
        return None

    def _fail_budget(
        self,
        run: WorkflowRun,
        step_index: int,
        usage: BudgetUsage,
        start_mono: float,
        limit_name: str,
    ) -> WorkflowRun:
        elapsed = max(0.0, self._monotonic() - start_mono)
        usage = usage.model_copy(update={"elapsed_seconds": elapsed})
        run = run.model_copy(update={"budget_usage": usage})
        self._store.save_run(run)

        step_id: str | None = None
        if 0 <= step_index < len(run.steps):
            step = run.steps[step_index]
            step_id = step.step_id
            if step.status == "PENDING":
                run = self._sm.transition_step(run, step_index, "RUNNING", increment_attempt=True)
            if run.steps[step_index].status == "RUNNING":
                run = self._sm.transition_step(
                    run,
                    step_index,
                    "FAILED",
                    error_code=RuntimeErrorCode.BUDGET_EXCEEDED.value,
                    error_message=f"Budget ceiling '{limit_name}' exceeded.",
                )

        msg = f"WorkflowRun budget ceiling '{limit_name}' exceeded."
        self._audit.emit(
            correlation_id=run.correlation_id,
            run_id=run.run_id,
            task_id=run.task_id,
            step_id=step_id,
            event_type="budget.exceeded",
            severity="error",
            source_component="jaios-agentic-core.workflow.runner",
            actor="jaios-runner",
            summary=msg,
            metadata={
                "limit_name": limit_name,
                "error_code": RuntimeErrorCode.BUDGET_EXCEEDED.value,
            },
        )
        return self._sm.transition_run(
            run,
            "FAILED",
            error=RunError(code=RuntimeErrorCode.BUDGET_EXCEEDED.value, message=msg),
        )

    def _cancel_run(
        self,
        run: WorkflowRun,
        usage: BudgetUsage,
        start_mono: float,
    ) -> WorkflowRun:
        elapsed = max(0.0, self._monotonic() - start_mono)
        usage = usage.model_copy(update={"elapsed_seconds": elapsed})
        run = run.model_copy(update={"budget_usage": usage})

        for idx, step in enumerate(run.steps):
            if step.status in ("PENDING", "RUNNING", "AWAITING_APPROVAL"):
                run = self._sm.transition_step(
                    run,
                    idx,
                    "CANCELLED",
                    error_code=RuntimeErrorCode.CANCELLED.value,
                    error_message="Cancelled by owner kill switch.",
                )

        for approval in self._store.list_approvals_for_run(run.run_id):
            if approval.status == "PENDING":
                self._store.update_approval_status(approval.approval_id, "REVOKED")
                self._audit.emit(
                    correlation_id=run.correlation_id,
                    run_id=run.run_id,
                    task_id=run.task_id,
                    step_id=approval.step_id,
                    event_type="approval.revoked",
                    severity="warning",
                    source_component="jaios-agentic-core.workflow.runner",
                    actor="jaios-runner",
                    summary=f"Revoked pending approval {approval.approval_id} due to cancellation.",
                    metadata={"approval_id": str(approval.approval_id)},
                )

        run = self._sm.transition_run(
            run,
            "CANCELLED",
            error=RunError(
                code=RuntimeErrorCode.CANCELLED.value,
                message="Run cancelled by owner kill switch.",
            ),
            reason="owner_kill_switch",
        )
        self._audit.emit(
            correlation_id=run.correlation_id,
            run_id=run.run_id,
            task_id=run.task_id,
            event_type="run.cancelled",
            severity="warning",
            source_component="jaios-agentic-core.workflow.runner",
            actor="jaios-runner",
            summary="WorkflowRun cancelled by owner kill switch.",
            metadata={"error_code": RuntimeErrorCode.CANCELLED.value},
        )
        return run


def _extract_uuid_or_new(raw: object) -> UUID:
    if isinstance(raw, UUID):
        return raw
    if isinstance(raw, str):
        try:
            return UUID(raw)
        except ValueError:
            pass
    return uuid4()


def _find_verification_step_index(steps: list[StepExecution]) -> int | None:
    for idx, step in enumerate(steps):
        if step.kind == "verification":
            return idx
    return None
