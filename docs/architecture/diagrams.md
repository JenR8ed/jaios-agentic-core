# JAIOS Architecture Diagrams (Phase 0)

This document provides the canonical **C4 Context**, **C4 Container**, **Workflow & HITL Lifecycle**, and **Trust Boundary & Secrets Flow** diagrams for JAIOS. All diagrams reflect the target architecture anchored in `jaios-agentic-core` while accurately noting current implementation status.

---

## 1. System Context Diagram (C4 Level 1)

```mermaid
flowchart TB
    Dev["Engineer / Operator (@JenR8ed)"]

    subgraph JAIOS["JenR8ed AI OS (JAIOS)"]
        Core["JAIOS Core Nucleus\n(jaios-agentic-core)"]
        Surfaces["Hybrid Surfaces\n(CLI, VS Code Ext, Web Command Center)"]
        Gateway["Notion Interop Gateway\n(jaios-notion-gateway)"]
    end

    Git["Git / GitHub\n(Technical Source of Truth)"]
    Figma["Figma\n(Visual Design Source of Truth)"]
    Notion["Notion Command Center\n(Human-Readable Knowledge & Ops)"]
    Doppler["Doppler\n(Secrets Source of Truth)"]
    Providers["LLM Providers\n(Gemini, OpenAI, Anthropic, Local)"]
    Apps["Applied AI & Ecosystem Repos\n(AI-List-Assist, Portfolio, Android Client)"]
    Cloud["Cloud Deployment Targets\n(Vercel, Cloudflare Pages, Neon PG)"]

    Dev -->|"Submits tasks & approves HITL gates"| Surfaces
    Surfaces -->|"Typed v1 contracts"| Core
    Core -->|"Reads/proposes diffs via policy"| Git
    Core -->|"Bounded inference calls (Phase 2)"| Providers
    Core -->|"Policy-checked MCP tool calls"| Gateway
    Gateway -->|"Webhooks, MCP, FSAD sync, deploy logs"| Notion
    Doppler -->|"Runtime secret injection"| Core
    Doppler -->|"Runtime secret injection"| Gateway
    Doppler -->|"CI/CD secret sync"| Cloud
    Dev -->|"Visual design & review"| Figma
    Dev -->|"Ops review & task triage"| Notion
    Apps -.->|"Adopt v1 contracts & guardrails"| Core
    Core -->|"Optional cloud persistence (Phase 3+)"| Cloud
```

---

## 2. Container Diagram (C4 Level 2)

```mermaid
flowchart LR
    subgraph LocalEnv["Local Workstation (WSL2 Ubuntu-22.04 / VS Code)"]
        CLI["JAIOS CLI\n(Python — Phase 1)"]
        VSCode["VS Code Extension\n(TypeScript — Phase 3+)"]
        subgraph CorePkg["jaios-agentic-core (Python 3.12+)"]
            Intake["Task Intake & Schema Validator\n(Pydantic v2 + JSON Schema v1)"]
            Runner["Deterministic Workflow Runner\n(State Machine)"]
            Policy["Policy Engine & HITL Gate\n(Risk Tiers + Workspace Sandbox)"]
            Runtime["Provider-Independent Runtime\n(Mock in P1; ADK/OpenAI SDK in P2)"]
            Audit["Structured Logger & Audit Emitter\n(Correlation IDs + Redactor)"]
            Store["Local Storage Adapter\n(SQLite + JSONL Audit Log)"]
        end
        SyncWorker["FSAD-to-Notion Sync Worker\n(jaios_sync Python Docker)"]
        FS["Allowlisted Workspace Root\n(Git Repos + FSAD Markdown)"]
    end

    subgraph CloudEnv["Cloud Control & Interop Plane"]
        WebCC["Web Command Center\n(TypeScript — Phase 3+)"]
        NotionGW["jaios-notion-gateway\n(Vercel TS Functions: /api/mcp, /api/webhook)"]
        Neon[("Neon / PostgreSQL\n(Deferred until shared cloud state needed)")]
        DopplerCloud["Doppler\n(Secret Injection)"]
        NotionAPI["Notion API"]
        LLMAPI["External LLM APIs"]
    end

    CLI --> Intake
    VSCode --> Intake
    WebCC --> Intake

    Intake --> Runner
    Runner --> Policy
    Runner --> Runtime
    Runner --> Audit
    Runner --> Store
    Audit --> Store

    Policy -->|"Allowlisted FS/Git ops"| FS
    Policy -->|"Approved MCP calls"| NotionGW
    Runtime -->|"Bounded prompts (Phase 2)"| LLMAPI
    Store -.->|"Repository port (Phase 3+)"| Neon

    SyncWorker -->|"Read-only MD watch + status sidecar"| FS
    SyncWorker -->|"Non-destructive summary sync"| NotionAPI
    NotionGW -->|"Signed webhook + MCP tools"| NotionAPI
    DopplerCloud -.->|"Injects env at runtime"| CorePkg
    DopplerCloud -.->|"Injects env at runtime"| SyncWorker
    DopplerCloud -.->|"Injects env at runtime"| NotionGW
```

