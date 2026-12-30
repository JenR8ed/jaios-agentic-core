"""HITL approval action_hash calculation (U-1) and single-use verification (U-2, U-3)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from jaios_core.audit.emitter import AuditEmitter, default_utc_now
from jaios_core.contracts.models import ApprovalRequest
from jaios_core.storage.ports import ApprovalStore

DEFAULT_ENVIRONMENT = "local"


def compute_action_hash(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    workspace_root: str,
    tool_manifest_version: str,
    environment: str = DEFAULT_ENVIRONMENT,
) -> str:
    """Compute pinned U-1 SHA-256 hex digest over the 5-element canonical JSON array."""
    payload = [
        tool_name,
        arguments,
        workspace_root,
        tool_manifest_version,
        environment,
    ]
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True)
class ApprovalCheckResult:
    allowed: bool
    error_code: str | None = None
    reason: str | None = None
    audit_event_id: UUID | None = None


class ApprovalEvaluator:
    """Validates single-use, unexpired, hash-bound ApprovalRequests (U-1, U-2, U-3)."""

    def __init__(
        self,
        store: ApprovalStore,
        audit: AuditEmitter,
        *,
        utc_now: Callable[[], datetime] = default_utc_now,
    ) -> None:
        self._store = store
        self._audit = audit
        self._utc_now = utc_now

    def verify_and_consume(
        self,
        *,
        approval: ApprovalRequest,
        tool_name: str,
        arguments: dict[str, Any],
        workspace_root: str,
        tool_manifest_version: str,
        environment: str = DEFAULT_ENVIRONMENT,
        actor: str = "jaios-policy",
    ) -> ApprovalCheckResult:
        """Verify status, expiration, 5-tuple hash, and single-use consumption; fail closed."""
        now = self._utc_now()

        if approval.status != "APPROVED":
            return self._deny_mismatch_or_invalid(
                approval=approval,
                tool_name=tool_name,
                reason=f"Approval status is '{approval.status}', expected 'APPROVED'.",
                reason_code="APPROVAL_NOT_APPROVED",
                actor=actor,
            )

        if now >= approval.expires_at:
            if self._store.get_approval(approval.approval_id) is not None:
                self._store.update_approval_status(approval.approval_id, "EXPIRED")
            event = self._audit.emit(
                correlation_id=approval.correlation_id,
                run_id=approval.run_id,
                step_id=approval.step_id,
                event_type="approval.expired",
                severity="warning",
                source_component="jaios-agentic-core.policy",
                actor=actor,
                summary=f"Approval {approval.approval_id} expired for tool '{tool_name}'.",
                metadata={
                    "approval_id": str(approval.approval_id),
                    "tool_name": tool_name,
                    "error_code": "APPROVAL_INVALID",
                },
            )
            return ApprovalCheckResult(
                allowed=False,
                error_code="APPROVAL_INVALID",
                reason="Approval has expired.",
                audit_event_id=event.event_id,
            )

        expected_hash = compute_action_hash(
            tool_name=tool_name,
            arguments=arguments,
            workspace_root=workspace_root,
            tool_manifest_version=tool_manifest_version,
            environment=environment,
        )
        if expected_hash != approval.action_hash:
            return self._deny_mismatch_or_invalid(
                approval=approval,
                tool_name=tool_name,
                reason="Approval action_hash mismatch: arguments or binding context mutated.",
                reason_code="ACTION_HASH_MISMATCH",
                actor=actor,
            )

        consumed_ok = self._store.mark_consumed(
            approval.approval_id,
            now.isoformat().replace("+00:00", "Z"),
        )
        if not consumed_ok:
            return self._deny_mismatch_or_invalid(
                approval=approval,
                tool_name=tool_name,
                reason="Approval has already been consumed (single-use replay rejected).",
                reason_code="APPROVAL_ALREADY_CONSUMED",
                actor=actor,
            )

        return ApprovalCheckResult(allowed=True)

    def _deny_mismatch_or_invalid(
        self,
        *,
        approval: ApprovalRequest,
        tool_name: str,
        reason: str,
        reason_code: str,
        actor: str,
    ) -> ApprovalCheckResult:
        policy_event = self._audit.emit(
            correlation_id=approval.correlation_id,
            run_id=approval.run_id,
            step_id=approval.step_id,
            event_type="policy.denied",
            severity="warning",
            source_component="jaios-agentic-core.policy",
            actor=actor,
            summary=reason,
            metadata={
                "approval_id": str(approval.approval_id),
                "tool_name": tool_name,
                "reason_code": reason_code,
                "error_code": "APPROVAL_INVALID",
            },
        )
        self._audit.emit(
            correlation_id=approval.correlation_id,
            run_id=approval.run_id,
            step_id=approval.step_id,
            event_type="tool.denied",
            severity="warning",
            source_component="jaios-agentic-core.policy",
            actor=actor,
            summary=f"Tool '{tool_name}' denied due to invalid approval.",
            metadata={
                "approval_id": str(approval.approval_id),
                "tool_name": tool_name,
                "reason_code": reason_code,
                "error_code": "APPROVAL_INVALID",
            },
        )
        return ApprovalCheckResult(
            allowed=False,
            error_code="APPROVAL_INVALID",
            reason=reason,
            audit_event_id=policy_event.event_id,
        )
