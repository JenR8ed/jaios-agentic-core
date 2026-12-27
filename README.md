# JAIOS Agentic Core

Core scaffold for the **JenR8ed AI Operating System (JAIOS)**.

> **Current state:** Early architecture / scaffold. This repository is intentionally small while the surrounding JAIOS system is being standardized.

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

```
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

## Architecture Baseline (Phase 0)

The canonical Phase 0 architecture documentation and `v1` schemas live in this repository:

- [Architecture Documentation Index](docs/README.md)
- [Repository Responsibilities & Ownership Matrix](docs/architecture/repository-responsibilities.md)
- [System Boundaries](docs/architecture/system-boundaries.md)
- [Architecture Diagrams (C4 Context, Container, Lifecycle & Trust Boundaries)](docs/architecture/diagrams.md)
- [Contracts & Lifecycle States (`v1`)](docs/contracts/contracts-and-lifecycle.md) and [`schemas/v1/`](schemas/v1/)
- [Architecture Decision Records (ADRs)](docs/adr/README.md)
- [Security Threat Model](docs/security/threat-model.md) and [Workspace Boundary Policy](docs/security/workspace-boundary-policy.md)

## Roadmap

1. Define core agent state and contracts
2. Formalize skill/tool interfaces
3. Add execution and verification lifecycle
4. Connect deployment and knowledge services
5. Add evaluation/telemetry primitives
6. Document reusable agent patterns

Read this repository as the **architecture nucleus**, not as a claim that the full JAIOS vision is already implemented here.