# JAIOS M0.1 Contract Freeze Specification (Gate G1)

**Status:** Proposed for Gate G1 Freeze (Architect deliverable for `JAIOS-M01-A1`)  
**Date:** 2026-12-30  
**Base Commit:** `04e7ace` (`main`)  
**Authoritative Handoff:** [`docs/handoff/JAIOS_AGENT_HANDOFF.md`](../handoff/JAIOS_AGENT_HANDOFF.md) (`1e92207`)  
**Schema Standard:** JSON Schema Draft 2020-12 (`schemas/v1/*.schema.json`)

> **Scope:** Defines the minimal, deterministic contract freeze for M0.1 (*one boring, reproducible, hard-to-escape local core library + CLI*). All Section 14 decisions from Handoff v2 are treated as settled. Open operational choices are listed as explicit Decision Requests in Section 9 for owner resolution—not decided here.

---

## 1. Repository Audit vs. Handoff v2 (`main` at `04e7ace`)

### 1.1 Verified Inventory on `main`
- **Root & Governance:** `README.md`, `LICENSE`, `AGENTS.md`, `.gitignore`, `.github/CODEOWNERS`.
- **Architecture & Policy Docs (`docs/`):**
  - `docs/README.md`
  - `docs/architecture/{diagrams,repository-responsibilities,system-boundaries}.md`
  - `docs/audits/2026-12-27-phase-0-discovery-audit.md`
  - `docs/contracts/contracts-and-lifecycle.md`
  - `docs/handoff/JAIOS_AGENT_HANDOFF.md`
  - `docs/security/{threat-model,workspace-boundary-policy}.md`
- **ADRs (`docs/adr/`):**
  - Accepted (`2026-12-27`): `ADR-0001`, `ADR-0002`, `ADR-0005`, `ADR-0006`.
  - Proposed: `ADR-0003` (runtime bake-off), `ADR-0004` (local-first persistence / Neon trigger).
- **Schemas (`schemas/v1/`):** 5 existing Draft 2020-12 schemas (`task`, `workflow-run`, `tool-manifest`, `approval-request`, `audit-event`) under `$id` base `https://jenr8edai.com/schemas/jaios/v1/`.
- **Tooling (`tools/`):** `tools/jaios-verify/{jaios_verify.py,README.md}` (std-lib G0 verification prototype).
- **Runtime / Tests / CI:** None (`src/`, `tests/`, `pyproject.toml`, `.github/workflows/` do not exist yet; matches Handoff v2 Section 1).

### 1.2 Verified Mismatches & Reconciliations
1. **`AuditEvent.event_type` gap (blocking — resolved in this freeze):** Handoff v2 Sections 6–7 require `tool.denied`, audited budget exhaustion, cancellation, approval revocation, and illegal transition warnings. Added `tool.denied`, `budget.exceeded`, `run.cancelled`, `approval.revoked`, and `workflow.invalid_transition` additively to `schemas/v1/audit-event.schema.json`.
2. **`WorkflowRun` budget fields gap (blocking — resolved in this freeze):** Handoff v2 Section 6 requires per-run budgets (`max_steps`, `max_tool_calls`, `wall_clock_seconds`, `max_tokens`, `max_cost_usd`). Because `workflow-run.schema.json` enforces `additionalProperties: false`, added optional `budgets` and `budget_usage` objects additively.
3. **`VERIFYING -> CANCELLED` lifecycle discrepancy (reconciled here):** `docs/contracts/contracts-and-lifecycle.md` omits `CANCELLED` from `VERIFYING`, while Handoff v2 Section 6 states cancellation is a first-class transition from any non-terminal state. Section 5 below allows `VERIFYING -> CANCELLED`.
4. **`ApprovalRequest.action_hash` tuple discrepancy (flagged as DR-3):** Accepted `ADR-0002` and `schemas/v1/approval-request.schema.json` describe a 3-tuple `(tool_name, canonical_arguments, workspace_root)`, whereas Handoff v2 Section 6 and `docs/security/threat-model.md` specify a 5-tuple adding `tool_manifest_version` and `environment`. `approval-request.schema.json` is left untouched pending owner decision DR-3.
5. **`tools/jaios-verify` output vs. frozen `VerificationResult`:** The Phase 0 `jaios_verify.py` prototype emits `generated_at`/`tool`/`kind` fields predating Handoff v2 Section 8. `schemas/v1/verification-result.schema.json` freezes the canonical M0.1 contract (`verification_id`, `actor_role`, `overall_status`, `created_at`, `provenance`); `jaios_verify.py` alignment is deferred to when it becomes `jaios-core verify`.
6. **CI & Host Toolchain:** `.github/workflows/` does not exist yet on `main` (`.github/` contains only `CODEOWNERS`). The local audit host currently runs Python 3.10.12 with `jsonschema 3.2.0` (Draft 7 validator) rather than Python 3.12+ / `jsonschema>=4.20` (Draft 2020-12) — flagged as DR-1.
7. **Minor Phase 0 doc hygiene notes:** `docs/README.md` still references branch `docs/phase-0-architecture-baseline`, and `docs/adr/ADR-0004` + `docs/audits/2026-12-27-phase-0-discovery-audit.md` retain a workspace directory path from PR #2 (left untouched outside this freeze's core scope).

