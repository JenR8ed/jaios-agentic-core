# JAIOS Phase 0 — Architecture Discovery & Repository Audit Snapshot

**Audit Date:** 2026-12-27  
**Mode:** Strictly read-only pre-baseline discovery across `C:\Users\jen-i`, WSL2 `Ubuntu-22.04` (`~/secure_agent_workspace`), `D:\JAIOS`, `D:\jenr8ed_github`, `E:\Repositories`, and read-only GitHub metadata (`JenR8ed/*`).  
**Redaction Policy:** Zero secret values recorded. Only file locations, variable names, and control findings are documented.

---

## 1. Baseline Finding Summary

Prior to Phase 0 baseline creation:
- **`JenR8ed/jaios-agentic-core`** existed only on GitHub (`main` at `0c81465`, 2026-09-28) with two files (`README.md`, `LICENSE`), zero source code, zero schemas, zero tests, and zero CI. It was not cloned locally.
- **Working engineering components** existed across satellite repositories (`AI-List-Assist`, `jaios-notion-gateway`, `AI-Agentic-Terminal-Portfolio`, and private Android `jenr8ed-ai-os`), but without shared contracts, a unified runtime, or consistent workspace governance.
- **Multi-clone drift** was widespread across Windows, WSL2, and `D:\` checkouts (`AI-List-Assist` 40 commits behind on Windows and detached `HEAD` in WSL2; `AI-Agentic-Terminal-Portfolio` ahead 3/behind 16 on Windows and behind 33 in WSL2 with dirty working trees).

---

## 2. Repository Maturity Snapshot (Pre-Phase 0)

| Repository | Verified Evidence | Pre-Phase 0 Maturity |
|---|---|---|
| `jaios-agentic-core` | `README.md` + `LICENSE` only on GitHub `main` | Documented / Placeholder only |
| `jaios-notion-gateway` | TS ESM Vercel functions (`api/webhook.ts`, `api/mcp.ts`), `scripts/log-deploy.js`, Python `jaios_sync/` worker, passing GitHub Actions CI (`deploy.yml`), zero unit tests (`npm test` exits 1) | Partially implemented |
| `jenr8ed-deploy-kit` | GitHub Actions templates, Cloudflare migration docs, duplicate CJS `notion/sync-deployment.js` (`NOTION_API_KEY`), no CI/tests | Scaffolded / Templates |
| `hermes-agentic-model-picker-demo` | 90-line Gradio UI mock (`app.py`), zero LLM calls, no tests/CI | Mock demo only |
| `AI-List-Assist` | Flask 3.1 + Pydantic v2 + PostgreSQL (`psycopg[binary]`) + Redis + 32 pytest suites + 5 passing CI workflows + `services/confidence_gate.py` (0.85 HITL gate + OCR injection guardrail); stray `package.json` (`notion-unified-webhook`) | Implemented and verified |
| `AI-Agentic-Terminal-Portfolio` | React 19 / Vite 6 / Express 4 (`api/index.ts`) / Drizzle + `pg` / Firebase Auth / strict `firestore.rules` / CSP headers / disabled legacy `functions/api/chat.js`; `.github/workflows` missing on `main` | Implemented (production portfolio) |
| `jenr8ed-live-ui` | Static `public/index.html` + unauthenticated `functions/api/chat.js` proxying deprecated `gemini-1.5-flash` with API key in URL query string; no tests/CI | Unhardened prototype |
| `JenR8ed/jenr8ed-ai-os` *(private)* | Kotlin 2 / Compose Android app + Room + Firestore + Firebase Auth/App Check + 3 Robolectric test suites; ~10 MB `.gradle/` binary cache committed to Git; no CI | Implemented mobile client |
| WSL2 `projects/jenr8ed-ai-os` | Uncommitted Google Apps Script (`.gs`) social publishing automation (`clasp.json`, `.github/workflows/clasp-deploy.yml`) | Uncommitted local scripts |

---

## 3. Critical Risks Carried into Security Remediation Backlog

1. **Critical:** Hardcoded plaintext Cloudflare Tunnel token in `~/secure_agent_workspace/docker-compose.yml` alongside `network_mode: host` and `/var/run/docker.sock` mount.
2. **High:** Unauthenticated public Gemini proxy in `jenr8ed-live-ui/functions/api/chat.js` (deprecated `gemini-1.5-flash`, query-string API key, no rate limit).
3. **High:** Plaintext `.env` / OAuth token files on local disk contradicting Doppler-only policy (`antigravity/jenr8ed-ai-os/.env`, `07_2026-06-08_Antigravity_Orchestrator/.env`, `ai-jenr8ed-agentic-inbox/{credentials,token}.json`) plus `credential.helper=store` and `safe.directory=*` in Windows `.gitconfig`.
4. **High:** `jaios-notion-gateway/api/mcp.ts` uses non-constant-time Bearer token comparison, interpolates unvalidated `database_id`/`page_id` into Notion REST paths, and permits destructive `notion_update_task` (`archived: true`) without server-side HITL approval enforcement.
5. **Medium:** `AI-Agentic-Terminal-Portfolio/src/db/index.ts` sets `ssl: { rejectUnauthorized: false }` for non-localhost PostgreSQL connections; `jaios-notion-gateway/api/webhook.ts` logs synthetic `status: 'success'` without executing downstream actions or PII redaction.

See [Security Threat Model](../security/threat-model.md) for full remediation tracking and [Repository Responsibilities](../architecture/repository-responsibilities.md) for approved ownership resolutions.
