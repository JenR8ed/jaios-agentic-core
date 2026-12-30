# JAIOS Initial Contracts & Lifecycle States (`v1`)

**Document Status:** Phase 0 Baseline  
**Schema Standard:** JSON Schema Draft 2020-12 (`schemas/v1/*.schema.json`)  
**Phase 1 Target Binding:** Python 3.12+ Pydantic v2 (`src/jaios_core/contracts/`), validated against these JSON Schemas by automated contract tests.

---

## 1. Contract Versioning & Compatibility Rules

1. **Explicit `schema_version`:** Every persisted or exchanged contract carries `"schema_version": "1.0.0"` (SemVer).
2. **Additive minor changes only within `v1`:** Optional fields may be added in `1.x.0`; removing fields, renaming fields, or narrowing enums requires a new major namespace (`schemas/v2/`).
3. **Strict envelopes (`additionalProperties: false`):** Unknown top-level properties are rejected at intake so typos and drift fail deterministically.
4. **Correlation ID propagation:** Every `WorkflowRun`, `StepExecution`, `ApprovalRequest`, and `AuditEvent` MUST carry the same `correlation_id` (UUID v4/v7) originating at `Task` intake, enabling end-to-end trace reconstruction across local CLI runs, Python core logs, and Notion audit records.
5. **No secrets or raw PII in contracts:** Contracts carry sanitized metadata and bounded previews; secret values, raw credentials, and unredacted PII are prohibited (see [Workspace Boundary Policy](../security/workspace-boundary-policy.md)).

---

## 2. Canonical `v1` Contract Catalog

| Contract | Schema File | Primary Purpose | Phase 1 Python Model |
|---|---|---|---|
| **Task** | [`schemas/v1/task.schema.json`](../../schemas/v1/task.schema.json) | Validated unit of work submitted via CLI, VS Code, Web Command Center, or webhook trigger. | `jaios_core.contracts.Task` |
| **WorkflowRun** | [`schemas/v1/workflow-run.schema.json`](../../schemas/v1/workflow-run.schema.json) | Deterministic execution record tracking overall run status, ordered step executions, timestamps, and verification outcome. | `jaios_core.contracts.WorkflowRun` |
| **ToolManifest** | [`schemas/v1/tool-manifest.schema.json`](../../schemas/v1/tool-manifest.schema.json) | Declarative capability & risk-tier contract for local and MCP tools (supersedes `jenr8ed-ai-os/mcp/tool-registry.json` v0.2). | `jaios_core.contracts.ToolManifest` |
| **ApprovalRequest** | [`schemas/v1/approval-request.schema.json`](../../schemas/v1/approval-request.schema.json) | Explicit human-in-the-loop (HITL) approval request, preview payload, expiration TTL, and operator decision record. | `jaios_core.contracts.ApprovalRequest` |
| **AuditEvent** | [`schemas/v1/audit-event.schema.json`](../../schemas/v1/audit-event.schema.json) | Append-only structured audit record emitted on every state transition, policy decision, approval, tool execution, or deployment event. | `jaios_core.contracts.AuditEvent` |

---

## 3. Lifecycle State Machines & Legal Transitions

### 3.1 `WorkflowRun` States

| State | Terminal? | Description | Allowed Next States |
|---|---|---|---|
| `QUEUED` | No | Task passed intake validation; run created with `correlation_id`. | `PLANNING`, `CANCELLED`, `FAILED` |
| `PLANNING` | No | Deterministic workflow definition resolved into ordered steps. | `RUNNING`, `FAILED`, `CANCELLED` |
| `RUNNING` | No | Active deterministic step execution in progress. | `AWAITING_APPROVAL`, `VERIFYING`, `FAILED`, `CANCELLED` |
| `AWAITING_APPROVAL` | No | Execution paused at HITL gate awaiting operator decision on an `ApprovalRequest`. | `RUNNING`, `CANCELLED`, `FAILED` |
| `VERIFYING` | No | All steps completed; post-conditions, schema checks, and invariants running. | `COMPLETED`, `FAILED` |
| `COMPLETED` | **Yes** | Run finished and passed all verification checks. | *(none)* |
| `FAILED` | **Yes** | Run terminated due to validation error, policy denial, guardrail block, timeout, or verification failure. | *(none)* |
| `CANCELLED` | **Yes** | Run halted by operator rejection, approval expiration, or explicit cancellation. | *(none)* |