---

## 2. Frozen `v1` Schema Catalog (`schemas/v1/`)

All `v1` schemas use JSON Schema Draft 2020-12, `additionalProperties: false`, `schema_version: "1.0.0"`, UUID `correlation_id`, and ISO-8601 UTC `date-time` timestamps. JSON Schema in `schemas/v1/` is canonical; Python Pydantic v2 models are derived from or validated against these schemas in CI (Handoff v2 Decision 4).

| Schema | Status in M0.1 Freeze | Notes |
|---|---|---|
| [`task.schema.json`](../../schemas/v1/task.schema.json) | Unchanged (sufficient) | Task intake contract with `untrusted_inputs` tagging |
| [`workflow-run.schema.json`](../../schemas/v1/workflow-run.schema.json) | Additive optional fields | Added optional `budgets` and `budget_usage` objects |
| [`tool-manifest.schema.json`](../../schemas/v1/tool-manifest.schema.json) | Unchanged (sufficient) | Enforces `requires_approval: true` for `external_write`/`destructive` |
| [`approval-request.schema.json`](../../schemas/v1/approval-request.schema.json) | Unchanged (pending DR-3) | Hash regex (`^[a-f0-9]{64}$`) valid for both 3-tuple and 5-tuple |
| [`audit-event.schema.json`](../../schemas/v1/audit-event.schema.json) | Additive enum values | Added `tool.denied`, `budget.exceeded`, `run.cancelled`, `approval.revoked`, `workflow.invalid_transition` |
| [`agent-assignment.schema.json`](../../schemas/v1/agent-assignment.schema.json) | **New (frozen)** | Fixture: `schemas/v1/examples/agent-assignment.example.json` |
| [`execution-report.schema.json`](../../schemas/v1/execution-report.schema.json) | **New (frozen)** | Enforces `evidence_refs` non-empty when `execution_status == "completed"`; fixture: `schemas/v1/examples/execution-report.example.json` |
| [`verification-result.schema.json`](../../schemas/v1/verification-result.schema.json) | **New (frozen)** | Fixture: `schemas/v1/examples/verification-result.example.json` |

---

## 3. `AgentRuntime` Port Contract (`jaios_core.runtime`)

JAIOS owns the runtime port. Provider SDK types (`openai`, `google.genai`, `google.adk`, etc.) MUST NEVER appear in `jaios_core.contracts`, `jaios_core.policy`, `jaios_core.workflow`, or the `AgentRuntime` interface.

### 3.1 Protocol & Data Structures
```python
class AgentRuntime(Protocol):
    @property
    def adapter_id(self) -> str: ...  # e.g. "mock"

    def invoke(self, request: RuntimeRequest) -> RuntimeResponse: ...
```

