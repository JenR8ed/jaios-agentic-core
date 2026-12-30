# ADR-0003: Provider-Independent Agent Runtime & Phase 2 SDK Evaluation

- **Status:** Proposed (Phase 0 Baseline — Runtime Selection Deferred to Phase 2 Bake-Off; Scoring Criteria Registered 2026-12-30)
- **Date:** 2026-12-27 (Updated 2026-12-30 with bake-off scoring rubric)
- **Deciders:** Jennifer McKinley (`@JenR8ed`)

## Context

Currently, every live repository in the JAIOS ecosystem hardcodes Google Gemini SDKs or REST URLs (`@google/genai`, `generativelanguage.googleapis.com`, including deprecated `gemini-1.5-flash` in `jenr8ed-live-ui`), while `hermes-agentic-model-picker-demo` is a non-functional Gradio UI mock with zero LLM calls. Coupling `jaios-agentic-core` directly to a single vendor SDK or model would create vendor lock-in and break reproducibility when models deprecate or rate-limit.

At the same time, choosing between modern Python agent frameworks—specifically **OpenAI Agents SDK** and **Google ADK (Agent Development Kit)**—without benchmarking them against the same concrete JAIOS workflow risks premature architectural commitment.

## Decision

1. **Stable Core Adapter Interface (Phase 1):** Define a thin, provider-independent Python `AgentRuntime` / `ModelProvider` Protocol inside `jaios_core.runtime` that accepts typed `StepContext` + `ToolManifest` schemas + timeout/retry budgets and returns typed structured outputs and proposed `ToolCall` objects.
2. **Credential-Free Phase 1 Mock:** Phase 1 implements `MockAgentRuntime` against this interface so the entire workflow engine, policy gate, HITL pause/resume, and audit pipeline are verified in CI without any external provider credentials.
3. **Structured Phase 2 Bake-Off (OpenAI Agents SDK vs. Google ADK):** In Phase 2, prototype **both** OpenAI Agents SDK and Google ADK behind the exact same `AgentRuntime` interface against the **same real JAIOS workflow use case**, evaluating on:
   - Deterministic structured output reliability (Pydantic v2 / JSON Schema adherence)
   - Tool-call interception & compatibility with JAIOS's external Policy/HITL Gate (must NOT bypass Core policy)
   - Multi-provider / fallback model support (e.g., Gemini, OpenAI, Anthropic, local Ollama)
   - Tracing, correlation ID propagation, latency, error/timeout handling, and testability
   - Operational simplicity and dependency footprint
4. **Select one primary runtime** for the initial Phase 2 release based on measured evaluation-set results, while preserving the adapter interface for secondary fallback providers and future swaps.

## Phase 2 Bake-Off Criteria & Weights (Proposed — Pre-Registered Before Evaluation)

Per Handoff v2 Decision 5 (approved 2026-12-30), criteria and weights are registered during M0.1 **before** any provider evaluation runs. No evaluation is executed and no vendor SDK code is added in M0.1. `MockAgentAdapter` is the reference implementation and conformance baseline.

### Weighted Scoring Rubric (Total = 100%)

Each candidate adapter (OpenAI Agents SDK vs. Google ADK, evaluated behind the identical `AgentRuntime` port on the same workflow and evaluation set) is scored **0–5** per criterion (`0` = fails requirements, `3` = meets baseline with workarounds, `5` = clean native fit):

| # | Criterion | Weight | What Is Measured |
|---|---|---|---|
| 1 | **Contract & structured-output fidelity** | **25%** | Pass rate against canonical `schemas/v1/` Draft 2020-12 / Pydantic v2 output schemas across normal and edge-case fixtures without manual JSON repair. |
| 2 | **Tool-call proposal quality & policy-gate compatibility** | **25%** | Ability to return `ProposedToolCall` objects cleanly to JAIOS Core so Policy, Workspace Confinement, and HITL Approval Gates remain strictly external and non-bypassable. |
| 3 | **Guardrail, redaction & tracing fit** | **15%** | Clean `correlation_id` propagation, structured `RuntimeUsage` reporting, compatibility with `untrusted_inputs` tagging, and zero leakage of raw secrets into traces/logs. |
| 4 | **Session & state isolation (zero leakage)** | **10%** | Deterministic per-run isolation with no hidden SDK global state, cross-run memory bleed, or implicit filesystem/network side effects. |
| 5 | **Error taxonomy & failure behavior** | **10%** | Predictable timeout, rate-limit, refusal, and malformed-output handling cleanly translatable into JAIOS `RuntimeErrorCode` without leaking raw vendor exceptions. |
| 6 | **Exit cost & operational simplicity** | **10%** | Adapter LOC, dependency footprint, ease of removing or swapping the SDK behind `AgentRuntime`, and multi-provider/fallback portability. |
| 7 | **Cost & latency profile** | **5%** | Measured p50/p95 latency and token/cost overhead on the shared evaluation suite (excluding model-only pricing differences where comparable models exist). |

### Hard-Fail Disqualifiers (Automatic Rejection Regardless of Score)
- Any requirement that vendor SDK types leak into `jaios_core.contracts`, `jaios_core.policy`, or `jaios_core.workflow`.
- Any tool-execution loop that cannot be intercepted before execution by JAIOS Core's Policy Engine and `action_hash` HITL Gate.
- Inability to pass the shared `AgentRuntime` conformance suite passed by `MockAgentAdapter`.

## Consequences

### Positive
- Phase 1 ships cleanly without vendor credentials or framework churn.
- Phase 2 runtime selection is evidence-driven and measurable via a shared evaluation suite (expected outputs + failure/injection cases).
- Prevents vendor SDK internals from leaking into `jaios_core.contracts` or `jaios_core.policy`.

### Trade-offs & Follow-ups
- Requires maintaining a narrow translation boundary between JAIOS `ToolManifest` schemas and each SDK's native tool declaration format.
- `hermes-agentic-model-picker-demo` remains an isolated public demo until Phase 2's provider routing config is verified.
