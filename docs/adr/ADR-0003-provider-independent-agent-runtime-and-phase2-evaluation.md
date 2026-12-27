# ADR-0003: Provider-Independent Agent Runtime & Phase 2 SDK Evaluation

- **Status:** Proposed (Phase 0 Baseline — Runtime Selection Deferred to Phase 2 Bake-Off)
- **Date:** 2026-12-27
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

## Consequences

### Positive
- Phase 1 ships cleanly without vendor credentials or framework churn.
- Phase 2 runtime selection is evidence-driven and measurable via a shared evaluation suite (expected outputs + failure/injection cases).
- Prevents vendor SDK internals from leaking into `jaios_core.contracts` or `jaios_core.policy`.

### Trade-offs & Follow-ups
- Requires maintaining a narrow translation boundary between JAIOS `ToolManifest` schemas and each SDK's native tool declaration format.
- `hermes-agentic-model-picker-demo` remains an isolated public demo until Phase 2's provider routing config is verified.
