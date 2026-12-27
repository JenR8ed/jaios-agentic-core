# JAIOS System Boundaries & Architectural Layers

**Document Status:** Phase 0 Baseline  
**Applies To:** All JAIOS Core, Gateway, Client, and Automation components.

---

## 1. Architectural Direction & Core Invariants

JAIOS is a **local-first, hybrid AI engineering operating system** that pairs a local VS Code developer workflow with a cloud-accessible web command center, anchored by a single modular Python nucleus (`jaios-agentic-core`).

### Non-Negotiable Architectural Invariants
1. **Deterministic workflows before autonomous behavior:** Orchestration runs as an explicit, inspectable state machine. Probabilistic model calls occur only inside bounded, schema-validated workflow steps.
2. **Typed contracts across every boundary:** All tasks, runs, steps, tool calls, approval requests, and audit events conform to versioned schemas (`schemas/v1/*.schema.json`).
3. **Human approval before consequential side effects:** Any action classified as `external_write` or `destructive` (or high-risk `local_write` / shell execution outside allowlists) MUST pause execution and require an explicit, audited human decision before side effects execute.
4. **MCP is an interoperability boundary, not an owner of state or policy:** MCP servers (such as `jaios-notion-gateway/api/mcp.ts`) translate validated tool requests to external APIs. Workflow state, authorization policy, and approval enforcement reside in `jaios-agentic-core`.
5. **Local-first execution, cloud-optional durability:** Developers must be able to execute and verify workflows locally (and hermetically in CI without live provider keys). Shared cloud persistence (Neon/PostgreSQL) is introduced only when multi-surface durability is justified.
6. **Zero-trust secrets via Doppler:** No plaintext `.env` files or hardcoded tokens in repositories or compose files. Secrets are injected at runtime via Doppler (local WSL2 + CI) or managed platform secret stores synced from Doppler.
7. **Three distinct Sources of Truth:**
   - **Git** (`jaios-agentic-core` and project repos): technical source of truth for code, ADRs, schemas, and policies.
   - **Figma**: visual design source of truth for UI components and layouts.
   - **Notion**: human-readable operational knowledge base, task views, and deployment audit dashboard (populated non-destructively via `jaios-notion-gateway`).

---

## 2. Layered System Boundary Model

```text
+-----------------------------------------------------------------------------+
| LAYER 1: INTERACTION SURFACES (TypeScript / Mobile)                         |
|  - VS Code Extension (Local Dev Surface — Phase 3+)                         |
|  - Web Command Center (Cloud Dashboard — Phase 3+)                          |
|  - CLI (`jaios-core` — Phase 1)                                             |
|  - Android Mobile Client (`jenr8ed-ai-os` — Isolated Client)                |
+------------------------------------+----------------------------------------+
                                     | Typed v1 Contracts (JSON / HTTP / IPC)
                                     v
+-----------------------------------------------------------------------------+
| LAYER 2: CORE NUCLEUS (`jaios-agentic-core` — Python 3.12+)                 |
|  1. Contract & Schema Validation Layer (`jaios_core.contracts`)             |
|  2. Deterministic Workflow Engine & State Machine (`jaios_core.workflow`)   |
|  3. Policy Engine, Workspace Sandbox & HITL Gate (`jaios_core.policy`)      |
|  4. Provider-Independent Agent Runtime (`jaios_core.runtime` — Phase 2)     |
|  5. Structured Telemetry, Correlation IDs & Audit Ledger (`jaios_core.audit`)|
|  6. Persistence Port (`jaios_core.storage`: SQLite local -> Neon/PG cloud)  |
+------------------------------------+----------------------------------------+
                                     | Policy-Checked Tool & Adapter Calls
                 +-------------------+-------------------+
                 |                                       |
                 v                                       v
+-------------------------------------+  +------------------------------------+
| LAYER 3A: MODEL PROVIDERS (Phase 2) |  | LAYER 3B: INTEROP & TOOL BOUNDARIES|
|  - MockProvider (Phase 1 fixtures)  |  |  - Local Workspace FS/Git Tools    |
|  - Primary SDK Runtime (Phase 2:    |  |    (confined to allowlisted root)  |
|    OpenAI Agents SDK vs Google ADK) |  |  - MCP Boundary Clients            |
|  - Secondary Fallback Providers     |  |    (`jaios-notion-gateway`, etc.)  |
|    (Gemini / OpenAI / Anthropic /   |  |  - CI/Deploy Hooks                 |
|     local Ollama via adapter)       |  |    (`jenr8ed-deploy-kit` templates)|
+-------------------------------------+  +------------------------------------+
```