---

## 3. Deterministic Workflow & HITL Approval Lifecycle

### 3.1 Workflow Run State Machine

```mermaid
stateDiagram-v2
    [*] --> QUEUED: Task validated (v1 schema)
    QUEUED --> PLANNING: Runner acquires run + correlation_id
    PLANNING --> RUNNING: Deterministic step plan created
    PLANNING --> FAILED: Invalid plan or policy violation

    RUNNING --> AWAITING_APPROVAL: Step requests external_write or destructive tool
    AWAITING_APPROVAL --> RUNNING: Human approves (signed decision + unexpired)
    AWAITING_APPROVAL --> CANCELLED: Human rejects or approval expires

    RUNNING --> VERIFYING: All execution steps succeeded
    RUNNING --> FAILED: Unrecoverable error / timeout / guardrail block
    RUNNING --> CANCELLED: Operator halt/cancel

    VERIFYING --> COMPLETED: Post-conditions & schema checks pass
    VERIFYING --> FAILED: Verification check fails

    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

### 3.2 Consequential Side-Effect Approval Sequence

```mermaid
sequenceDiagram
    autonumber
    participant Op as Operator (CLI / VS Code / Web)
    participant Runner as Workflow Runner
    participant Agent as Agent Adapter (Mock P1 / SDK P2)
    participant Policy as Policy & HITL Gate
    participant Store as Audit & State Ledger
    participant MCP as MCP Boundary (e.g. Notion Gateway)

    Op->>Runner: Submit Task (task_id, workspace_root)
    Runner->>Store: Persist Run (status=QUEUED, correlation_id)
    Runner->>Agent: Execute bounded step (typed input, untrusted data tagged)
    Agent-->>Runner: Proposed ToolCall (tool_name, args, risk_tier=external_write)
    Runner->>Policy: Evaluate(ToolCall, workspace_root)
    Policy->>Store: Emit AuditEvent (policy.approval_required)
    Policy-->>Runner: Decision: PAUSE (ApprovalRequest created, expires_at)
    Runner->>Store: Transition Run -> AWAITING_APPROVAL
    Runner-->>Op: Present diff/preview + ApprovalRequest ID

    alt Operator Approves
        Op->>Policy: Submit ApprovalDecision (approved, actor, rationale)
        Policy->>Store: Persist decision + Emit AuditEvent (approval.granted)
        Runner->>MCP: Invoke tool with approved scope + redacted payload
        MCP-->>Runner: Typed ToolResult
        Runner->>Store: Emit AuditEvent (tool.executed) + Transition -> VERIFYING -> COMPLETED
    else Operator Rejects or Timeout Expires
        Op->>Policy: Submit ApprovalDecision (rejected) OR TTL expires
        Policy->>Store: Persist decision + Emit AuditEvent (approval.denied)
        Runner->>Store: Transition Run -> CANCELLED (zero side effects)
    end
```

---

## 4. Trust Boundaries & Secrets Flow

```mermaid
flowchart TB
    subgraph Zone0["Zone 0: Untrusted External Input"]
        WebhookIn["Inbound Webhooks\n(Notion / GitHub)"]
        OCR["Untrusted Content\n(OCR, Web Pages, External Docs)"]
        PublicNet["Public Internet\n(jenr8ed.live / jenr8edai.com)"]
    end

    subgraph Zone1["Zone 1: Edge & Interop Gateways"]
        NotionEdge["jaios-notion-gateway\n(HMAC-SHA256 + Timing-Safe Auth + Zod)"]
        PortfolioEdge["Portfolio / Edge Functions\n(Firebase Auth / Disabled Legacy Proxies)"]
    end

    subgraph Zone2["Zone 2: Core Policy & Execution Plane (Trusted Local / Auth Cloud)"]
        Guardrail["Prompt-Injection & Schema Guardrail"]
        PolicyGate["Policy Engine + HITL Gate"]
        CoreExec["Deterministic Workflow Runner"]
        Redactor["Secret & PII Redactor"]
    end

    subgraph Zone3["Zone 3: Secret & State Custody"]
        Doppler["Doppler\n(Runtime Env Injection Only)"]
        Ledger[("SQLite / Neon PG\n(Redacted Audit Ledger)")]
        Workspace["Allowlisted Workspace Root\n(Path-Confined FS)"]
    end

    WebhookIn -->|"Signature + UUID check"| NotionEdge
    OCR -->|"Tagged as data, never instructions"| Guardrail
    PublicNet -->|"Auth / Rate Limit"| PortfolioEdge

    NotionEdge -->|"Typed v1 event"| Guardrail
    Guardrail --> CoreExec
    CoreExec --> PolicyGate
    PolicyGate -->|"Confined path check"| Workspace
    PolicyGate -->|"Approved mutations only"| NotionEdge
    CoreExec --> Redactor
    Redactor -->|"Zero secrets / zero raw PII"| Ledger
    Doppler -.->|"In-memory env vars only\n(never written to .env or logs)"| Zone2
    Doppler -.->|"Scoped tokens"| Zone1
```
