# JAIOS Security Threat Model & Trust Boundaries

**Document Status:** Phase 0 Baseline — updated draft for owner review
**Last reviewed:** 2026-12-30
**Source audit:** 2026-12-27 Phase 0 Audit
**Scope:** `jaios-agentic-core` (Nucleus), `jaios-notion-gateway` (MCP & Webhook Edge), local WSL2 workspace, external LLM providers, and cloud deployment targets.

> **Update note (2026-12-30):** This revision records G0 gate remediation completion (consolidated verification **7/7 PASS**, `evidence_hash 6fc5361e`) alongside accepted gaps and their promotion triggers. No finding has been removed. Per Handoff v2 Decision 7, local paths and specific exposure details have been generalized for this public repository; operational specifics live in private owner records.

---

## 0. G0 gate

M0.1 agent write access is gated on remediation of the P0 items in Section 4:

- Read-only Architect work (assignment A1) may proceed in parallel.
- Engineering implementation (E1) and any agent write credential wait until every P0 item is verified with evidence: date, commit SHA or location, and verification method. Secret values are never recorded as evidence.
- P1 items gate the first external-write or destructive tool, not M0.1.
- P2 items are backlog in their owning repositories.

Related decisions (Handoff v2, approved 2026-12-30): deterministic orchestrator plus owner, no LLM coordinator; M0.1 is library + CLI only; local SQLite/JSONL persistence, Neon deferred; JSON Schema canonical; provider bake-off after M0.1; minimal and useful is the design tiebreaker.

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
| **Zone 0 — Untrusted External** | Public web traffic, inbound webhooks, OCR text, third-party Markdown/web content, external email/Notion bodies | **Untrusted** | Strict auth/signature verification, payload size caps, rate limiting, schema validation; text explicitly tagged as `untrusted_inputs` (never instructions). |
| **Zone 1 — Edge & Interop Gateways** | `jaios-notion-gateway` (`/api/webhook`, `/api/mcp`), Portfolio Express/Vercel API, Cloudflare Pages Functions | **Semi-Trusted (DMZ)** | Timing-safe auth (`crypto.timingSafeEqual`), HMAC-SHA256 verification, strict UUID validation before path interpolation, Zod validation, zero workflow policy ownership, no public unauthenticated LLM proxies. |
| **Zone 2 — Core Policy & Execution Plane** | `jaios-agentic-core` (Intake, Workflow Runner, Policy Engine, HITL Gate, Redactor, Agent Adapters) | **Trusted Execution** | Versioned `v1` schema enforcement, deterministic state machine, prompt-injection guardrail, capability/risk-tier enforcement, single-use `action_hash` HITL approval checks. |
| **Zone 3 — Secret & State Custody** | Doppler secret vault, local SQLite/JSONL audit ledger, allowlisted `workspace_root`, future Neon/PostgreSQL | **Highly Restricted** | Doppler runtime injection only, verified TLS (`sslmode=verify-full`), canonical path confinement (`is_relative_to`), credential-file denylists, automated secret scanning in CI. |

---

## 3. STRIDE Threat Analysis & Controls

Status key: **Open** = finding stands, remediation not verified. **Remediated** = verified with evidence recorded. **Unverified** = may already be fixed locally; owner evidence required before status changes.

| ID | Category | Threat Scenario | Existing Evidence / Exposure | Required JAIOS Control | Target Phase | Status (2026-12-30) |
|---|---|---|---|---|---|---|
| **T-01** | **Spoofing** | Forged Notion webhook or unauthorized caller invokes `jaios-notion-gateway` `/api/webhook` or `/api/mcp`. | `/api/webhook` uses `crypto.timingSafeEqual` (good); `/api/mcp` uses non-constant-time comparison on a single shared bearer credential. | Upgrade `/api/mcp` to `crypto.timingSafeEqual`, split read-only vs write scopes, bind write calls to Core approval tokens. | Hardening / Phase 1 | Open |
| **T-02** | **Tampering** | Prompt injection in OCR text, Notion pages, or repo files tricks an agent into altering tool arguments or bypassing policy. | `AI-List-Assist` confidence gate defends OCR text; Core has no guardrail yet (M0.1 builds the boundary). | Tag external content `untrusted_inputs`, screen via deterministic guardrail, bind HITL approvals to immutable SHA-256 `action_hash` over `(tool_name, canonical_args, workspace_root, tool_manifest_version, environment)`. | Phase 1–2 | Open — M0.1 scope |
| **T-03** | **Tampering / Path Injection** | Path traversal in local file tools or Notion REST path injection via unvalidated IDs. | `jaios_sync` uses `is_relative_to` (good); gateway interpolates raw IDs into URL paths. | `Path.resolve().is_relative_to(workspace_root)` + symlink check + credential denylist in Core; strict UUID validation in the gateway. | Phase 1 / Hardening | Open — Core part is M0.1 scope |
| **T-04** | **Repudiation** | Logs claim `success` for actions not executed, or execution lacks a correlation ID. | Gateway webhook logs `success` while routing is stubbed. | `correlation_id` on every `AuditEvent`; distinguish received / routed / executed / verified; never emit `success` for stubbed actions. | Phase 1 | Open |
| **T-05** | **Information Disclosure (Secrets)** | Plaintext secrets on disk, in compose files, in logs, or via unencrypted DB TLS. | Hardcoded secret in a local compose file; local plaintext credential files; unverified Postgres TLS in Portfolio app; plaintext Git credential storage. | Rotate exposed credentials immediately; Doppler-only injection; redactor pass on all logs/events; verified TLS; CI secret scanning; OS credential manager. | **G0 / Immediate** | **G0 remediated 2026-12-30** (`evidence_hash 6fc5361e`); deferred service secret provisioning, sync-history hygiene, Portfolio Postgres TLS, and Phase 1–2 log redaction remain open |
| **T-06** | **Denial of Service / Quota Abuse** | Unauthenticated public endpoint drains LLM quota or floods serverless functions. | Former unauthenticated chat proxy in `jenr8ed-live-ui`. | Disabled (`503 FEATURE_DISABLED`); re-enable only behind auth + rate limit + payload caps + header-based key. Per-step timeouts and retry caps in Core. | Immediate / Phase 2 | **Remediated 2026-12-27; re-verified 2026-12-30** (`503`, `evidence_hash 6fc5361e`); Core timeouts/retry caps remain Phase 1–2 |
| **T-07** | **Elevation of Privilege** | Agent invokes destructive MCP tool, arbitrary shell, or container escape via Docker socket. | MCP exposes archive with advisory hint only; compose mounts Docker socket with host networking. | `requires_approval` enforcement in Core policy for `external_write`/`destructive`; prohibit raw `shell=True`; remove/isolate Docker socket and host networking; scoped per-role credentials; branch protection. | **G0 / Phase 1** | **G0 remediated 2026-12-30 with accepted gaps** (`evidence_hash 6fc5361e`); scoped per-role credentials (before E1), MCP read/write split, and Core approval enforcement remain open |

