# ADR-0002: Deterministic Workflows & Human-in-the-Loop (HITL) Approval Gates

- **Status:** Accepted 2026-12-27 (Phase 0 Baseline; Amended 2026-12-30 per Gate G1 DR-3)
- **Date:** 2026-12-27 (Amended 2026-12-30)
- **Deciders:** Jennifer McKinley (`@JenR8ed`)

## Context

Autonomous agent loops that directly invoke filesystem writes, shell commands, deployments, or external API mutations create unacceptable blast radius, non-reproducible state, and silent failure modes. The Phase 0 audit found two strong, tested HITL patterns already working in the ecosystem—`AI-List-Assist/services/confidence_gate.py` (confidence `< 0.85` async review queue + OCR prompt-injection guardrail) and `jenr8ed-ai-os/CompanionAgentGovernanceTest.kt` (read auto-execution vs write `proposedAction` gating)—while `jaios-notion-gateway/api/mcp.ts` currently permits destructive Notion mutations (`archived: true`) without server-side approval enforcement.

## Decision

1. **Deterministic state machine first:** Every JAIOS task executes inside a registered, deterministic workflow state machine (`QUEUED -> PLANNING -> RUNNING -> [AWAITING_APPROVAL -> RUNNING] -> VERIFYING -> COMPLETED | FAILED | CANCELLED`). Agents are invoked only inside bounded workflow steps and never own top-level control flow.
2. **Mandatory risk-tiered tool policy:** Every tool declares a `risk_tier` (`read`, `local_write`, `external_write`, `destructive`) in `schemas/v1/tool-manifest.schema.json`.
   - `external_write` and `destructive` tools **MUST** set `requires_approval: true` (enforced by JSON Schema `if/then` constraint and runtime policy engine).
   - `local_write` defaults to approval-required unless explicitly scoped to a sandboxed workspace branch policy.
3. **Cryptographically bound, expiring approvals:** Each `ApprovalRequest` binds to a SHA-256 `action_hash` over `(tool_name, canonical_json(arguments), workspace_root, tool_manifest_version, environment)` *(amended 2026-12-30 under Gate G1 DR-3 to bind `tool_manifest_version` and `environment` in addition to the initial 3-tuple)* and carries a strict `expires_at` TTL. Approvals are single-use and fail closed on expiry, hash mismatch, or missing decision.
4. **Prompt-injection boundary:** Untrusted external content (`untrusted_inputs`) is explicitly separated from workflow instructions and screened deterministically before reaching model prompts or tool dispatchers.

## Consequences

### Positive
- Guarantees zero unapproved external or destructive side effects—even if a model hallucinates or suffers indirect prompt injection.
- Enables deterministic, credential-free Phase 1 end-to-end testing using fixture tasks and a `MockAgentAdapter`.
- Directly generalizes proven engineering patterns from `AI-List-Assist` and `jenr8ed-ai-os`.

### Trade-offs & Follow-ups
- Introduces pause/resume latency for human approvals on consequential steps; operators must have ergonomic approval surfaces (CLI in Phase 1, VS Code & Web Command Center in Phase 3+).
- `jaios-notion-gateway/api/mcp.ts` must be updated in a subsequent hardening task to enforce approval/scope verification rather than relying solely on advisory MCP `destructiveHint` annotations.
