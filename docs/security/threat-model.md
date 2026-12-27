# JAIOS Security Threat Model & Trust Boundaries

**Document Status:** Phase 0 Baseline  
**Scope:** `jaios-agentic-core` (Nucleus), `jaios-notion-gateway` (MCP & Webhook Edge), local WSL2 workspace, external LLM providers, and cloud deployment targets.

---

## 1. Security Objectives

1. **Prevent unauthorized side effects:** No agent, prompt injection, or misconfigured MCP client may mutate files outside workspace boundaries, execute arbitrary shell commands, deploy code, or modify/archive Notion records without explicit policy and human approval.
2. **Prevent secret & PII exposure:** No API key, OAuth token, tunnel credential, or raw PII may be hardcoded in source/compose files, logged in audit streams, or exfiltrated via LLM prompts/tool arguments.
3. **Preserve auditability & non-repudiation:** Every task intake, policy decision, human approval, tool invocation, and failure emits a redacted, correlated `AuditEvent` (`schemas/v1/audit-event.schema.json`).
4. **Fail closed:** Missing secrets, expired approvals, invalid schemas, unrecognized tools, or malformed webhook signatures MUST abort execution without performing side effects.

---

## 2. Trust Zones & Boundary Crossing Rules

| Zone | Components | Trust Level | Mandatory Controls at Entry |
|---|---|---|---|
| **Zone 0 — Untrusted External** | Public web traffic (`jenr8ed.live`, `jenr8edai.com`), inbound webhooks, OCR text, third-party Markdown/web content, external email/Notion bodies | **Untrusted** | Strict auth/signature verification, payload size caps, rate limiting, schema validation; text explicitly tagged as `untrusted_inputs` (never instructions). |
| **Zone 1 — Edge & Interop Gateways** | `jaios-notion-gateway` (`/api/webhook`, `/api/mcp`), Portfolio Express/Vercel API (`api/index.ts`), Cloudflare Pages Functions | **Semi-Trusted (DMZ)** | Timing-safe auth (`crypto.timingSafeEqual`), HMAC-SHA256 verification, strict UUID validation before path interpolation, Zod validation, zero workflow policy ownership, no public unauthenticated LLM proxies. |
| **Zone 2 — Core Policy & Execution Plane** | `jaios-agentic-core` (Intake, Workflow Runner, Policy Engine, HITL Gate, Redactor, Agent Adapters) | **Trusted Execution** | Versioned `v1` schema enforcement, deterministic state machine, prompt-injection guardrail, capability/risk-tier enforcement, single-use `action_hash` HITL approval checks. |
| **Zone 3 — Secret & State Custody** | Doppler secret vault, local SQLite/JSONL audit ledger, allowlisted `workspace_root`, future Neon/PostgreSQL | **Highly Restricted** | Doppler in-memory runtime injection only, verified TLS (`sslmode=verify-full`), canonical path confinement (`is_relative_to`), credential-file denylists, automated secret scanning in CI. |

---

## 3. STRIDE Threat Analysis & Controls

