# JAIOS Repository Responsibilities & Ownership Matrix

**Document Status:** Phase 0 Baseline (Approved Ownership Decisions Reflected)  
**Canonical Local Workspace:** WSL2 `Ubuntu-22.04` at `~/secure_agent_workspace/` (Linux-first; aligns with installed Doppler CLI and sibling JAIOS repositories).

This document eliminates overlapping responsibilities across the JenR8ed / JAIOS ecosystem. Every capability has **one authoritative owning repository**. Existing repositories are extended or isolated rather than rewritten unnecessarily.

---

## 1. Authoritative Ownership Matrix

| Repository | Architectural Layer | Owns (Single Responsibility) | Explicitly Does NOT Own | Current Maturity (2026-12-27) | Canonical Local Path (WSL2) |
|---|---|---|---|---|---|
| **`jaios-agentic-core`** | **Core OS Nucleus** | Canonical contracts & versioned JSON Schemas (`schemas/v1/`), Python workflow engine, deterministic state machine, policy & HITL approval gate engine, provider-independent runtime interfaces, local-first run/audit ledger, evaluation harness, and architecture ADRs. | Notion HTTP/MCP adapters, Vercel/Cloudflare deploy templates, portfolio UI, mobile UI, or domain-specific eBay/e-commerce business logic. | Phase 0 baseline (this branch); Python skeleton in Phase 1 | `~/secure_agent_workspace/jaios-agentic-core` |
| **`jaios-notion-gateway`** | **Knowledge & Ops Integration Boundary** | All Notion API integrations: inbound Notion webhooks (`api/webhook.ts`), Notion MCP server boundary (`api/mcp.ts`), local FSAD-to-Notion sync daemon (`jaios_sync/`), and canonical Notion deployment audit logging (`scripts/log-deploy.js`). | Core workflow orchestration, HITL approval policy ownership, CI/CD workflow templates, or secret storage. | Partially implemented; Vercel CI/CD passing; zero unit tests | `~/secure_agent_workspace/jaios-notion-gateway` |
| **`jenr8ed-deploy-kit`** | **Governance, CI/CD & Runbooks** | Reusable GitHub Actions templates, deployment/migration scripts, repo scaffolding templates, Cloudflare/Vercel operational runbooks, and org-wide handoff conventions. | Live Notion API logging implementations (deprecate `notion/sync-deployment.js` in favor of `jaios-notion-gateway/scripts/log-deploy.js`), application runtimes, or workflow state. | Scaffolded templates & migration docs (remote only; needs canonical clone) | `~/secure_agent_workspace/jenr8ed-deploy-kit` *(planned clone)* |
| **`AI-List-Assist`** | **Applied AI Product (Domain App)** | Multimodal eBay product intake, valuation, listing synthesis, taxonomy mapping, and domain-specific HITL review queue (`services/confidence_gate.py`). Serves as the reference applied-AI consumer of JAIOS patterns. | General-purpose JAIOS orchestration, Notion webhooks, or cross-repo governance. *(Remove stray `package.json` named `notion-unified-webhook`.)* | Implemented & verified (Flask + Pydantic + 32 pytest suites + CI) | `~/secure_agent_workspace/AI-List-Assist` *(reconcile detached HEAD & retire drifted Windows clone)* |
| **`AI-Agentic-Terminal-Portfolio`** | **Public Portfolio & Showcase** | Public portfolio site (`jenr8edai.com`), interactive engineering demos, Firebase-authenticated portfolio AI helpers, and contact form endpoints. | JAIOS core runtime, multi-repo orchestration, or primary command center state. | Implemented (Vite/React/Express on Vercel; local clones drifted) | `~/secure_agent_workspace/projects/AI-Agentic-Terminal-Portfolio` *(reconcile Windows/`D:\` clones)* |
| **`jenr8ed-live-ui`** | **Public Edge Landing Page** | Lightweight static landing/routing surface at `jenr8ed.live` (Cloudflare Pages). | Unauthenticated LLM proxying (disable or gate `functions/api/chat.js`), core agent state, or authenticated command center workflows. | Minimal static HTML + unhardened edge function (remote only) | `~/secure_agent_workspace/jenr8ed-live-ui` *(optional clone)* |
| **`hermes-agentic-model-picker-demo`** | **Standalone Routing Demo / Sandbox** | Public Hugging Face Gradio UI demonstrating model-role selection concepts. | Production model routing or provider abstraction (those live in `jaios-agentic-core` starting in Phase 2). | Mock UI demo only (no LLM calls, no tests) | `~/secure_agent_workspace/hermes-agentic-model-picker-demo` |
| **`JenR8ed/jenr8ed-ai-os`** *(private)* | **Mobile Client (Android)** | Kotlin / Jetpack Compose Android mobile client (Room local cache, Firestore personal sync, Firebase Auth/App Check, voice/image UI). Future consumer of JAIOS core APIs. | JAIOS OS nucleus, canonical MCP tool registry, or cross-platform policy enforcement. *(Recommended future rename: `jaios-android-client`.)* | Implemented Android app with 3 Robolectric tests; commits `.gradle/` cache | Separate mobile checkout *(remove unversioned copy or standardize under `~/secure_agent_workspace/clients/`)* |
| **`projects/jenr8ed-ai-os`** *(WSL2 local GAS)* | **Publishing Automation (GAS)** | Standalone Google Apps Script social publishing scripts (`ApprovalQueue.gs`, `HaltGuard.gs`, `PublishManager.gs`, `clasp.json`). | JAIOS OS nucleus or Android client functionality. Must be separated/renamed (e.g., `jenr8ed-publishing-gas`) or archived to eliminate naming collision. | Uncommitted local `master` (no remote) | Separate/archive out of `jenr8ed-ai-os` namespace |
| **`JenR8ed/.github`** | **GitHub Org Profile & Defaults** | GitHub organization profile `README.md`, org-level issue/PR defaults, and pointer to `jaios-agentic-core` as technical SOT. | Architecture blueprints, schemas, or per-repo SOT drift copies. | Docs only (stale local branch `feat/jaios-governance-init`) | `~/secure_agent_workspace/.github` |
| **Planned Surfaces (Phase 3+)** | **VS Code Extension & Web Command Center** | TypeScript VS Code extension (local developer surface) and TypeScript Web Command Center (cloud-accessible dashboard) consuming `jaios-agentic-core` typed APIs/contracts. | Direct LLM orchestration or policy logic bypassing `jaios-agentic-core`. | Proposed / Deferred until Phase 1–2 exit | `apps/vscode-extension` & `apps/web-command-center` (or dedicated repos consuming `schemas/v1/`) |

---

## 2. Resolved Ownership Conflicts (Phase 0 Exit Evidence)

All ownership overlaps discovered in the [Phase 0 Audit](../audits/2026-12-27-phase-0-discovery-audit.md) are formally resolved as follows:

1. **OS Nucleus vs. Android App vs. Apps Script (`jenr8ed-ai-os` three-way collision):**
   - **Resolution:** `jaios-agentic-core` is the **sole JAIOS architecture and runtime nucleus**. `JenR8ed/jenr8ed-ai-os` is scoped strictly as an **Android mobile client**. WSL2 `projects/jenr8ed-ai-os` (Google Apps Script) is classified as **separate publishing automation** outside the JAIOS core boundary.
2. **Notion Deploy Logging & Integration Split (`jaios-notion-gateway` vs. `jenr8ed-deploy-kit`):**
   - **Resolution:** `jaios-notion-gateway` is the **sole owner** of Notion API calls, webhooks, MCP server endpoints, FSAD-to-Notion sync, and deploy-log writes (`scripts/log-deploy.js`, `NOTION_TOKEN`). `jenr8ed-deploy-kit` owns **CI/CD workflow templates, deployment scripts, and migration runbooks**, invoking `jaios-notion-gateway`'s contract rather than maintaining a duplicate CJS logger (`notion/sync-deployment.js`, `NOTION_API_KEY`).
3. **Architecture Source of Truth (`D:\JAIOS\*.docx`, `Downloads/JAIOS_SOT.md`, `.github/JAIOS_SOT.md`):**
   - **Resolution:** Git inside `jaios-agentic-core/docs/` and `jaios-agentic-core/schemas/` is the **technical source of truth**. Word documents and Downloads snapshots are historical reference artifacts only. Notion serves as the human-readable operational view synchronized non-destructively from Git/runtime events.
4. **Canonical Local Development Root (Windows vs. WSL2 vs. `D:\`):**
   - **Resolution:** **WSL2 `Ubuntu-22.04` (`~/secure_agent_workspace/`)** is the canonical local workspace root for JAIOS development. Duplicate clones on Windows (`C:\Users\jen-i\...`) and `D:\jenr8ed_github\...` must be reconciled (preserving uncommitted edits) and retired to prevent branch drift.

---

## 3. Repository Dependency Rules

To prevent circular dependencies and architectural erosion:

- **`jaios-agentic-core`** MUST NOT import code from product apps (`AI-List-Assist`, `AI-Agentic-Terminal-Portfolio`, `jenr8ed-live-ui`, `jenr8ed-ai-os`).
- **Gateways (`jaios-notion-gateway`)** MUST conform to `jaios-agentic-core/schemas/v1/` event/audit contracts and MUST NOT own multi-step workflow state or approval policy decisions.
- **UI & Client Surfaces** (future VS Code extension, Web Command Center, Android client) MUST interact with `jaios-agentic-core` through typed contracts rather than calling privileged tools directly.
- **Applied AI Products (`AI-List-Assist`)** may selectively adopt `jaios-agentic-core` contracts and policy primitives incrementally without forced rewrites.
