# ADR-0004: Local-First Persistence with Neon/PostgreSQL Promotion Path

- **Status:** Proposed (Phase 0 Baseline)
- **Date:** 2026-12-27
- **Deciders:** Jennifer McKinley (`@JenR8ed`)

## Context

The Phase 0 audit found five different persistence technologies across the ecosystem with no unified ownership: SQLite + `psycopg` PostgreSQL + Redis (`AI-List-Assist`), Drizzle ORM + `pg` + Firestore (`AI-Agentic-Terminal-Portfolio`), Room + Firestore (`jenr8ed-ai-os` Android), local JSON sidecars (`.jaios-sync-state.json` in `jaios_sync`), and an unused root `prisma.config.ts` in `~/secure_agent_workspace`. Adopting a cloud database prematurely in Phase 1 would violate local-first developer ergonomics and add credential/network dependencies to unit and contract tests.

## Decision

1. **Repository Port Pattern (`jaios_core.storage`):** Define narrow Python repository protocols (`RunStore`, `ApprovalStore`, `AuditLogStore`) operating strictly on `v1` typed models.
2. **Local-First Default (Phases 1–2):**
   - Persist `WorkflowRun` and `ApprovalRequest` state in a local **SQLite** database (WAL mode, stored in a configurable runtime state directory outside Git-tracked source trees).
   - Emit `AuditEvent` records to both SQLite and an optional append-only **JSONL** file for easy CLI inspection and log shipping.
   - Maintain FSAD (Filesystem-as-Database) Markdown files as human-readable workspace artifacts, synced non-destructively to Notion only via `jaios-notion-gateway/jaios_sync/`.
3. **Explicit Promotion Trigger to Neon/PostgreSQL (Phase 3+):**
   - Introduce a `NeonPostgresStore` implementation (using `psycopg` v3 with **verified TLS**: `sslmode=verify-full`, never `rejectUnauthorized: false`) **only when** the cloud-accessible Web Command Center or multi-machine remote workers require shared durable state across devices.
   - Credentials injected strictly via Doppler (`DATABASE_URL`).

## Consequences

### Positive
- Phase 1 and Phase 2 remain 100% runnable offline/locally with zero cloud database provisioning or secrets.
- Clean migration path to Neon/PostgreSQL without rewriting workflow or policy logic.
- Eliminates TLS misconfiguration observed in `AI-Agentic-Terminal-Portfolio/src/db/index.ts`.

### Trade-offs & Follow-ups
- Schema migrations must remain disciplined once SQLite tables are defined in Phase 1 so the future PostgreSQL adapter stays 1:1 compatible.
- The unused `~/secure_agent_workspace/prisma.config.ts` is not part of JAIOS core and should not be adopted as a core dependency.