| ID | Category | Threat Scenario | Existing Evidence / Exposure | Required JAIOS Control | Target Phase |
|---|---|---|---|---|---|
| **T-01** | **Spoofing** | Forged Notion webhook or unauthorized caller invokes `jaios-notion-gateway` `/api/webhook` or `/api/mcp`. | `/api/webhook` uses `crypto.timingSafeEqual` (good); `/api/mcp` uses non-constant-time string `!==` on a single shared Bearer token. | Upgrade `/api/mcp` to `crypto.timingSafeEqual`, split read-only vs write scopes, and bind write calls to Core approval tokens. | Hardening / Phase 1 |
| **T-02** | **Tampering** | Prompt injection hidden in OCR text, Notion pages, or repo files tricks an agent into altering tool arguments or bypassing price/policy rules. | `AI-List-Assist/services/confidence_gate.py` already defends OCR text; Core has no guardrail yet. | Tag external content in `untrusted_inputs`, screen via deterministic guardrail (`guardrail.flagged`), and bind HITL approvals to immutable SHA-256 `action_hash` over `(tool_name, canonical_args, workspace_root)`. | Phase 1–2 |
| **T-03** | **Tampering / Path Injection** | Path traversal in local file tools or Notion REST path injection via unvalidated `database_id`/`page_id`. | `jaios_sync` uses `is_relative_to(self.root)` (good); `jaios-notion-gateway/api/_notion.ts` interpolates raw `database_id`/`page_id` into URL paths. | Enforce `Path.resolve().is_relative_to(workspace_root)` + symlink check + credential denylist in Core; enforce strict UUID validation in `api/_notion.ts`. | Phase 1 / Hardening |
| **T-04** | **Repudiation** | Webhook or agent logs `status: 'success'` even when downstream action was not executed, or executes without traceable correlation ID. | `jaios-notion-gateway/api/webhook.ts` logs `status: 'success'` to Notion Deploys DB while `routeEvent()` is a stub. | Require `correlation_id` on every `AuditEvent`, distinguish `received`/`routed` from `executed`/`verified`, and never emit `success` for stubbed actions. | Phase 1 |
| **T-05** | **Information Disclosure (Secrets)** | Plaintext secrets exposed on disk, in compose files, in logs, or via unencrypted DB TLS. | Hardcoded Cloudflare Tunnel token in `~/secure_agent_workspace/docker-compose.yml`; local `.env` / `token.json` files; `rejectUnauthorized: false` in Portfolio `src/db/index.ts`; `credential.helper=store` in Windows `.gitconfig`. | Rotate exposed tunnel token immediately; enforce Doppler-only runtime injection; require `redacted: true` redactor pass on all logs/events; require verified TLS on Postgres; add CI secret scanning. | Immediate / Phase 1 |
| **T-06** | **Denial of Service / Quota Abuse** | Unauthenticated public endpoint drains LLM API quota or floods serverless functions. | `jenr8ed-live-ui/functions/api/chat.js` proxies unauthenticated POSTs to deprecated `gemini-1.5-flash` with query-string API key and zero rate limit. | Disable (`503 FEATURE_DISABLED`, matching Portfolio) or place behind auth + rate limit + input size cap + header-based API key. Enforce per-step timeouts and max retries (`ToolManifest`) in Core. | Immediate / Phase 2 |
| **T-07** | **Elevation of Privilege** | Agent invokes destructive MCP tool (`notion_update_task` with `archived: true`), arbitrary shell execution, or container escape via Docker socket. | `/api/mcp.ts` exposes `archived: true` with advisory `destructiveHint` only; `docker-compose.yml` mounts `/var/run/docker.sock` with `network_mode: host`. | Enforce `requires_approval: true` in `ToolManifest` schema + Core policy engine for all `external_write` and `destructive` tools; prohibit raw `shell=True`; remove/isolate Docker socket mounts. | Phase 1 / Immediate |

---

## 4. Prioritized Ecosystem Security Remediation Backlog

*(Tracked from the [2026-12-27 Phase 0 Audit](../audits/2026-12-27-phase-0-discovery-audit.md); remediated in owning repositories without modifying JAIOS core boundaries.)*

| Priority | Target Location | Issue | Required Remediation |
|---|---|---|---|
| **P0 (Immediate)** | `~/secure_agent_workspace/docker-compose.yml` | Hardcoded Cloudflare Tunnel token in plaintext + `network_mode: host` + `/var/run/docker.sock` mount | Rotate Cloudflare Tunnel token immediately; inject via Doppler env var; isolate or remove privileged host/socket mounts. |
| **P0 — Remediated 2026-12-27** | `JenR8ed/jenr8ed-live-ui` (`functions/api/chat.js`) | Unauthenticated public proxy to deprecated `gemini-1.5-flash` with API key in URL query string | Done: endpoint replaced with `503 FEATURE_DISABLED` (commit `fb2493b` on `main`, Cloudflare Pages production deployment verified). Re-enable only behind auth + rate limiting + payload caps + header-based key + supported model. |
| **P1 (High)** | `jaios-notion-gateway` (`api/mcp.ts`, `api/_notion.ts`, `api/webhook.ts`, `scripts/log-deploy.js`) | Non-constant-time Bearer check; unvalidated Notion UUID path interpolation; unapproved destructive `archived: true`; unimplemented PII redaction; synthetic `success` webhook logs | Apply `crypto.timingSafeEqual`, strict UUID Zod validation, PII/secret redactor, honest webhook status labels, and add unit tests to CI. |
| **P1 (High)** | Local workstation (`antigravity/jenr8ed-ai-os/.env`, `07_2026-06-08_Antigravity_Orchestrator/.env`, Windows `~/.gitconfig`) | Plaintext `.env` files contradicting Doppler-only policy; `credential.helper=store` and `safe.directory=*` | Migrate keys to Doppler; remove plaintext `.env` files; replace `credential.helper=store` with OS credential manager; scope `safe.directory` explicitly. |
| **P2 (Medium)** | `AI-Agentic-Terminal-Portfolio` (`src/db/index.ts`, `server.ts`, `.github/workflows`) | `ssl: { rejectUnauthorized: false }` for Postgres; raw `error.message` in 500 responses; missing CI workflows on `main` | Enforce verified TLS certificates, sanitize 500 error responses, add rate limits to `/api/gemini/generate`, and restore CI on `main`. |
| **P2 (Medium)** | `JenR8ed/jenr8ed-ai-os` (Android) | ~10 MB `.gradle/` binary build cache committed to Git; client-side `GEMINI_API_KEY` pattern | Remove `.gradle/` from Git tracking via `.gitignore`; proxy release LLM traffic through authenticated backend when promoted beyond personal dev. |
