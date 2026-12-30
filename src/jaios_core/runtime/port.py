"""Provider-agnostic AgentRuntime port and data contracts (contract-freeze.md Section 3)."""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from jaios_core.contracts.models import RunBudgets, ToolManifest, UntrustedInput


class ProposedToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    call_id: str = Field(min_length=1, max_length=64)
    tool_name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResultEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    call_id: str = Field(min_length=1, max_length=64)
    tool_name: str = Field(min_length=1, max_length=64)
    allowed: bool
    result: dict[str, Any]


class RuntimeUsage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str = "mock"
    model: str = "deterministic-fixture"
    model_version: str = "1.0.0"
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    latency_ms: int = Field(default=0, ge=0)


class RuntimeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    correlation_id: UUID
    run_id: UUID
    step_id: str = Field(min_length=1, max_length=64)
    trusted_instructions: str = Field(min_length=1)
    untrusted_inputs: tuple[UntrustedInput, ...] = ()
    tool_manifests: tuple[ToolManifest, ...] = ()
    output_schema: dict[str, Any]
    budgets: RunBudgets = Field(default_factory=RunBudgets)
    timeout_seconds: int = Field(default=10, ge=1)
    previous_tool_results: tuple[ToolResultEnvelope, ...] = ()


class RuntimeResponse(BaseModel):
    """Strict discriminated result: structured_output XOR proposed_tool_calls."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["structured_output", "tool_proposals"]
    structured_output: dict[str, Any] | None = None
    proposed_tool_calls: tuple[ProposedToolCall, ...] = ()
    usage: RuntimeUsage = Field(default_factory=RuntimeUsage)

    @model_validator(mode="after")
    def _validate_discriminated_union(self) -> RuntimeResponse:
        if self.kind == "structured_output":
            if self.structured_output is None:
                raise ValueError("kind='structured_output' requires structured_output")
            if self.proposed_tool_calls:
                raise ValueError("kind='structured_output' must not include proposed_tool_calls")
        else:
            if self.structured_output is not None:
                raise ValueError("kind='tool_proposals' must not include structured_output")
            if not self.proposed_tool_calls:
                raise ValueError("kind='tool_proposals' requires at least one proposed_tool_call")
        return self


@runtime_checkable
class AgentRuntime(Protocol):
    """Provider-agnostic runtime adapter interface owned by JAIOS."""

    @property
    def adapter_id(self) -> str: ...

    def invoke(self, request: RuntimeRequest) -> RuntimeResponse: ...
