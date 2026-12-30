# JAIOS Workspace Boundary & Tool Permission Policy

**Document Status:** Phase 0 Baseline (Section 3.3 amended 2026-12-30 per Gate G1 `DR-3` & `U-1`/`U-2` resolutions)  
**Enforcement Target:** `jaios_core.policy` (Phase 1) and all future MCP / runtime adapters (Phase 2+).

---

## 1. Workspace Confinement Rules

Every `Task` specifies an explicit `workspace_root`. The Core Policy Engine enforces the following invariants on every filesystem operation:

1. **Canonical Path Resolution:** Resolve both `workspace_root` and every candidate target path via `Path.resolve(strict=False)`. Reject if `not target.is_relative_to(workspace_root)`.
2. **Symlink Escape Prevention:** If any path component inside `workspace_root` is a symlink resolving outside `workspace_root`, **deny** the operation and emit `policy.denied`.
3. **Protected Credential & System Denylist (Always Denied for Agent Read/Write):**
   - `.env`, `.env.*` *(except `.env.example` / `.env.template` for read-only schema inspection)*
   - `credentials.json`, `token.json`, `.git-credentials`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.crd`
   - `~/.ssh/**`, `~/.aws/**`, `~/.gnupg/**`, `~/.doppler/**`, `~/.config/**`
   - `.git/config` *(may contain remote credentials or helper config)* and `.git/hooks/**`
4. **Repository Boundary Hygiene:** Tools operating on a repository MUST NOT mutate files in sibling repositories outside the task's declared `workspace_root`.

---

## 2. Shell Execution Policy

1. **Disabled by default:** In Phase 1, arbitrary shell execution is **disallowed**.
2. **No `shell=True` interpolation:** Whenever a future tool invokes a local command (`transport: "cli_allowlisted"`), arguments MUST be passed as an explicit `argv` array against a strict allowlisted binary/subcommand catalog (e.g., `["git", "status", "-sb"]`, `["pytest", "-q"]`)—never interpolated into a shell string.
3. **Mandatory Bounds:** Every command execution requires an explicit `timeout_seconds` (max `300s`), bounded stdout/stderr capture, scrubbed environment variables (no ambient secret leakage to untrusted subprocesses), and `cwd` locked inside `workspace_root`.
4. **Risk Classification:**
   - Read-only verification commands (`git status`, `git diff`, `pytest`, `ruff check`) -> `read`
   - Local workspace mutations (`git checkout -b`, `git commit`, formatters) -> `local_write`
   - Remote mutations (`git push`, `gh pr create`, deployments) -> `external_write` (**mandatory HITL approval**)
   - Destructive operations (`git reset --hard`, `rm -rf`, DB drops, prod rollbacks) -> `destructive` (**mandatory HITL approval + explicit target preview**)

---

## 3. Tool Permission & HITL Approval Enforcement Rules

1. **Default-Deny Registry:** Any tool call referencing a tool name not registered with a valid `schemas/v1/tool-manifest.schema.json` manifest is immediately rejected (`policy.denied`).
2. **Risk-Tier Enforcement:**
   - `read`: Auto-allowed if inputs pass `input_schema` and workspace confinement checks.
   - `local_write`: Requires HITL approval by default unless the workflow explicitly runs in an approved sandboxed branch policy.
   - `external_write`: **Always requires HITL approval.**
   - `destructive`: **Always requires HITL approval** plus explicit human-readable target/diff preview in `ApprovalRequest.action_summary`.
3. **Approval Binding & Expiration *(amended 2026-12-30 per DR-3 & U-1/U-2)*:**
   - Core binds `action_hash` to the 5-element JSON array `[tool_name, arguments, workspace_root, tool_manifest_version, environment]` (default `environment` for M0.1: `"local"`), serialized canonically via `json.dumps(tuple, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")` and hashed with lowercase SHA-256 hex.
   - Before executing an approved step, Core re-computes `action_hash`, confirms `status == "APPROVED"`, confirms `now_utc < expires_at`, and marks the approval consumed (single-use).
   - Any mismatch, replay, or expiration fails closed (`APPROVAL_INVALID`), transitions the step to `DENIED` and the `WorkflowRun` to `FAILED` (not `CANCELLED`; cancellation is owner-initiated only) with zero side effects, and emits `approval.expired` (on expiration) or `policy.denied` + `tool.denied` (on hash mismatch or replay).

---

## 4. Mandatory Redaction Rules (`redacted: true`)

Before any `AuditEvent`, `ApprovalRequest.redacted_arguments`, log message, or LLM prompt trace is written to disk or sent to Notion, the JAIOS redactor MUST scrub:
- Known API key / token prefixes: `AIza*`, `pplx-*`, `EIA-*`, `sk-*`, `ghp_*`, `gho_*`, `github_pat_*`, `ntn_*`, `secret_*`, `dp.*`, `xox[baprs]-*`
- Generic high-entropy `Authorization: Bearer ...` headers, JWTs (`eyJ...`), and URLs containing embedded `user:password@` or `?key=` query parameters
- Sensitive key-value fields matching `/(password|secret|token|api[_-]?key|private[_-]?key|credential)/i`
- Raw PII fields (email addresses, phone numbers, street addresses) when exporting summaries to external knowledge surfaces such as Notion.
