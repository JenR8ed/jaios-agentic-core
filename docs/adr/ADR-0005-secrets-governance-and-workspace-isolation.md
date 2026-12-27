# ADR-0005: Secrets Governance (Doppler) & Workspace Isolation

- **Status:** Accepted 2026-12-27 (Phase 0 Baseline)
- **Date:** 2026-12-27
- **Deciders:** Jennifer McKinley (`@JenR8ed`)

## Context

Although existing JAIOS documentation mandates *"Zero-Trust Secrets (Doppler): `.env` files are strictly prohibited"*, the Phase 0 audit found material policy drift:
- A plaintext Cloudflare Tunnel token hardcoded in `~/secure_agent_workspace/docker-compose.yml` alongside `network_mode: host` and `/var/run/docker.sock` mounting.
- Plaintext `.env` files in `antigravity/jenr8ed-ai-os/.env` and `07_2026-06-08_Antigravity_Orchestrator/.env`, plus local OAuth `credentials.json`/`token.json` files.
- Doppler CLI (`v3.76.0`) installed in WSL2 (`/usr/bin/doppler`) but absent from Windows `PATH`.
- Windows `~/.gitconfig` configured with `credential.helper=store` and `safe.directory=*`.

## Decision

1. **Doppler as Sole Secrets Source of Truth:**
   - All runtime secrets for JAIOS core, gateways, and sync workers MUST be injected in-memory via `doppler run -- ...` (local WSL2) or Doppler-synced platform/CI secrets (Vercel, GitHub Actions).
   - Committing `.env`, `.env.local`, OAuth tokens, or inline tokens in `docker-compose.yml` is strictly prohibited. Only `.env.example` files containing variable **names** (never values) may be committed.
2. **Canonical WSL2 Development Environment:**
   - Standardize JAIOS development inside WSL2 `Ubuntu-22.04` where Doppler CLI `v3.76.0` is already available.
3. **Mandatory Secret & PII Redaction:**
   - Every `AuditEvent`, log line, and `ApprovalRequest` preview passes through a deterministic redactor stripping known key/token prefixes (`AIza`, `pplx-`, `EIA-`, `sk-`, `ghp_`, `ntn_`, `secret_`, `dp.`, JWTs, Bearer headers, basic-auth URLs) before persistence or display.
4. **Strict Workspace Boundary Confinement:**
   - All local file tools canonicalize paths via `Path.resolve()` and enforce `is_relative_to(workspace_root)` with explicit denylists for credential files and `.git/config`.
   - Shell execution is disabled by default; when enabled in future phases, only allowlisted command templates (no `shell=True` interpolation) with timeouts and HITL approval for non-read-only commands are permitted.

## Consequences

### Positive
- Closes the gap between documented zero-trust posture and actual local/CI operational practice.
- Prevents accidental secret leakage into Git history, Notion audit databases, or LLM prompts.

### Trade-offs & Follow-ups
- **Immediate operator action required outside this repo:** Rotate the Cloudflare Tunnel token in `~/secure_agent_workspace/docker-compose.yml`, remove hardcoded tokens from compose files, and replace Windows `credential.helper=store` with OS-backed credential management.
- CI pipelines across JAIOS repos must add automated secret scanning (e.g., `gitleaks` or `trufflehog`) alongside `pip-audit` / `npm audit`.