---

## 3. Explicit Boundary Contracts

### 3.1 Core ↔ Interaction Surfaces (CLI / VS Code / Web / Mobile)
- **Allowed:** Submitting `Task` payloads, querying `WorkflowRun` status and `AuditEvent` timelines, approving/rejecting pending `ApprovalRequest` objects, viewing redacted tool outputs.
- **Forbidden:** Directly mutating run state files, bypassing `jaios_core.policy` to invoke destructive MCP tools, or holding long-lived provider master keys in browser/mobile bundles.

### 3.2 Core ↔ Agent Runtime & Model Providers
- **Allowed:** Core invokes a `ModelProvider` / `AgentRuntime` adapter with bounded context, explicit tool schemas, timeout budgets, and retry policies; receives typed structured outputs and proposed tool calls.
- **Forbidden:** Model outputs directly executing filesystem mutations, shell commands, git pushes, deployments, or Notion writes without passing through the Core Policy & HITL Gate.
- **Prompt-Injection Isolation:** External untrusted text (OCR output, webhook bodies, web pages, Notion page content, repository READMEs) is tagged as **untrusted data**, never system instructions, and screened via deterministic guardrails before model or tool consumption (generalizing `AI-List-Assist/services/confidence_gate.py`).

### 3.3 Core ↔ MCP Gateways (`jaios-notion-gateway` and future MCP servers)
- **Allowed:** Stateless (or minimally cached) translation between typed tool arguments and external API calls, with input validation, authentication, rate-limit handling, and structured error envelopes.
- **Forbidden:** Storing workflow state machines in MCP servers, relying solely on advisory MCP annotations (`destructiveHint: true`) as security enforcement, or mutating external systems without an approved invocation token from Core.

### 3.4 Core ↔ Local Workspace & Filesystem
- **Allowed:** Path-canonicalized reads/writes strictly within an explicitly configured `workspace_root` (verified via `Path.resolve().is_relative_to(workspace_root)`), with symlink-escape rejection and explicit denylists for credential files (`.env*`, `credentials.json`, `token.json`, `*.pem`, `*.key`, `.git/config` credentials).
- **Forbidden:** Unrestricted shell execution (`shell=True` with interpolated model output), writing outside workspace boundaries, or committing secrets.

### 3.5 Core ↔ Persistence
- **Local-First Default (Phase 1):** SQLite database + optional append-only JSONL audit log stored in a dedicated runtime state directory (never mixed with source code commits).
- **Cloud Shared Persistence (Deferred until Web Command Center requires it):** Neon/PostgreSQL behind the same Python repository protocol, using verified TLS (`rejectUnauthorized: true` / `sslmode=verify-full`) and Doppler-injected credentials.

---

## 4. Language & Technology Boundary Policy

| Boundary | Standard Stack | Rationale |
|---|---|---|
| Core Orchestration, Contracts, Policy, Eval, CLI | **Python 3.12+**, Pydantic v2, `pytest`, `ruff`, `mypy`/`pyright` | Aligns with `AI-List-Assist`, `jaios_sync`, OpenAI Agents SDK, Google ADK, and AI/ML evaluation ecosystem. |
| Cross-Language Schema Exchange | **JSON Schema Draft 2020-12** (`schemas/v1/*.schema.json`) | Generated/validated from Pydantic v2 models in Python and consumed by TypeScript (Zod) without hand-drifting types. |
| VS Code Extension & Web Command Center | **TypeScript (strict ESM)**, React/Vite (web), VS Code Extension API | Matches `AI-Agentic-Terminal-Portfolio` and `jaios-notion-gateway` TS expertise and native VS Code ecosystem. |
| Notion Edge Gateway | **TypeScript (Vercel Functions)** + **Python (`jaios_sync` Docker worker)** | Preserves existing working deployment in `jaios-notion-gateway`. |
| Secrets Management | **Doppler CLI & Service Tokens** | Single zero-trust secret injection layer across WSL2, CI, and cloud hosts. |
