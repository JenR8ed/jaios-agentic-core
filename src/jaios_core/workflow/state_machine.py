"""Deterministic WorkflowRun and StepExecution state machines (contract-freeze.md Section 5)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from jaios_core.audit.emitter import AuditEmitter, default_utc_now
from jaios_core.contracts.models import RunError, RunStatus, StepStatus, WorkflowRun
from jaios_core.storage.ports import RunStore

WORKFLOW_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    "QUEUED": frozenset({"PLANNING", "FAILED", "CANCELLED"}),
    "PLANNING": frozenset({"RUNNING", "FAILED", "CANCELLED"}),
    "RUNNING": frozenset({"AWAITING_APPROVAL", "VERIFYING", "FAILED", "CANCELLED"}),
    "AWAITING_APPROVAL": frozenset({"RUNNING", "FAILED", "CANCELLED"}),
    "VERIFYING": frozenset({"COMPLETED", "FAILED", "CANCELLED"}),
    "COMPLETED": frozenset(),
    "FAILED": frozenset(),
    "CANCELLED": frozenset(),
}

STEP_TRANSITIONS: dict[StepStatus, frozenset[StepStatus]] = {
    "PENDING": frozenset({"RUNNING", "SKIPPED", "CANCELLED"}),
    "RUNNING": frozenset({"AWAITING_APPROVAL", "SUCCEEDED", "FAILED", "CANCELLED"}),
    "AWAITING_APPROVAL": frozenset({"RUNNING", "DENIED", "CANCELLED"}),
    "SUCCEEDED": frozenset(),
    "DENIED": frozenset(),
    "FAILED": frozenset(),
    "SKIPPED": frozenset(),
    "CANCELLED": frozenset(),
}

TERMINAL_RUN_STATES: frozenset[RunStatus] = frozenset({"COMPLETED", "FAILED", "CANCELLED"})
TERMINAL_STEP_STATES: frozenset[StepStatus] = frozenset(
    {"SUCCEEDED", "DENIED", "FAILED", "SKIPPED", "CANCELLED"}
)


class InvalidStateTransitionError(Exception):
    """Raised when a WorkflowRun or StepExecution transition is illegal."""

    def __init__(self, *, entity_type: str, from_state: str, to_state: str) -> None:
        super().__init__(f"Illegal {entity_type} transition: {from_state} -> {to_state}")
        self.entity_type = entity_type
        self.from_state = from_state
        self.to_state = to_state


class WorkflowStateMachine:
    """Enforces transition tables, persists state, and audits every transition attempt."""

    def __init__(
        self,
        store: RunStore,
        audit: AuditEmitter,
        *,
        utc_now: Callable[[], datetime] = default_utc_now,
    ) -> None:
        self._store = store
        self._audit = audit
        self._utc_now = utc_now

    def transition_run(
        self,
        run: WorkflowRun,
        target: RunStatus,
        *,
        actor: str = "jaios-runner",
        error: RunError | None = None,
        reason: str | None = None,
    ) -> WorkflowRun:
        """Transition a WorkflowRun or fail closed with workflow.invalid_transition."""
        allowed = WORKFLOW_TRANSITIONS[run.status]
        if target not in allowed:
            self._audit.emit(
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                task_id=run.task_id,
                event_type="workflow.invalid_transition",
                severity="warning",
                source_component="jaios-agentic-core.workflow.state_machine",
                actor=actor,
                summary=f"Illegal WorkflowRun transition rejected: {run.status} -> {target}.",
                metadata={
                    "entity_type": "workflow_run",
                    "from_state": run.status,
                    "to_state": target,
                },
            )
            raise InvalidStateTransitionError(
                entity_type="workflow_run",
                from_state=run.status,
                to_state=target,
            )

        now = self._utc_now()
        updates: dict[str, object] = {
            "status": target,
            "updated_at": now,
        }
        if target in TERMINAL_RUN_STATES:
            updates["completed_at"] = now
        if error is not None:
            updates["error"] = error

        updated = run.model_copy(update=updates)
        self._store.save_run(updated)

        meta: dict[str, object] = {
            "from_state": run.status,
            "to_state": target,
        }
        if reason:
            meta["reason"] = reason
        self._audit.emit(
            correlation_id=updated.correlation_id,
            run_id=updated.run_id,
            task_id=updated.task_id,
            event_type="run.state_changed",
            severity="info",
            source_component="jaios-agentic-core.workflow.state_machine",
            actor=actor,
            summary=f"WorkflowRun transitioned {run.status} -> {target}.",
            metadata=meta,
        )
        return updated

    def transition_step(
        self,
        run: WorkflowRun,
        step_index: int,
        target: StepStatus,
        *,
        actor: str = "jaios-runner",
        output_summary: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        increment_attempt: bool = False,
    ) -> WorkflowRun:
        """Transition a StepExecution or fail closed with workflow.invalid_transition."""
        step = run.steps[step_index]
        allowed = STEP_TRANSITIONS[step.status]
        if target not in allowed:
            self._audit.emit(
                correlation_id=run.correlation_id,
                run_id=run.run_id,
                task_id=run.task_id,
                step_id=step.step_id,
                event_type="workflow.invalid_transition",
                severity="warning",
                source_component="jaios-agentic-core.workflow.state_machine",
                actor=actor,
                summary=(
                    f"Illegal StepExecution transition rejected for '{step.step_id}': "
                    f"{step.status} -> {target}."
                ),
                metadata={
                    "entity_type": "step_execution",
                    "step_id": step.step_id,
                    "from_state": step.status,
                    "to_state": target,
                },
            )
            raise InvalidStateTransitionError(
                entity_type="step_execution",
                from_state=step.status,
                to_state=target,
            )

        now = self._utc_now()
        step_updates: dict[str, object] = {"status": target}
        if target == "RUNNING":
            if step.started_at is None:
                step_updates["started_at"] = now
            if increment_attempt:
                step_updates["attempt"] = step.attempt + 1
        if target in TERMINAL_STEP_STATES:
            step_updates["completed_at"] = now
        if output_summary is not None:
            step_updates["output_summary"] = output_summary[:2000]
        if error_code is not None:
            step_updates["error_code"] = error_code[:64]
        if error_message is not None:
            step_updates["error_message"] = error_message[:1000]

        new_steps = list(run.steps)
        new_steps[step_index] = step.model_copy(update=step_updates)
        updated = run.model_copy(
            update={
                "steps": new_steps,
                "current_step_index": step_index,
                "updated_at": now,
            }
        )
        self._store.save_run(updated)
        return updated
