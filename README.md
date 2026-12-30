# JAIOS Agentic Core

Deterministic, fail-closed local agent runtime core for the **JenR8ed AI Operating System (JAIOS)**.

> **Current state:** M0.1 local core runtime + CLI (`src/jaios_core/`) implementing the frozen `v1` contracts, read-only workspace confinement (`read_workspace_file`), deterministic state machine, local SQLite WAL + append-only JSONL audit trail, and offline mock vertical slice (`architecture-summary`). Zero provider SDKs, zero network calls, and zero credentials are required in default/CI paths.

## M0.1 Local Quickstart (Fresh Checkout)

Requires [`uv`](https://docs.astral.sh/uv/) (leaves your system Python untouched and provisions Python 3.12+ inside `.venv` per `DR-1`).

```bash
# 1. Provision Python 3.12+ .venv from the pinned lockfile
uv sync --locked --python 3.12

# 2. Verify toolchain floor
.venv/bin/python --version   # expects Python 3.12+

# 3. Run the M0.1 vertical-slice demo (mock mode, zero credentials, zero network)
.venv/bin/jaios-core run \
  --workflow architecture-summary \
  --workspace . \
  --mock \
  --state-dir /tmp/jaios-demo-state \
  --out /tmp/jaios-demo-run.json

# 4. Read-only inspection of a persisted run (replace <run_id> from step 3 output)
.venv/bin/jaios-core inspect --run-id <run_id> --state-dir /tmp/jaios-demo-state
```

By default, state files (`jaios.db` and `audit.jsonl`) are written to `$XDG_STATE_HOME/jaios` (fallback `~/.local/state/jaios`), never inside the inspected workspace repository. Use `--state-dir` to override.

## Verification, Lint, Type & Security Checks

All checks run offline with zero secrets:

```bash
# Full acceptance test suite (contract/drift, unit, integration, security, redaction)
.venv/bin/pytest -v

# Lint and strict static type checks
.venv/bin/ruff check src tests
.venv/bin/mypy src

# Secret hygiene scan (expect 0 findings)
.venv/bin/detect-secrets scan src tests docs schemas pyproject.toml README.md .github/workflows/ci.yml
```

## What JAIOS is

An AI engineering workspace architecture for coordinating:
- agent execution
- project context
- reusable skills
- task/project state
- deployment workflows
- knowledge systems
- human approval boundaries

The goal is a reproducible operating layer for AI-assisted engineering work, not another chat wrapper.

## Architectural model

```text
                 JAIOS
                   |
        +----------+----------+
        v          v          v
      Skills    Projects    Context
        |          |          |
        +----------+----------+
                   |
             Agent Runtime
                   |
          +--------+--------+
          v                 v
       Tools/APIs       Human Gates
          |                 |
          +--------+--------+
                   v
              Verified Work
```

## Design principles

- explicit agent/tool boundaries
- typed state and handoffs
- human approval for consequential actions
- reproducible execution
- minimal secret exposure
- auditable workflows
- provider-agnostic integrations where practical

## Architecture Baseline & M0.1 Specifications

The canonical documentation, `v1` schemas, and M0.1 specifications live in this repository:

- [Architecture Documentation Index](docs/README.md)
- [M0.1 Contract Freeze Specification](docs/m01/contract-freeze.md) and [M0.1 QA Test Plan](docs/m01/test-plan.md)
- [Repository Responsibilities & Ownership Matrix](docs/architecture/repository-responsibilities.md)
- [System Boundaries](docs/architecture/system-boundaries.md)
- [Architecture Diagrams (C4 Context, Container, Lifecycle & Trust Boundaries)](docs/architecture/diagrams.md)
- [Contracts & Lifecycle States (`v1`)](docs/contracts/contracts-and-lifecycle.md) and [`schemas/v1/`](schemas/v1/)
- [Architecture Decision Records (ADRs)](docs/adr/README.md)
- [Security Threat Model](docs/security/threat-model.md) and [Workspace Boundary Policy](docs/security/workspace-boundary-policy.md)
