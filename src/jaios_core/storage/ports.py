"""Storage repository protocols and XDG state directory resolution (DR-5, ADR-0004)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol
from uuid import UUID

from jaios_core.contracts.models import (
    ApprovalRequest,
    ApprovalStatus,
    AuditEvent,
    StepExecution,
    Task,
    WorkflowRun,
)


def resolve_state_dir(override: Path | None = None) -> Path:
    """Resolve JAIOS local state directory per DR-5 (XDG state dir + --state-dir override)."""
    if override is not None:
        return override.expanduser().resolve()
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    if xdg:
        return (Path(xdg).expanduser() / "jaios").resolve()
    return (Path.home() / ".local" / "state" / "jaios").resolve()


class RunStore(Protocol):
    def save_task(self, task: Task) -> None: ...

    def get_task(self, task_id: UUID) -> Task | None: ...

    def save_run(self, run: WorkflowRun) -> None: ...

    def get_run(self, run_id: UUID) -> WorkflowRun | None: ...

    def save_steps(self, run: WorkflowRun) -> None: ...

    def list_steps(self, run_id: UUID) -> list[StepExecution]: ...


class ApprovalStore(Protocol):
    def save_approval(self, approval: ApprovalRequest) -> None: ...

    def get_approval(self, approval_id: UUID) -> ApprovalRequest | None: ...

    def list_approvals_for_run(self, run_id: UUID) -> list[ApprovalRequest]: ...

    def update_approval_status(self, approval_id: UUID, status: ApprovalStatus) -> None: ...

    def is_consumed(self, approval_id: UUID) -> bool: ...

    def mark_consumed(self, approval_id: UUID, consumed_at_iso: str) -> bool: ...


class AuditLogStore(Protocol):
    def append_event(self, event: AuditEvent) -> None: ...

    def list_events(self, *, run_id: UUID | None = None) -> list[AuditEvent]: ...