**Invariant:** Illegal state transitions (e.g., `QUEUED -> COMPLETED`, `AWAITING_APPROVAL -> COMPLETED`, or any transition out of a terminal state) MUST raise a deterministic `InvalidStateTransitionError` in Phase 1 and emit an `audit` warning event.

### 3.2 `StepExecution` States

| State | Terminal? | Description | Allowed Next States |
|---|---|---|---|
| `PENDING` | No | Planned step not yet started. | `RUNNING`, `SKIPPED`, `CANCELLED` |
| `RUNNING` | No | Step currently executing. | `AWAITING_APPROVAL`, `SUCCEEDED`, `FAILED`, `CANCELLED` |
| `AWAITING_APPROVAL` | No | Step blocked pending human decision on proposed side-effecting tool call. | `RUNNING`, `DENIED`, `CANCELLED` |
| `SUCCEEDED` | **Yes** | Step completed and output passed schema validation. | *(none)* |
| `DENIED` | **Yes** | Policy engine or human operator denied the step's proposed action. | *(none)* |
| `FAILED` | **Yes** | Step failed due to error, timeout, or retry exhaustion. | *(none)* |
| `SKIPPED` | **Yes** | Step intentionally bypassed by deterministic workflow condition. | *(none)* |
| `CANCELLED` | **Yes** | Step aborted due to run cancellation. | *(none)* |

### 3.3 `ApprovalRequest` States

| State | Terminal? | Description | Allowed Next States |
|---|---|---|---|
| `PENDING` | No | Waiting for explicit human decision before `expires_at`. | `APPROVED`, `REJECTED`, `EXPIRED`, `REVOKED` |
| `APPROVED` | **Yes** | Operator explicitly approved the exact `action_hash` before expiration. | *(none — single-use per step)* |
| `REJECTED` | **Yes** | Operator rejected the proposed action. | *(none)* |
| `EXPIRED` | **Yes** | `now() >= expires_at` before a decision was recorded (fail-closed). | *(none)* |
| `REVOKED` | **Yes** | Run cancelled or context invalidated before execution. | *(none)* |

**Approval Integrity Rule:** Every `ApprovalRequest` binds to an immutable SHA-256 `action_hash` computed over `(tool_name, canonical_json(arguments), workspace_root)`. If the arguments mutate between approval and execution, the policy engine MUST reject execution.

---

## 4. Tool Risk Tiers & Default Policy Mapping

| `risk_tier` | Examples | Default Approval Requirement | Audit Requirement |
|---|---|---|---|
| `read` | Read allowlisted file, `git status`, `notion_search`, `notion_query_database` | Auto-allowed within workspace boundary | Structured `tool.executed` event |
| `local_write` | Edit file in allowlisted workspace branch, write local test fixture | Configurable (auto-allowed only inside explicit sandbox/branch policy; approval required otherwise) | Diff summary + `tool.executed` event |
| `external_write` | `notion_create_task`, `notion_update_task`, `git push`, create PR, post webhook | **Mandatory HITL Approval** | Full `approval.*` + redacted `tool.executed` event |
| `destructive` | Delete files/records, `notion_update_task(archived=true)`, deploy production, rotate/revoke resources, arbitrary shell | **Mandatory HITL Approval + Explicit Target Preview** | Full `approval.*` + redacted `tool.executed` event |

---

## 5. Phase 1 Verification Contract (No Provider Credentials)

To satisfy the Phase 1 exit criterion (*"a task can run from intake to verified completion using fixtures, without provider credentials"*):
1. A fixture `Task` JSON file validates against `schemas/v1/task.schema.json`.
2. The deterministic workflow runner transitions the `WorkflowRun` through `QUEUED -> PLANNING -> RUNNING -> AWAITING_APPROVAL -> RUNNING -> VERIFYING -> COMPLETED` using a deterministic `MockAgentAdapter`.
3. Every emitted `AuditEvent` validates against `schemas/v1/audit-event.schema.json`, shares the run's `correlation_id`, and passes secret-redaction assertions.
4. Negative contract tests verify fail-closed behavior for invalid schemas, illegal state transitions, expired approvals, mismatched `action_hash`, and workspace path escapes.
