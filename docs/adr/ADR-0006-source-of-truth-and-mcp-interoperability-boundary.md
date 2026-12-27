# ADR-0006: Source-of-Truth Separation & MCP Interoperability Boundary

- **Status:** Accepted 2026-12-27 (Phase 0 Baseline)
- **Date:** 2026-12-27
- **Deciders:** Jennifer McKinley (`@JenR8ed`)

## Context

Two recurring sources of architectural confusion surfaced during the Phase 0 audit:
1. **Source-of-Truth drift:** Architecture blueprints lived in unversioned `D:\JAIOS\*.docx` files; three separate `JAIOS_SOT.md` files diverged across `.github`, `AI-List-Assist`, and `Downloads`; and Notion was sometimes described as a "single source of truth" for both operations and system state.
2. **MCP boundary creep:** `jaios-notion-gateway/api/mcp.ts` exposes 4 Notion tools (including destructive `notion_update_task` with `archived: true`), while `api/webhook.ts` hints at triggering deploy-kit orchestration directly from Notion events. Allowing MCP servers or Notion webhooks to own workflow state or policy bypasses JAIOS governance.

## Decision

1. **Three Non-Overlapping Sources of Truth:**
   - **Git (`jaios-agentic-core` and project repos)** is the **Technical Source of Truth** for source code, ADRs, versioned schemas, security policies, and CI definitions.
   - **Figma** is the **Visual Design Source of Truth** for UI layouts, design tokens, and interactive prototypes (for future Web Command Center, VS Code webviews, and portfolio surfaces).
   - **Notion** is the **Human-Readable Knowledge & Operations Projection** for task triage, operational dashboards, and deployment logs—populated non-destructively from Git/runtime events via `jaios-notion-gateway`.
2. **MCP Strictly as an Interoperability Boundary:**
   - MCP servers (starting with `jaios-notion-gateway/api/mcp.ts`) act strictly as **stateless protocol adapters** translating validated tool inputs to external APIs.
   - MCP servers MUST NOT own multi-step workflow state, retry orchestration, or approval policy decisions; those belong exclusively in `jaios-agentic-core`.
   - Advisory MCP tool annotations (`readOnlyHint`, `destructiveHint`) are treated as **metadata hints only**, never as sufficient authorization controls. Core policy enforces `ToolManifest` risk tiers and HITL approval gates before dispatching any MCP call.

## Consequences

### Positive
- Eliminates conflicting SOT markdown/Word documents and establishes clear reconciliation priority (`Git > Runtime Ledger > Notion Projection`).
- Keeps `jaios-notion-gateway` small, testable, and replaceable without tangling business logic inside Vercel serverless functions.
- Ensures consistent security enforcement whether a tool runs locally in Python or remotely over MCP.

### Trade-offs & Follow-ups
- `jaios-notion-gateway/api/webhook.ts` should forward validated, signed events into a `Task` intake contract rather than attempting to execute deployment workflows directly inside the webhook handler.
- Existing `JAIOS_SOT.md` copies in `.github` and satellite repos should be trimmed to short pointers referencing `jaios-agentic-core/docs/README.md`.
