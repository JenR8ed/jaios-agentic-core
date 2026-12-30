"""Structured AuditEvent emitter enforcing mandatory redaction and schema validation."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from jaios_core.audit.redactor import redact_text, redact_value
from jaios_core.contracts.models import AuditEvent, AuditEventType, AuditSeverity
from jaios_core.storage.ports import AuditLogStore


def default_utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class AuditEmitter:
    """Redacts, constructs, and persists AuditEvents to the configured AuditLogStore."""

    def __init__(
        self,
        store: AuditLogStore,
        *,
        utc_now: Callable[[], datetime] = default_utc_now,
        scrub_pii: bool = False,
    ) -> None:
        self._store = store
        self._utc_now = utc_now
        self._scrub_pii = scrub_pii

    def emit(
        self,
        *,
        correlation_id: UUID,
        event_type: AuditEventType,
        severity: AuditSeverity,
        source_component: str,
        actor: str,
        summary: str | None = None,
        metadata: dict[str, Any] | None = None,
        run_id: UUID | None = None,
        task_id: UUID | None = None,
        step_id: str | None = None,
    ) -> AuditEvent:
        """Redact payload, force redacted=True, persist, and return the AuditEvent."""
        redacted_summary: str | None = None
        if summary is not None:
            redacted_summary = redact_text(summary, scrub_pii=self._scrub_pii)[:500]
        redacted_metadata = redact_value(metadata or {}, scrub_pii=self._scrub_pii)
        if not isinstance(redacted_metadata, dict):
            redacted_metadata = {}

        event = AuditEvent(
            event_id=uuid4(),
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            event_type=event_type,
            severity=severity,
            source_component=source_component,
            actor=actor,
            redacted=True,
            summary=redacted_summary,
            metadata=redacted_metadata,
            timestamp=self._utc_now(),
        )
        self._store.append_event(event)
        return event
