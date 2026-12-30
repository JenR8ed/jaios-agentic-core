"""Hand-written Pydantic v2 contract models aligned with schemas/v1/*.schema.json (DR-2)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION_V1 = Literal["1.0.0"]
SecretNameStr = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")]
ToolNameStr = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")]
Str256 = Annotated[str, Field(min_length=1, max_length=256)]
Str500 = Annotated[str, Field(min_length=1, max_length=500)]
Str1000 = Annotated[str, Field(min_length=1, max_length=1000)]

TaskSource = Literal[
    "cli",
    "vscode_extension",
    "web_command_center",
    "notion_webhook",
    "github_action",
    "fixture",
]
TaskPriority = Literal["low", "normal", "high", "critical"]
UntrustedOrigin = Literal["ocr", "webhook", "notion", "web", "email", "repo_file", "other"]

RunStatus = Literal[
    "QUEUED",
    "PLANNING",
    "RUNNING",
    "AWAITING_APPROVAL",
    "VERIFYING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]
StepKind = Literal["deterministic", "agent_call", "tool_call", "approval_gate", "verification"]
StepStatus = Literal[
    "PENDING",
    "RUNNING",
    "AWAITING_APPROVAL",
    "SUCCEEDED",
    "DENIED",
    "FAILED",
    "SKIPPED",
    "CANCELLED",
]

ToolTransport = Literal["local_python", "mcp_http", "mcp_stdio", "cli_allowlisted"]
RiskTier = Literal["read", "local_write", "external_write", "destructive"]
ApprovalRiskTier = Literal["local_write", "external_write", "destructive"]
ApprovalStatus = Literal["PENDING", "APPROVED", "REJECTED", "EXPIRED", "REVOKED"]
ApprovalDecisionOutcome = Literal["APPROVED", "REJECTED", "REVOKED"]

AuditEventType = Literal[
    "task.accepted",
    "task.rejected",
    "run.state_changed",
    "run.cancelled",
    "workflow.invalid_transition",
    "budget.exceeded",
    "step.started",
    "step.completed",
    "step.failed",
    "policy.allowed",
    "policy.denied",
    "policy.approval_required",
    "guardrail.flagged",
    "approval.granted",
    "approval.rejected",
    "approval.expired",
    "approval.revoked",
    "tool.executed",
    "tool.denied",
    "tool.failed",
    "deploy.logged",
]
AuditSeverity = Literal["info", "warning", "error", "critical"]

AssignmentIssuerRole = Literal["owner", "orchestrator"]
AgentRole = Literal["architect", "engineer", "qa", "devops", "research"]
NetworkPolicy = Literal["none", "read_only_allowlisted", "scoped_write"]
HumanApprovalAction = Literal[
    "commit",
    "push",
    "open_pr",
    "merge",
    "permission_expansion",
    "decision_promotion",
    "deploy",
    "destructive_action",
]
ExecutionStatus = Literal["not_started", "in_progress", "blocked", "completed"]
NextRole = Literal["owner", "architect", "engineer", "qa", "devops", "research", "none"]
VerifierActorRole = Literal["qa", "devops", "architect", "owner", "ci"]
GateId = Literal["G0", "G1", "G2", "G3", "G4", "M0.1", "custom"]
VerificationStatus = Literal["pass", "fail", "manual"]


class ContractModel(BaseModel):
    """Strict base model for all frozen JAIOS v1 contracts."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    _preserve_none_fields: ClassVar[frozenset[str]] = frozenset()

    def to_contract_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict matching Draft 2020-12 optional vs nullable rules."""
        result: dict[str, Any] = {}
        for field_name in type(self).model_fields:
            value = getattr(self, field_name)
            if value is None and field_name not in self._preserve_none_fields:
                continue
            result[field_name] = _serialize_value(value)
        return result


def _serialize_value(value: Any) -> Any:
    if isinstance(value, ContractModel):
        return value.to_contract_dict()
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _serialize_value(v) for k, v in value.items()}
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    return value


# ---------------------------------------------------------------------------
# 1. Task (schemas/v1/task.schema.json)
# ---------------------------------------------------------------------------


class UntrustedInput(ContractModel):
    label: str = Field(min_length=1, max_length=100)
    origin: UntrustedOrigin
    content: str = Field(max_length=50000)


class Task(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    task_id: UUID
    correlation_id: UUID
    workflow_name: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    source: TaskSource
    requested_by: str | None = Field(default=None, min_length=1, max_length=128)
    workspace_root: str = Field(min_length=1, max_length=512)
    priority: TaskPriority = "normal"
    inputs: dict[str, Any] = Field(default_factory=dict)
    untrusted_inputs: list[UntrustedInput] = Field(default_factory=list)
    dry_run: bool = False
    created_at: datetime


# ---------------------------------------------------------------------------
# 2. WorkflowRun (schemas/v1/workflow-run.schema.json)
# ---------------------------------------------------------------------------


class RunBudgets(ContractModel):
    max_steps: int = Field(default=20, ge=1)
    max_tool_calls: int = Field(default=25, ge=0)
    wall_clock_seconds: int = Field(default=60, ge=1)
    max_tokens: int = Field(default=0, ge=0)
    max_cost_usd: float = Field(default=0.0, ge=0.0)


class BudgetUsage(ContractModel):
    steps_executed: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    elapsed_seconds: float = Field(default=0.0, ge=0.0)
    total_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class StepExecution(ContractModel):
    step_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    kind: StepKind
    status: StepStatus
    started_at: datetime | None = None
    completed_at: datetime | None = None
    attempt: int = Field(default=0, ge=0)
    output_summary: str | None = Field(default=None, max_length=2000)
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=1000)


class VerificationCheck(ContractModel):
    name: str
    passed: bool
    details: str | None = Field(default=None, max_length=500)


class RunVerification(ContractModel):
    passed: bool
    checks: list[VerificationCheck]


class RunError(ContractModel):
    code: str = Field(max_length=64)
    message: str = Field(max_length=1000)


class WorkflowRun(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    run_id: UUID
    task_id: UUID
    correlation_id: UUID
    workflow_name: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    status: RunStatus
    runtime_adapter: str = "mock"
    current_step_index: int | None = Field(default=None, ge=0)
    pending_approval_id: UUID | None = None
    budgets: RunBudgets | None = None
    budget_usage: BudgetUsage | None = None
    steps: list[StepExecution]
    verification: RunVerification | None = None
    error: RunError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ---------------------------------------------------------------------------
# 3. ToolManifest (schemas/v1/tool-manifest.schema.json)
# ---------------------------------------------------------------------------


class ToolManifest(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    name: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    tool_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    description: str = Field(min_length=1, max_length=500)
    transport: ToolTransport
    provider_repo: str | None = Field(default=None, max_length=100)
    risk_tier: RiskTier
    requires_approval: bool
    idempotent: bool
    timeout_seconds: int = Field(ge=1, le=300)
    max_retries: int = Field(default=0, ge=0, le=5)
    workspace_confined: bool = True
    required_secret_names: list[SecretNameStr] = Field(default_factory=list)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_manifest_invariants(self) -> ToolManifest:
        if self.risk_tier in ("external_write", "destructive") and not self.requires_approval:
            raise ValueError(
                f"risk_tier '{self.risk_tier}' requires requires_approval=True"
            )
        return self


# ---------------------------------------------------------------------------
# 4. ApprovalRequest (schemas/v1/approval-request.schema.json)
# ---------------------------------------------------------------------------


class ApprovalDecision(ContractModel):
    decided_by: str = Field(min_length=1, max_length=128)
    decided_at: datetime
    outcome: ApprovalDecisionOutcome
    rationale: str | None = Field(default=None, max_length=1000)


class ApprovalRequest(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    approval_id: UUID
    run_id: UUID
    step_id: str = Field(min_length=1, max_length=64)
    correlation_id: UUID
    tool_name: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    risk_tier: ApprovalRiskTier
    action_summary: str = Field(min_length=1, max_length=1000)
    redacted_arguments: dict[str, Any] = Field(default_factory=dict)
    action_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: ApprovalStatus
    requested_at: datetime
    expires_at: datetime
    decision: ApprovalDecision | None = None


# ---------------------------------------------------------------------------
# 5. AuditEvent (schemas/v1/audit-event.schema.json)
# ---------------------------------------------------------------------------


class AuditEvent(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    event_id: UUID
    correlation_id: UUID
    run_id: UUID | None = None
    task_id: UUID | None = None
    step_id: str | None = Field(default=None, max_length=64)
    event_type: AuditEventType
    severity: AuditSeverity
    source_component: str = Field(min_length=1, max_length=100)
    actor: str = Field(min_length=1, max_length=128)
    redacted: Literal[True] = True
    summary: str | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime


# ---------------------------------------------------------------------------
# 6. AgentAssignment (schemas/v1/agent-assignment.schema.json)
# ---------------------------------------------------------------------------


class AssignmentInputRef(ContractModel):
    ref: str = Field(min_length=1, max_length=256)
    commit_sha: str | None = Field(default=None, pattern=r"^[a-f0-9]{7,40}$")
    notes: str | None = Field(default=None, max_length=500)


class AssignmentScope(ContractModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    base_branch: str = Field(default="main", min_length=1, max_length=128)
    base_commit_sha: str | None = Field(default=None, pattern=r"^[a-f0-9]{7,40}$")
    branch: str = Field(min_length=1, max_length=128)
    worktree: str | None = Field(default=None, max_length=256)
    files_in_scope: list[Str256] = Field(min_length=1)
    files_out_of_scope: list[Str256]


class AssignmentPermissions(ContractModel):
    tool_allowlist: list[ToolNameStr]
    risk_tiers_allowed: list[RiskTier] = Field(min_length=1)
    network: NetworkPolicy


class AssignmentBudgets(ContractModel):
    max_steps: int = Field(ge=1)
    max_tool_calls: int = Field(ge=0)
    wall_clock_seconds: int = Field(ge=1)
    max_tokens: int | None = Field(default=None, ge=0)
    max_cost_usd: float | None = Field(default=None, ge=0.0)


class AgentAssignment(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    assignment_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")
    correlation_id: UUID
    actor_role: AssignmentIssuerRole
    role: AgentRole
    objective: str = Field(min_length=1, max_length=1000)
    inputs: list[AssignmentInputRef]
    scope: AssignmentScope
    permissions: AssignmentPermissions
    budgets: AssignmentBudgets
    definition_of_done: list[Str500] = Field(min_length=1)
    dependencies: list[Str256] = Field(default_factory=list)
    stop_conditions: list[Str500] = Field(default_factory=list)
    human_approval_required_for: list[HumanApprovalAction] = Field(min_length=1)
    report_format: str = "ExecutionReport v1"
    created_at: datetime


# ---------------------------------------------------------------------------
# 7. ExecutionReport (schemas/v1/execution-report.schema.json)
# ---------------------------------------------------------------------------


class ReportProvenance(ContractModel):
    _preserve_none_fields: ClassVar[frozenset[str]] = frozenset({"commit_sha"})

    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    branch: str = Field(min_length=1, max_length=128)
    commit_sha: str | None = Field(pattern=r"^[a-f0-9]{7,40}$")
    contract_version: str = Field(min_length=1, max_length=64)
    prompt_version: str = Field(min_length=1, max_length=128)
    model_provider_version: str = Field(min_length=1, max_length=128)


class ReportFindings(ContractModel):
    verified_facts: list[Str1000]
    assumptions: list[Str1000]
    risks: list[Str1000]


class ReportWork(ContractModel):
    files_inspected: list[Str256]
    files_created: list[Str256]
    files_modified: list[Str256]


class ReportVerification(ContractModel):
    tests_executed: list[Str500]
    test_results: str = Field(max_length=2000)
    security_checks: list[Str500]
    outstanding_failures: list[Str500]
    evidence_refs: list[Str500]
    verification_result_id: UUID | None = None


class ReportDependencies(ContractModel):
    other_roles_required: list[Str256]
    decisions_required: list[Str1000]
    external_dependencies: list[Str500]


class ReportHandoff(ContractModel):
    deliverables: list[Str500]
    outstanding_work: list[Str500]
    recommended_next_role: NextRole
    human_approval_required: bool


class ReportBudget(ContractModel):
    wall_time: str = Field(min_length=1, max_length=64)
    tool_calls: int = Field(ge=0)
    tokens_or_cost: str = Field(max_length=128)


class ExecutionReport(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    correlation_id: UUID
    assignment_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")
    actor_role: AgentRole
    execution_status: ExecutionStatus
    provenance: ReportProvenance
    findings: ReportFindings
    work: ReportWork
    verification: ReportVerification
    dependencies: ReportDependencies
    handoff: ReportHandoff
    budget: ReportBudget
    redacted: Literal[True] = True
    created_at: datetime

    @model_validator(mode="after")
    def _validate_completed_evidence(self) -> ExecutionReport:
        if self.execution_status == "completed" and len(self.verification.evidence_refs) < 1:
            raise ValueError("execution_status='completed' requires at least one evidence_ref")
        return self


# ---------------------------------------------------------------------------
# 8. VerificationResult (schemas/v1/verification-result.schema.json)
# ---------------------------------------------------------------------------


class VerificationProvenance(ContractModel):
    repository: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    branch: str | None = Field(default=None, min_length=1, max_length=128)
    commit_sha: str | None = Field(default=None, pattern=r"^[a-f0-9]{7,40}$")
    tool: str | None = Field(default=None, min_length=1, max_length=64)
    platform: str | None = Field(default=None, min_length=1, max_length=64)


class VerificationSummary(ContractModel):
    pass_count: int = Field(alias="pass", ge=0)
    fail: int = Field(ge=0)
    manual: int = Field(ge=0)
    total: int = Field(ge=1)

    def to_contract_dict(self) -> dict[str, Any]:
        return {
            "pass": self.pass_count,
            "fail": self.fail,
            "manual": self.manual,
            "total": self.total,
        }


class VerificationCheckRecord(ContractModel):
    check_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")
    title: str = Field(min_length=1, max_length=200)
    status: VerificationStatus
    command: str | None = Field(default=None, max_length=500)
    exit_code: int | None = None
    summary: str = Field(min_length=1, max_length=1000)
    evidence_refs: list[Str500] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class VerificationResult(ContractModel):
    schema_version: SCHEMA_VERSION_V1 = "1.0.0"
    verification_id: UUID
    correlation_id: UUID
    assignment_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")
    actor_role: VerifierActorRole
    gate: GateId
    overall_status: VerificationStatus
    provenance: VerificationProvenance | None = None
    summary: VerificationSummary
    checks: list[VerificationCheckRecord] = Field(min_length=1)
    evidence_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    redacted: Literal[True] = True
    created_at: datetime


CONTRACT_MODEL_REGISTRY: dict[str, type[ContractModel]] = {
    "task": Task,
    "workflow-run": WorkflowRun,
    "tool-manifest": ToolManifest,
    "approval-request": ApprovalRequest,
    "audit-event": AuditEvent,
    "agent-assignment": AgentAssignment,
    "execution-report": ExecutionReport,
    "verification-result": VerificationResult,
}