- **`RuntimeRequest`** (frozen dataclass / Pydantic model):
  - `correlation_id: UUID`
  - `run_id: UUID`
  - `step_id: str`
  - `trusted_instructions: str` — workflow-owned step prompt (never user/repo content).
  - `untrusted_inputs: tuple[UntrustedInput, ...]` — explicitly tagged data (`label`, `origin`, `content`) screened before invocation.
  - `tool_manifests: tuple[ToolManifest, ...]` — allowlisted tool definitions visible to this step (in M0.1: `read_workspace_file` only).
  - `output_schema: dict[str, Any]` — JSON Schema Draft 2020-12 describing the required structured final output.
  - `budgets: RunBudgets` — remaining step/tool/wall-clock/token/cost ceilings.
  - `timeout_seconds: int` — per-invocation wall-clock cap (`>= 1`).
  - `previous_tool_results: tuple[ToolResultEnvelope, ...]` — bounded, redacted results from earlier tool calls in the same step.

- **`RuntimeResponse`** (strict discriminated result: **either** `structured_output` **or** `proposed_tool_calls`, never executing tools directly):
  - `kind: Literal["structured_output", "tool_proposals"]`
  - `structured_output: dict[str, Any] | None` — validated against `request.output_schema` by the workflow engine before acceptance.
  - `proposed_tool_calls: tuple[ProposedToolCall, ...]` — proposals only (`call_id: str`, `tool_name: str`, `arguments: dict[str, Any]`); the Core Policy Engine decides whether each call executes.
  - `usage: RuntimeUsage`

- **`RuntimeUsage`**:
  - `provider: str` (`"mock"` in M0.1)
  - `model: str` (`"deterministic-fixture"` in M0.1)
  - `model_version: str` (`"1.0.0"` in M0.1)
  - `input_tokens: int` (`>= 0`)
  - `output_tokens: int` (`>= 0`)
  - `total_tokens: int` (`>= 0`)
  - `estimated_cost_usd: float` (`>= 0.0`)
  - `latency_ms: int` (`>= 0`)

- **`RunBudgets`**:
  - `max_steps: int` (`>= 1`)
  - `max_tool_calls: int` (`>= 0`)
  - `wall_clock_seconds: int` (`>= 1`)
  - `max_tokens: int` (`>= 0`; `0` allowed for mock/deterministic mode)
  - `max_cost_usd: float` (`>= 0.0`)

### 3.2 Error Taxonomy (`jaios_core.runtime.errors`)
Every adapter MUST catch vendor/transport exceptions and raise a `JaiosRuntimeError` carrying a canonical `RuntimeErrorCode`:

| Error Code | Retryable? | Meaning |
|---|---|---|
| `VALIDATION_ERROR` | No | Output or proposed tool arguments failed JSON Schema validation. |
| `POLICY_DENIED` | No | Policy engine rejected a proposed tool call or boundary violation. |
| `APPROVAL_REQUIRED` | No (pause) | Tool requires HITL approval; runner transitions to `AWAITING_APPROVAL`. |
| `APPROVAL_INVALID` | No | Approval expired, revoked, missing, or `action_hash` mismatched. |
| `TIMEOUT` | Only if step `idempotent=true` & retries remain | Invocation exceeded `timeout_seconds`. |
| `PROVIDER_ERROR` | Only if transient & `idempotent=true` | Upstream model/SDK failure (raw exception message redacted before audit). |
| `BUDGET_EXCEEDED` | No (terminal) | Any step, tool-call, wall-clock, token, or cost ceiling exceeded. |
| `CANCELLED` | No (terminal) | Owner kill-switch or cancellation signal received. |

### 3.3 Reference Adapter (`MockAgentAdapter`)
- Zero API credentials, zero network access, 100% deterministic outputs driven by fixture scripts or repository inspection rules.
- Must pass the exact same conformance test suite that future Phase 2 adapters (OpenAI Agents SDK, Google ADK) must pass.

---

