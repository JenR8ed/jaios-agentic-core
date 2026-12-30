"""Local-first SQLite WAL + append-only JSONL audit store (ADR-0004, contract-freeze 6.2)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from uuid import UUID

from jaios_core.contracts.models import (
    ApprovalRequest,
    ApprovalStatus,
    AuditEvent,
    StepExecution,
    Task,
    WorkflowRun,
)
from jaios_core.storage.ports import resolve_state_dir

DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS tasks (
      task_id        TEXT PRIMARY KEY,
      correlation_id TEXT NOT NULL,
      schema_version TEXT NOT NULL,
      workflow_name  TEXT NOT NULL,
      title          TEXT NOT NULL,
      workspace_root TEXT NOT NULL,
      payload_json   TEXT NOT NULL,
      created_at     TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_tasks_correlation_id ON tasks (correlation_id)",
    """
    CREATE TABLE IF NOT EXISTS workflow_runs (
      run_id              TEXT PRIMARY KEY,
      task_id             TEXT NOT NULL REFERENCES tasks (task_id),
      correlation_id      TEXT NOT NULL,
      schema_version      TEXT NOT NULL,
      workflow_name       TEXT NOT NULL,
      status              TEXT NOT NULL,
      runtime_adapter     TEXT NOT NULL,
      current_step_index  INTEGER NOT NULL DEFAULT 0,
      pending_approval_id TEXT,
      payload_json        TEXT NOT NULL,
      created_at          TEXT NOT NULL,
      updated_at          TEXT NOT NULL,
      completed_at        TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_runs_correlation_id ON workflow_runs (correlation_id)",
    "CREATE INDEX IF NOT EXISTS idx_runs_status ON workflow_runs (status)",
    """
    CREATE TABLE IF NOT EXISTS workflow_steps (
      run_id         TEXT NOT NULL REFERENCES workflow_runs (run_id),
      step_id        TEXT NOT NULL,
      correlation_id TEXT NOT NULL,
      step_index     INTEGER NOT NULL,
      name           TEXT NOT NULL,
      kind           TEXT NOT NULL,
      status         TEXT NOT NULL,
      attempt        INTEGER NOT NULL DEFAULT 0,
      started_at     TEXT,
      completed_at   TEXT,
      error_code     TEXT,
      payload_json   TEXT NOT NULL,
      PRIMARY KEY (run_id, step_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_steps_correlation_id ON workflow_steps (correlation_id)",
    """
    CREATE TABLE IF NOT EXISTS approval_requests (
      approval_id    TEXT PRIMARY KEY,
      run_id         TEXT NOT NULL REFERENCES workflow_runs (run_id),
      step_id        TEXT NOT NULL,
      correlation_id TEXT NOT NULL,
      schema_version TEXT NOT NULL,
      tool_name      TEXT NOT NULL,
      risk_tier      TEXT NOT NULL,
      action_hash    TEXT NOT NULL,
      status         TEXT NOT NULL,
      requested_at   TEXT NOT NULL,
      expires_at     TEXT NOT NULL,
      payload_json   TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_approvals_correlation_id ON approval_requests (correlation_id)",
    "CREATE INDEX IF NOT EXISTS idx_approvals_run_id ON approval_requests (run_id)",
    """
    CREATE TABLE IF NOT EXISTS approval_consumptions (
      approval_id TEXT PRIMARY KEY REFERENCES approval_requests (approval_id),
      consumed_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_events (
      event_id         TEXT PRIMARY KEY,
      correlation_id   TEXT NOT NULL,
      run_id           TEXT,
      task_id          TEXT,
      step_id          TEXT,
      schema_version   TEXT NOT NULL,
      event_type       TEXT NOT NULL,
      severity         TEXT NOT NULL,
      source_component TEXT NOT NULL,
      actor            TEXT NOT NULL,
      redacted         INTEGER NOT NULL CHECK (redacted = 1),
      timestamp        TEXT NOT NULL,
      payload_json     TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_audit_correlation_id ON audit_events (correlation_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_run_id ON audit_events (run_id)",
)


def _compact_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


class SqliteAuditStore:
    """Single-writer local SQLite WAL + append-only JSONL audit persistence."""

    def __init__(self, state_dir: Path | None = None, *, read_only: bool = False) -> None:
        self._state_dir = resolve_state_dir(state_dir)
        self._db_path = self._state_dir / "jaios.db"
        self._audit_jsonl_path = self._state_dir / "audit.jsonl"
        self._read_only = read_only

        if read_only:
            if not self._db_path.is_file():
                raise FileNotFoundError(f"State database does not exist: {self._db_path}")
            uri = f"file:{self._db_path.as_posix()}?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
        else:
            self._state_dir.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self._db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._initialize_schema()

    @property
    def state_dir(self) -> Path:
        return self._state_dir

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def audit_jsonl_path(self) -> Path:
        return self._audit_jsonl_path

    def close(self) -> None:
        self._conn.close()

    def _require_writable(self) -> None:
        if self._read_only:
            raise PermissionError("SqliteAuditStore opened in read-only mode")

    def _initialize_schema(self) -> None:
        with self._conn:
            for stmt in DDL_STATEMENTS:
                self._conn.execute(stmt)

    # --- RunStore ---

    def save_task(self, task: Task) -> None:
        self._require_writable()
        payload = task.to_contract_dict()
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO tasks (
                  task_id, correlation_id, schema_version, workflow_name,
                  title, workspace_root, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(task.task_id),
                    str(task.correlation_id),
                    task.schema_version,
                    task.workflow_name,
                    task.title,
                    task.workspace_root,
                    _compact_json(payload),
                    payload["created_at"],
                ),
            )

    def get_task(self, task_id: UUID) -> Task | None:
        row = self._conn.execute(
            "SELECT payload_json FROM tasks WHERE task_id = ?", (str(task_id),)
        ).fetchone()
        if row is None:
            return None
        return Task.model_validate_json(str(row["payload_json"]))

    def save_run(self, run: WorkflowRun) -> None:
        self._require_writable()
        payload = run.to_contract_dict()
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO workflow_runs (
                  run_id, task_id, correlation_id, schema_version, workflow_name,
                  status, runtime_adapter, current_step_index, pending_approval_id,
                  payload_json, created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(run.run_id),
                    str(run.task_id),
                    str(run.correlation_id),
                    run.schema_version,
                    run.workflow_name,
                    run.status,
                    run.runtime_adapter,
                    run.current_step_index if run.current_step_index is not None else 0,
                    str(run.pending_approval_id) if run.pending_approval_id is not None else None,
                    _compact_json(payload),
                    payload["created_at"],
                    payload["updated_at"],
                    payload.get("completed_at"),
                ),
            )
        self.save_steps(run)

    def get_run(self, run_id: UUID) -> WorkflowRun | None:
        row = self._conn.execute(
            "SELECT payload_json FROM workflow_runs WHERE run_id = ?", (str(run_id),)
        ).fetchone()
        if row is None:
            return None
        return WorkflowRun.model_validate_json(str(row["payload_json"]))

    def save_steps(self, run: WorkflowRun) -> None:
        self._require_writable()
        with self._conn:
            for idx, step in enumerate(run.steps):
                step_payload = step.to_contract_dict()
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO workflow_steps (
                      run_id, step_id, correlation_id, step_index, name, kind,
                      status, attempt, started_at, completed_at, error_code, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(run.run_id),
                        step.step_id,
                        str(run.correlation_id),
                        idx,
                        step.name,
                        step.kind,
                        step.status,
                        step.attempt,
                        step_payload.get("started_at"),
                        step_payload.get("completed_at"),
                        step.error_code,
                        _compact_json(step_payload),
                    ),
                )

    def list_steps(self, run_id: UUID) -> list[StepExecution]:
        rows = self._conn.execute(
            "SELECT payload_json FROM workflow_steps WHERE run_id = ? ORDER BY step_index ASC",
            (str(run_id),),
        ).fetchall()
        return [StepExecution.model_validate_json(str(r["payload_json"])) for r in rows]

    # --- ApprovalStore ---

    def save_approval(self, approval: ApprovalRequest) -> None:
        self._require_writable()
        payload = approval.to_contract_dict()
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO approval_requests (
                  approval_id, run_id, step_id, correlation_id, schema_version,
                  tool_name, risk_tier, action_hash, status, requested_at,
                  expires_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(approval.approval_id),
                    str(approval.run_id),
                    approval.step_id,
                    str(approval.correlation_id),
                    approval.schema_version,
                    approval.tool_name,
                    approval.risk_tier,
                    approval.action_hash,
                    approval.status,
                    payload["requested_at"],
                    payload["expires_at"],
                    _compact_json(payload),
                ),
            )

    def get_approval(self, approval_id: UUID) -> ApprovalRequest | None:
        row = self._conn.execute(
            "SELECT payload_json FROM approval_requests WHERE approval_id = ?",
            (str(approval_id),),
        ).fetchone()
        if row is None:
            return None
        return ApprovalRequest.model_validate_json(str(row["payload_json"]))

    def list_approvals_for_run(self, run_id: UUID) -> list[ApprovalRequest]:
        rows = self._conn.execute(
            "SELECT payload_json FROM approval_requests WHERE run_id = ? ORDER BY requested_at ASC",
            (str(run_id),),
        ).fetchall()
        return [ApprovalRequest.model_validate_json(str(r["payload_json"])) for r in rows]

    def update_approval_status(self, approval_id: UUID, status: ApprovalStatus) -> None:
        self._require_writable()
        existing = self.get_approval(approval_id)
        if existing is None:
            raise KeyError(f"ApprovalRequest not found: {approval_id}")
        updated = existing.model_copy(update={"status": status})
        self.save_approval(updated)

    def is_consumed(self, approval_id: UUID) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM approval_consumptions WHERE approval_id = ?",
            (str(approval_id),),
        ).fetchone()
        return row is not None

    def mark_consumed(self, approval_id: UUID, consumed_at_iso: str) -> bool:
        """Atomically record single-use consumption; returns False if already consumed."""
        self._require_writable()
        try:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO approval_consumptions (approval_id, consumed_at) VALUES (?, ?)",
                    (str(approval_id), consumed_at_iso),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    # --- AuditLogStore ---

    def append_event(self, event: AuditEvent) -> None:
        self._require_writable()
        if event.redacted is not True:
            raise ValueError("Refusing to persist unredacted AuditEvent")
        payload = event.to_contract_dict()
        line = _compact_json(payload)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO audit_events (
                  event_id, correlation_id, run_id, task_id, step_id,
                  schema_version, event_type, severity, source_component,
                  actor, redacted, timestamp, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(event.event_id),
                    str(event.correlation_id),
                    str(event.run_id) if event.run_id is not None else None,
                    str(event.task_id) if event.task_id is not None else None,
                    event.step_id,
                    event.schema_version,
                    event.event_type,
                    event.severity,
                    event.source_component,
                    event.actor,
                    1,
                    payload["timestamp"],
                    line,
                ),
            )
        with self._audit_jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def list_events(self, *, run_id: UUID | None = None) -> list[AuditEvent]:
        if run_id is not None:
            rows = self._conn.execute(
                "SELECT payload_json FROM audit_events WHERE run_id = ? ORDER BY rowid ASC",
                (str(run_id),),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT payload_json FROM audit_events ORDER BY rowid ASC"
            ).fetchall()
        return [AuditEvent.model_validate_json(str(r["payload_json"])) for r in rows]
