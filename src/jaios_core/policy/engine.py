"""Core Policy Engine: default-deny tool registry, risk-tier gating, and audit emission."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from jaios_core.audit.emitter import AuditEmitter
from jaios_core.contracts.models import ApprovalRequest, ToolManifest
from jaios_core.contracts.validation import validate_against_raw_schema
from jaios_core.policy.approvals import DEFAULT_ENVIRONMENT, ApprovalEvaluator


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    error_code: str | None = None
    message: str | None = None
    audit_event_id: UUID | None = None
    manifest: ToolManifest | None = None


class PolicyEngine:
    """Enforces default-deny allowlisting, manifest schema validation, and HITL approvals."""

    def __init__(
        self,
        *,
        manifests: dict[str, ToolManifest],
        audit: AuditEmitter,
        approvals: ApprovalEvaluator | None = None,
        environment: str = DEFAULT_ENVIRONMENT,
    ) -> None:
        self._manifests = dict(manifests)
        self._audit = audit
        self._approvals = approvals
        self._environment = environment

    def evaluate_tool_call(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        workspace_root: Path,
        correlation_id: UUID,
        run_id: UUID | None = None,
        task_id: UUID | None = None,
        step_id: str | None = None,
        actor: str = "jaios-policy",
        approval: ApprovalRequest | None = None,
    ) -> PolicyDecision:
        """Evaluate whether a proposed tool call may execute; emit audit events on denial."""
        manifest = self._manifests.get(tool_name)
        if manifest is None:
            return self._deny(
                tool_name=tool_name,
                error_code="POLICY_DENIED",
                reason_code="UNKNOWN_TOOL",
                message=f"Tool '{tool_name}' is not registered in the allowlist.",
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
            )

        schema_errors = validate_against_raw_schema(arguments, manifest.input_schema)
        if schema_errors:
            return self._deny(
                tool_name=tool_name,
                error_code="VALIDATION_ERROR",
                reason_code="INVALID_TOOL_ARGUMENTS",
                message=f"Tool '{tool_name}' arguments failed schema validation.",
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
                extra_metadata={"validation_error_count": len(schema_errors)},
            )

        needs_approval = manifest.requires_approval or manifest.risk_tier != "read"
        if needs_approval:
            if approval is None:
                event = self._audit.emit(
                    correlation_id=correlation_id,
                    run_id=run_id,
                    task_id=task_id,
                    step_id=step_id,
                    event_type="policy.approval_required",
                    severity="warning",
                    source_component="jaios-agentic-core.policy",
                    actor=actor,
                    summary=f"Tool '{tool_name}' requires human approval.",
                    metadata={
                        "tool_name": tool_name,
                        "risk_tier": manifest.risk_tier,
                    },
                )
                return PolicyDecision(
                    allowed=False,
                    error_code="APPROVAL_REQUIRED",
                    message=f"Tool '{tool_name}' requires human approval before execution.",
                    audit_event_id=event.event_id,
                    manifest=manifest,
                )

            if self._approvals is None:
                return self._deny(
                    tool_name=tool_name,
                    error_code="APPROVAL_INVALID",
                    reason_code="APPROVAL_EVALUATOR_UNCONFIGURED",
                    message="Approval evaluator is not configured.",
                    correlation_id=correlation_id,
                    run_id=run_id,
                    task_id=task_id,
                    step_id=step_id,
                    actor=actor,
                )

            check = self._approvals.verify_and_consume(
                approval=approval,
                tool_name=tool_name,
                arguments=arguments,
                workspace_root=str(workspace_root.resolve(strict=False)),
                tool_manifest_version=manifest.tool_version,
                environment=self._environment,
                actor=actor,
            )
            if not check.allowed:
                return PolicyDecision(
                    allowed=False,
                    error_code=check.error_code or "APPROVAL_INVALID",
                    message=check.reason or "Approval check failed.",
                    audit_event_id=check.audit_event_id,
                    manifest=manifest,
                )

        return PolicyDecision(allowed=True, manifest=manifest)

    def _deny(
        self,
        *,
        tool_name: str,
        error_code: str,
        reason_code: str,
        message: str,
        correlation_id: UUID,
        run_id: UUID | None,
        task_id: UUID | None,
        step_id: str | None,
        actor: str,
        extra_metadata: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        meta: dict[str, Any] = {
            "tool_name": tool_name,
            "reason_code": reason_code,
            "error_code": error_code,
        }
        if extra_metadata:
            meta.update(extra_metadata)

        policy_event = self._audit.emit(
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            event_type="policy.denied",
            severity="warning",
            source_component="jaios-agentic-core.policy",
            actor=actor,
            summary=message,
            metadata=meta,
        )
        self._audit.emit(
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            event_type="tool.denied",
            severity="warning",
            source_component="jaios-agentic-core.policy",
            actor=actor,
            summary=message,
            metadata=meta,
        )
        return PolicyDecision(
            allowed=False,
            error_code=error_code,
            message=message,
            audit_event_id=policy_event.event_id,
        )