## 4. `read_workspace_file` `ToolManifest` Specification

The **only** tool shipped in M0.1. All limits live in this manifest and policy config—never hard-coded in prompts.

### 4.1 Declarative Manifest (Conforms to `schemas/v1/tool-manifest.schema.json`)
```json
{
  "schema_version": "1.0.0",
  "name": "read_workspace_file",
  "tool_version": "1.0.0",
  "description": "Read a single UTF-8 text file strictly inside the task workspace_root with confinement, denylist, binary, and size guards.",
  "transport": "local_python",
  "provider_repo": "jaios-agentic-core",
  "risk_tier": "read",
  "requires_approval": false,
  "idempotent": true,
  "timeout_seconds": 10,
  "max_retries": 0,
  "workspace_confined": true,
  "required_secret_names": [],
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["path"],
    "properties": {
      "path": {
        "type": "string",
        "minLength": 1,
        "maxLength": 256,
        "description": "Workspace-relative POSIX file path. No globs, no null bytes, no absolute paths, no '..' escape."
      },
      "max_chars": {
        "type": "integer",
        "minimum": 1,
        "maximum": 16384,
        "default": 16384,
        "description": "Maximum UTF-8 characters returned in content preview."
      }
    }
  },
  "output_schema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["path", "size_bytes", "content", "truncated", "sha256", "audit_event_id"],
    "properties": {
      "path": { "type": "string", "minLength": 1, "maxLength": 256 },
      "size_bytes": { "type": "integer", "minimum": 0 },
      "content": { "type": "string", "maxLength": 16384 },
      "truncated": { "type": "boolean" },
      "sha256": { "type": "string", "pattern": "^[a-f0-9]{64}$" },
      "audit_event_id": { "type": "string", "format": "uuid" }
    }
  }
}
```

