# ADR-0001: Core Nucleus & Repository Boundaries

- **Status:** Accepted 2026-12-27 (Phase 0 Baseline — Ownership Confirmed by Owner)
- **Date:** 2026-12-27
- **Deciders:** Jennifer McKinley (`@JenR8ed`), Principal Architecture Audit

## Context

The Phase 0 audit revealed that JAIOS functionality and governance were fragmented across 9+ repositories and unversioned folders:
- `jaios-agentic-core` held only `README.md` and `LICENSE`.
- `jenr8ed-ai-os` collided across three distinct artifacts: a private Kotlin/Compose Android app (`JenR8ed/jenr8ed-ai-os`), an uncommitted local Google Apps Script social publishing folder (`~/secure_agent_workspace/projects/jenr8ed-ai-os`), and an unversioned Windows copy (`C:\Users\jen-i\antigravity\jenr8ed-ai-os`).
- Notion deploy logging was duplicated between `jenr8ed-deploy-kit/notion/sync-deployment.js` (CJS, `NOTION_API_KEY`) and `jaios-notion-gateway/scripts/log-deploy.js` (ESM, Zod, `NOTION_TOKEN`).
- Product apps (`AI-List-Assist`, `AI-Agentic-Terminal-Portfolio`, `jenr8ed-live-ui`) evolved independently without shared contracts, and local clones drifted across Windows, `D:\`, and WSL2.

## Decision

1. **`jaios-agentic-core` is the sole JAIOS architecture and runtime nucleus**, developed **Python-first (3.12+)** for backend orchestration, contracts, policy, and evaluation, with **versioned JSON Schemas (`schemas/v1/`)** as the cross-language contract for TypeScript frontends and the future VS Code extension.
2. **Existing repositories are extended or isolated rather than rewritten:**
   - `jaios-notion-gateway` is the **sole owner** of Notion webhooks, Notion MCP tools, FSAD-to-Notion sync (`jaios_sync`), and Notion deploy logging (`scripts/log-deploy.js`).
   - `jenr8ed-deploy-kit` owns **CI/CD workflow templates, deployment scripts, and migration runbooks**, deprecating its duplicate `notion/sync-deployment.js`.
   - `JenR8ed/jenr8ed-ai-os` is scoped strictly as an **Android mobile client** (recommended future rename: `jaios-android-client`), not an OS nucleus.
   - WSL2 `projects/jenr8ed-ai-os` (Google Apps Script) is classified as **separate publishing automation** outside the JAIOS core namespace.
   - `AI-List-Assist`, `AI-Agentic-Terminal-Portfolio`, `jenr8ed-live-ui`, and `hermes-agentic-model-picker-demo` remain independent domain/showcase/demo repositories.
3. **WSL2 `Ubuntu-22.04` (`~/secure_agent_workspace/`)** is the canonical local development root to match Linux-first CI and the installed Doppler CLI.

## Consequences

### Positive
- Zero unresolved ownership overlaps across the JAIOS ecosystem.
- Clean dependency direction: core never imports product apps; gateways and UIs consume core `v1` schemas.
- Eliminates multi-clone branch drift once duplicate Windows/`D:\` clones are reconciled and retired.

### Trade-offs & Follow-ups
- Requires one-time manual reconciliation of dirty Windows/WSL2 clones of `AI-List-Assist` and `AI-Agentic-Terminal-Portfolio`.
- `jenr8ed-deploy-kit` templates must be updated in a future PR to invoke `jaios-notion-gateway`'s deploy-logging contract rather than its deprecated CJS script.
