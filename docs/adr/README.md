# Architecture Decision Records (ADRs)

All major architectural decisions for JAIOS are recorded here in Git inside `jaios-agentic-core` as immutable, dated decision records. New decisions or reversals supersede prior ADRs rather than silently editing history.

## ADR Index

| ID | Title | Status | Scope |
|---|---|---|---|
| [ADR-0001](ADR-0001-core-nucleus-and-repository-boundaries.md) | Core Nucleus & Repository Boundaries | Proposed (Phase 0 Baseline) | Ecosystem topology, language split, `jenr8ed-ai-os` & deploy-kit ownership |
| [ADR-0002](ADR-0002-deterministic-workflow-and-hitl-approval-gates.md) | Deterministic Workflows & HITL Approval Gates | Proposed (Phase 0 Baseline) | State machine, risk tiers, single-use hash-bound human approvals |
| [ADR-0003](ADR-0003-provider-independent-agent-runtime-and-phase2-evaluation.md) | Provider-Independent Agent Runtime & Phase 2 SDK Evaluation | Proposed (Phase 0 Baseline) | Runtime adapter interface, OpenAI Agents SDK vs Google ADK bake-off, fallbacks, evals |
| [ADR-0004](ADR-0004-persistence-local-first-to-neon-postgresql.md) | Local-First Persistence with Neon/PostgreSQL Promotion Path | Proposed (Phase 0 Baseline) | Repository port, SQLite/FSAD local default, Neon/PG promotion triggers |
| [ADR-0005](ADR-0005-secrets-governance-and-workspace-isolation.md) | Secrets Governance (Doppler) & Workspace Isolation | Proposed (Phase 0 Baseline) | Doppler-only runtime injection, WSL2 canonical workspace, path/shell confinement |
| [ADR-0006](ADR-0006-source-of-truth-and-mcp-interoperability-boundary.md) | Source-of-Truth Separation & MCP Interoperability Boundary | Proposed (Phase 0 Baseline) | Git vs Figma vs Notion roles; MCP strictly as stateless transport boundary |