### 4.2 Policy & Runtime Rules
- **Path confinement:** Reject absolute paths, NUL bytes (`\x00`), glob characters (`*`, `?`, `[`, `]`), and `..` traversal. Resolve `workspace_root = Path(root).resolve(strict=True)` and verify every path component; reject any symlink whose target escapes `workspace_root` (or any symlink component if strict `O_NOFOLLOW` mode is active).
- **TOCTOU honesty:** On POSIX, open the final file descriptor with `os.O_RDONLY | os.O_NOFOLLOW` (and verify `S_ISREG(fstat(fd).st_mode)` and size via `fstat(fd)` before reading). Document that directory-component replacement between path resolution and `open` remains a residual OS-level TOCTOU limit unless `openat` directory-walk (`O_DIRECTORY | O_NOFOLLOW`) is used.
- **Credential denylist (case-insensitive basename / relative-path match):** Always deny `.env`, `.env.*` *(except `.env.example`, `.env.sample`, `.env.template`)*, `credentials.json`, `token.json`, `.git-credentials`, `id_rsa`, `id_ed25519`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.crd`, `.git/config`, `.git/hooks/**`, and any path outside `workspace_root`.
- **Size limit & preview cap (proposed defaults — confirm in DR-4):**
  - Maximum file size on disk: **`262,144` bytes (256 KiB)** — files exceeding `max_file_bytes` are denied (`FILE_TOO_LARGE`) rather than loaded into memory.
  - Maximum returned preview: **`16,384` characters** (`max_chars` bounded by manifest `maximum`); if the decoded text exceeds `max_chars`, truncate cleanly and set `truncated: true`.
- **Binary file behavior:** Inspect up to the first `8,192` bytes for NUL (`\x00`) bytes and decode strictly as UTF-8. If NUL bytes are present or UTF-8 decoding fails (`UnicodeDecodeError`), deny with `BINARY_FILE_UNSUPPORTED`—never return raw or lossy binary dumps.
- **Denial behavior:** Return a structured policy error `{ "allowed": false, "error_code": "...", "message": "...", "audit_event_id": "..." }`. Messages MUST NOT include raw stack traces, secret values, or absolute host paths outside the workspace-relative path.
- **Audit events (mandatory on every call):**
  - Allowed: emit redacted `tool.executed` (`severity: "info"`, `metadata` includes workspace-relative `path`, `size_bytes`, `truncated`, `sha256` — never file contents).
  - Denied: emit redacted `policy.denied` and `tool.denied` (`severity: "warning"`, `metadata` includes `tool_name`, `reason_code`, sanitized relative path — never host paths or contents).

---

## 5. Workflow & Step State Machines

M0.1 executes **synchronously and locally**. Background workers, leases, and checkpoint/resume are out of scope.

### 5.1 `WorkflowRun` Transitions
| From | Allowed Next States | Notes |
|---|---|---|
| `QUEUED` | `PLANNING`, `FAILED`, `CANCELLED` | Entry after `Task` intake passes schema validation. |
| `PLANNING` | `RUNNING`, `FAILED`, `CANCELLED` | Deterministic step plan materialized. |
| `RUNNING` | `AWAITING_APPROVAL`, `VERIFYING`, `FAILED`, `CANCELLED` | Active synchronous step execution. |
| `AWAITING_APPROVAL` | `RUNNING`, `FAILED`, `CANCELLED` | Exercised in M0.1 state-machine & approval fixtures only. |
| `VERIFYING` | `COMPLETED`, `FAILED`, `CANCELLED` | Reconciles Handoff v2 Section 6 (*cancellation from any non-terminal state*). |
| `COMPLETED` / `FAILED` / `CANCELLED` | *(none — terminal)* | Any outbound transition raises `InvalidStateTransitionError`. |

### 5.2 `StepExecution` Transitions
| From | Allowed Next States |
|---|---|
| `PENDING` | `RUNNING`, `SKIPPED`, `CANCELLED` |
| `RUNNING` | `AWAITING_APPROVAL`, `SUCCEEDED`, `FAILED`, `CANCELLED` |
| `AWAITING_APPROVAL` | `RUNNING`, `DENIED`, `CANCELLED` |
| `SUCCEEDED` / `DENIED` / `FAILED` / `SKIPPED` / `CANCELLED` | *(none — terminal)* |

### 5.3 Invariants: Illegal Transitions, Budgets, Cancellation, Retries
- **Illegal transitions:** MUST raise `InvalidStateTransitionError`, leave persisted state unchanged, and emit `workflow.invalid_transition` (`severity: "warning"`).
- **Budget exhaustion:** Evaluated before every step start, tool call, and runtime invocation (and wall-clock checked on completion). Exceeding `max_steps`, `max_tool_calls`, `wall_clock_seconds`, `max_tokens`, or `max_cost_usd` emits `budget.exceeded` (`severity: "error"`), marks the active step `FAILED` (`error_code: "BUDGET_EXCEEDED"`), transitions the run to terminal `FAILED`, and performs **zero retries**.
- **Cancellation (kill switch):** Checked before each step and tool call. Transitions any non-terminal run to `CANCELLED`, marks `PENDING`/`RUNNING`/`AWAITING_APPROVAL` steps `CANCELLED`, transitions any `PENDING` `ApprovalRequest` to `REVOKED` (`approval.revoked`), and emits `run.cancelled` (`severity: "warning"`).
- **Retries:** Permitted ONLY when `idempotent == true` and `attempt < max_retries` on transient errors (`TIMEOUT`, `PROVIDER_ERROR`), with backoff recorded in `AuditEvent.metadata`. Non-idempotent actions are never auto-retried.

---

## 6. Storage Contract (`jaios_core.storage`)

Local-only in M0.1 (SQLite WAL + append-only JSONL audit log), behind narrow repository protocols (`RunStore`, `ApprovalStore`, `AuditLogStore`) per ADR-0004 and Decision 6.

### 6.1 Single-Writer & Correlation ID Rules
- **Single writer:** Only the `jaios_core` workflow engine writes to the SQLite database and `audit.jsonl`. CLI inspect commands and future external projections (e.g., Notion) are strictly read-only.
- **Correlation ID propagation:** Every `Task` carries a UUID `correlation_id`. The runner propagates that exact UUID into every `WorkflowRun`, `StepExecution`, `ApprovalRequest`, `AuditEvent`, `ExecutionReport`, and `VerificationResult`.
- **SQLite pragmas:** `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;`. Database and JSONL files live in a configurable local state directory outside Git-tracked repositories (see DR-5).

### 6.2 SQLite Schema (M0.1 Minimal DDL)
```sql
CREATE TABLE IF NOT EXISTS tasks (
  task_id        TEXT PRIMARY KEY,
  correlation_id TEXT NOT NULL,
  schema_version TEXT NOT NULL,
  workflow_name  TEXT NOT NULL,
  title          TEXT NOT NULL,
  workspace_root TEXT NOT NULL,
  payload_json   TEXT NOT NULL,
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_correlation_id ON tasks (correlation_id);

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
);
CREATE INDEX IF NOT EXISTS idx_runs_correlation_id ON workflow_runs (correlation_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON workflow_runs (status);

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
);
CREATE INDEX IF NOT EXISTS idx_steps_correlation_id ON workflow_steps (correlation_id);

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
);
CREATE INDEX IF NOT EXISTS idx_approvals_correlation_id ON approval_requests (correlation_id);
CREATE INDEX IF NOT EXISTS idx_approvals_run_id ON approval_requests (run_id);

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
);
CREATE INDEX IF NOT EXISTS idx_audit_correlation_id ON audit_events (correlation_id);
CREATE INDEX IF NOT EXISTS idx_audit_run_id ON audit_events (run_id);
```

### 6.3 Append-Only JSONL Audit Log (`audit.jsonl`)
- Each persisted `AuditEvent` is redacted first (`redacted: true`), written to SQLite `audit_events`, and appended as one compact single-line JSON object (`\n`-terminated, UTF-8) to `<state_dir>/audit.jsonl`.
- Required fields per line match `schemas/v1/audit-event.schema.json` verbatim (`schema_version`, `event_id`, `correlation_id`, `run_id`, `task_id`, `step_id`, `event_type`, `severity`, `source_component`, `actor`, `redacted`, `summary`, `metadata`, `timestamp`).

---

## 7. Package Layout (`src/jaios_core/`) & CLI Surface

### 7.1 Target M0.1 Package Layout
```text
src/jaios_core/
  __init__.py
  contracts/          # Pydantic v2 models aligned with schemas/v1/*.schema.json
    __init__.py
    models.py
  workflow/           # Deterministic state machine, transition table, budgets, cancellation
    __init__.py
    state_machine.py
    runner.py
    architecture_summary.py   # Vertical-slice read-only workflow
  policy/             # Risk tiers, workspace confinement, denylist, approval hash checks
    __init__.py
    confinement.py
    approvals.py
    engine.py
  runtime/            # AgentRuntime Protocol, error taxonomy, MockAgentAdapter
    __init__.py
    port.py
    errors.py
    mock_adapter.py
  tools/              # Default-deny ToolRegistry + read_workspace_file implementation
    __init__.py
    registry.py
    read_workspace_file.py
  audit/              # Redactor + structured AuditEvent emitter
    __init__.py
    redactor.py
    emitter.py
  storage/            # Repository protocols + SQLite WAL + JSONL audit store
    __init__.py
    ports.py
    sqlite_store.py
  cli.py              # Minimal CLI entrypoint (`jaios-core`)
```

### 7.2 Minimal CLI Surface (`jaios-core`)
One vertical-slice command (zero credentials, zero network calls in default mock mode):

```bash
jaios-core run \
  --workflow architecture-summary \
  --workspace <path-to-repo> \
  --mock \
  [--state-dir <path-to-state-dir>] \
  [--out <path-to-result.json>]
```

- **Inputs:** `--workflow` (only `architecture-summary` registered in M0.1), `--workspace` (canonicalized as `Task.workspace_root`), `--mock` (default `true` in M0.1; requesting any non-mock adapter fails closed with `VALIDATION_ERROR`), optional `--state-dir`, optional `--out`.
- **Outputs:** Prints concise human summary + structured `WorkflowRun` / architecture summary JSON sharing one `correlation_id`, writes SQLite + redacted `audit.jsonl`, exits `0` on `COMPLETED`, `1` on `FAILED`, `2` on usage/schema error, `130` on `CANCELLED`.
- **Optional read-only helper:** `jaios-core inspect --run-id <uuid> [--state-dir <dir>]` (strictly read-only query against SQLite).

---

## 8. Explicit M0.1 Non-Goals

Do **not** implement any of the following in M0.1:
- FastAPI or any HTTP/WebSocket server surface.
- Neon, PostgreSQL, or any remote database adapter.
- VS Code extension or web command center UI.
- Write, external-write, destructive, or shell-execution tools (`read_workspace_file` is the sole shipped tool).
- Live LLM provider SDKs (`openai`, `google-genai`, `google-adk`), API calls, or network access in default/CI paths.
- Persistent semantic memory / vector retrieval.
- Background workers, task queues, leases, heartbeats, or crash checkpoint/resume.
- Autonomous multi-agent negotiation, self-modifying prompts, or agents spawning agents.
- Approval UI (approvals are exercised only via deterministic fixtures and state-machine tests in M0.1).
- Publishing, production deployment, or edits to satellite repositories.

---

## 9. Open Decision Requests for Owner (Gate G1)

The Architect does **not** decide these items; owner approval is requested before E1 starts:

1. **DR-1 — Canonical Python & validator version:** Handoff v2 Section 2 specifies **Python 3.12+**, while the local host currently runs **Python 3.10.12** with `jsonschema 3.2.0` (Draft 7 only). Confirm whether to provision Python 3.12+ (`uv`/`pyenv`) + `jsonschema>=4.20` before E1, or relax M0.1's minimum Python version to 3.10+.
2. **DR-2 — Pydantic ↔ JSON Schema drift mechanism:** Handoff v2 Decision 4 locks JSON Schema as canonical. Confirm preferred CI mechanism: **(A)** generated Pydantic models (`datamodel-code-generator`) with a CI drift check, or **(B)** hand-authored Pydantic v2 models validated bi-directionally against `schemas/v1/*.schema.json` using `jsonschema` Draft 2020-12 in CI.
3. **DR-3 — `ApprovalRequest.action_hash` canonical tuple (3-field vs. 5-field):** Accepted `ADR-0002` specifies `(tool_name, canonical_arguments, workspace_root)`, while Handoff v2 Section 6 specifies `(tool_name, canonical_json(arguments), workspace_root, tool_manifest_version, environment)`. Confirm the 5-tuple as authoritative (and approve an addendum note on `ADR-0002` and `approval-request.schema.json` description).
4. **DR-4 — `read_workspace_file` & default run budget caps:** Confirm the proposed defaults in Sections 4 & 5: `max_file_bytes = 262144` (256 KiB), `max_preview_chars = 16384`, `timeout_seconds = 10`, and default M0.1 run budgets `max_steps = 20`, `max_tool_calls = 25`, `wall_clock_seconds = 60`, `max_tokens = 0` (mock).
5. **DR-5 — Local state directory & `ADR-0004` partial promotion:** Confirm default runtime state directory convention (e.g., `$XDG_STATE_HOME/jaios` / `~/.local/state/jaios` with `--state-dir` CLI override, never inside a Git repo) and whether to promote `ADR-0004`'s local SQLite/JSONL decision to Accepted while keeping Neon deferred per Decision 6.
6. **DR-6 — CI workflow creation timing:** `.github/workflows/` does not exist yet on `main` (and `.github/` is out of scope for `JAIOS-M01-A1`). Confirm whether initial CI (`pytest`, Draft 2020-12 schema checks, `ruff`, `mypy`, `detect-secrets`) lands in E1 or in a separate DevOps assignment before E1 merges.
