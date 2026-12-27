# JAIOS Architecture Baseline (Phase 0)

This directory contains the canonical Phase 0 architecture documentation for **JenR8ed AI OS (JAIOS)** inside its sole architectural nucleus, `jaios-agentic-core`.

> **Status:** Drafted on branch `docs/phase-0-architecture-baseline` for review. Do not treat Phase 1/2 specifications as implemented runtime behavior until the corresponding milestones pass CI.

## Document Map

### 1. System Architecture & Boundaries
- [Repository Responsibilities](architecture/repository-responsibilities.md) — Authoritative ownership matrix resolving all ecosystem overlaps (`jaios-agentic-core`, `jaios-notion-gateway`, `jenr8ed-deploy-kit`, `AI-List-Assist`, `AI-Agentic-Terminal-Portfolio`, `jenr8ed-live-ui`, `hermes-agentic-model-picker-demo`, `jenr8ed-ai-os`, and GAS publishing automation).
- [System Boundaries](architecture/system-boundaries.md) — Architectural layers, control/data/interoperability boundaries, language split, and strict rules preventing policy/state leakage across MCP or UI surfaces.
- [Architecture Diagrams](architecture/diagrams.md) — C4 Context diagram, C4 Container diagram, Deterministic Workflow & HITL Lifecycle state/sequence diagrams, and Trust Boundaries & Secrets Flow.

### 2. Contracts & Lifecycle States
- [Contracts & Lifecycle Specification](contracts/contracts-and-lifecycle.md) — Versioned `v1` schemas, deterministic state transition tables, correlation ID rules, and Phase 1 Python implementation contract.
- JSON Schemas (`schemas/v1/`):
  - [`task.schema.json`](../schemas/v1/task.schema.json)
  - [`workflow-run.schema.json`](../schemas/v1/workflow-run.schema.json)
  - [`tool-manifest.schema.json`](../schemas/v1/tool-manifest.schema.json)
  - [`approval-request.schema.json`](../schemas/v1/approval-request.schema.json)
  - [`audit-event.schema.json`](../schemas/v1/audit-event.schema.json)

### 3. Architecture Decision Records (ADRs)
- [ADR Index](adr/README.md)
  - [ADR-0001: Core Nucleus & Repository Boundaries](adr/ADR-0001-core-nucleus-and-repository-boundaries.md)
  - [ADR-0002: Deterministic Workflows & HITL Approval Gates](adr/ADR-0002-deterministic-workflow-and-hitl-approval-gates.md)
  - [ADR-0003: Provider-Independent Agent Runtime & Phase 2 SDK Evaluation](adr/ADR-0003-provider-independent-agent-runtime-and-phase2-evaluation.md)
  - [ADR-0004: Local-First Persistence with Neon/PostgreSQL Promotion Path](adr/ADR-0004-persistence-local-first-to-neon-postgresql.md)
  - [ADR-0005: Secrets Governance (Doppler) & Workspace Isolation](adr/ADR-0005-secrets-governance-and-workspace-isolation.md)
  - [ADR-0006: Source-of-Truth Separation & MCP Interoperability Boundary](adr/ADR-0006-source-of-truth-and-mcp-interoperability-boundary.md)

### 4. Security & Trust Boundaries
- [Security Threat Model](security/threat-model.md) — Trust zones, STRIDE analysis, prompt-injection & MCP privilege-escalation defenses, and prioritized ecosystem remediation backlog.
- [Workspace Boundary & Tool Permission Policy](security/workspace-boundary-policy.md) — Explicit tool risk tiers, path confinement, shell execution guardrails, and secret/PII redaction contract.

### 5. Discovery Evidence
- [2026-12-27 Phase 0 Architecture Discovery Audit](audits/2026-12-27-phase-0-discovery-audit.md) — Read-only baseline inventory and gap analysis of the existing JAIOS ecosystem prior to Phase 0 asset creation.

---

## Delivery Roadmap Alignment

| Phase | Deliverable | Exit Criteria |
|---|---|---|
| **Phase 0 — Architecture baseline** *(current)* | Approved architecture docs, diagrams, contracts, ADRs, threat model in `jaios-agentic-core` | Architecture and contracts reviewed; no unresolved ownership conflicts. |
| **Phase 1 — Core contracts & execution skeleton** | Runnable, testable Python core (`src/jaios_core/`) with typed models, versioned schemas, deterministic workflow runner, mock agent, structured logs/correlation IDs/audit events, unit + contract tests | A task can run from intake to verified completion using fixtures, without provider credentials. |
| **Phase 2 — Agent runtime & provider adapters** | One real agent workflow behind a stable interface (prototype OpenAI Agents SDK vs Google ADK on the same use case, pick primary runtime, add model/provider config & fallback, tool schemas/timeouts/retries/guardrails, eval set) | Repeatable agent runs with traceable tool calls and measurable evaluation results. |

---

## Phase 0 Exit Gate Checklist

- [x] Repository responsibilities and system boundaries established with zero unresolved ownership conflicts.
- [x] Architecture context, container, lifecycle, and trust-boundary diagrams created.
- [x] Initial `v1` contracts and lifecycle state machines defined with validated JSON Schemas.
- [x] ADRs authored for all major architectural decisions (including Phase 2 SDK evaluation criteria).
- [x] Security threat model, trust boundaries, and workspace permission policy established.
- [ ] Human architecture review and approval by repository owner (`@JenR8ed`) prior to Phase 1 kickoff.