---

## 4. Prioritized Remediation Backlog & Status

Tracked from the 2026-12-27 Phase 0 Audit; remediated in owning repositories without modifying JAIOS core boundaries. Owner records date + evidence per item; secret values are never recorded.

### P0 — G0 gate: required before agent write access

Consolidated verification (2026-12-30): **7/7 PASS** (`evidence_hash 6fc5361e`).

| # | Target | Issue | Required remediation | Status |
|---|---|---|---|---|
| G0-1 | Local workspace compose setup | Hardcoded secret in plaintext compose configuration | Rotate immediately (assume compromised); Doppler injection; scan for other copies | **Remediated 2026-12-30.** Compose configuration clean, exposed credentials rotated or retired, verification PASS. One deferred secret provisioning remains, required before first use of the affected service; the old value must never be reused. |
| G0-2 | Local workspace compose setup | Privileged container config (Docker socket mount / host networking) | Remove/isolate privileged mounts, or stop the service | **Pass and owner sign-off complete 2026-12-30.** Active compose set verified clean; legacy host-networking configurations retired. |
| G0-3 | `jenr8ed-live-ui` chat endpoint | Unauthenticated LLM proxy | Disabled 2026-12-27 (`503`, production verified); re-confirm still disabled, no equivalent proxy elsewhere | **Remediated, re-verified 2026-12-30** (endpoint returns 503). |
| G0-4 | Local workspace folders | Plaintext credential files in agent-reachable paths | Migrate to Doppler, rotate if ever committed/shared, delete plaintext; confirm workspace root is clean | **Remediated 2026-12-30.** Credential files moved out of the synced workspace, exposed credentials rotated, fresh credentials issued. Sync-history purge remains as hygiene only. |
| G0-5 | Local Git configuration | Plaintext credential helper; wildcard `safe.directory` | OS credential manager; scope `safe.directory` to named repos | **Remediated — verified 2026-12-30** (jaios-verify PASS) |
| G0-6 | `jaios-agentic-core` repository | Agent write access not yet constrained | Branch protection on `main`; scoped expiring per-role credentials; secret scanning + push protection | **Remediated 2026-12-30 with accepted gap.** Branch protection, secret scanning, and push protection verified; scoped per-role credentials deferred by owner decision, required before first agent write assignment. |
| G0-7 | `jaios-notion-gateway` MCP endpoint | Destructive operations reachable with shared credential; advisory hints only | Disable/scope-limit destructive ops until Core approval tokens exist; split read vs write credentials | **Remediated 2026-12-30 with accepted gap.** Destructive operation gated behind explicit enablement, timing-safe auth, unauthenticated requests rejected (401) in production. Read/write credential split and database allowlist enforcement remain P1 follow-ups. |

### P1 — Required before first external-write or destructive tool

| Target | Issue | Required remediation | Status |
|---|---|---|---|
| `jaios-notion-gateway` | Non-constant-time bearer comparison; unvalidated ID path interpolation; unapproved destructive archive; unimplemented redaction; synthetic success logs | Timing-safe comparison; strict UUID validation; approval enforcement; redactor; honest status labels; unit tests in CI | Open |
| Local workstation | Plaintext `.env` files contradict Doppler-only policy | Migrate to Doppler; remove plaintext files (also G0-4) | Open |
| Doppler / CI | Injection path consistency | Confirm Doppler-only injection in CI and local; no secrets in logs/artifacts | Unverified |

### P2 — Backlog

| Target | Issue | Required remediation | Status |
|---|---|---|---|
| Portfolio app | Unverified Postgres TLS; raw error messages; missing CI on `main`; unrated Gemini endpoint | Verified TLS; sanitized errors; rate limits; restore CI | Open |
| Android client | Committed build cache; client-side API key pattern | Remove cache from Git tracking; authenticated backend proxy before release beyond personal dev | Open |
| All active repos | Secret scanning coverage | Automated secret scanning in CI everywhere; quarterly rotation review | Open |

---

## 5. Documentation hygiene

After P0 remediation is verified, generalize local paths and specific exposure details in this public document, keeping the threat, control, status, and dates. Specifics move to a private owner note. If any secret value ever appeared in public docs or Git history, rotation under G0 is the remedy and is noted explicitly.

## 6. Review cadence

- Re-review at each milestone gate (G0, G1 contract freeze, G4 merge review) and whenever a new tool risk tier, surface, or provider is introduced.
- Status changes require evidence. An item is never marked remediated on assertion alone.
