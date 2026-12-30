"""Deterministic, zero-network MockAgentAdapter reference implementation."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from jaios_core.runtime.errors import JaiosRuntimeError, RuntimeErrorCode
from jaios_core.runtime.port import (
    ProposedToolCall,
    RuntimeRequest,
    RuntimeResponse,
    RuntimeUsage,
)

_PRIORITY_FILES: tuple[str, ...] = (
    "README.md",
    "pyproject.toml",
    "docs/README.md",
    "docs/m01/contract-freeze.md",
)


class MockAgentAdapter:
    """Reference AgentRuntime adapter requiring zero credentials and zero network calls."""

    def __init__(
        self,
        *,
        script: Sequence[RuntimeResponse | Exception] | None = None,
    ) -> None:
        self._script = list(script) if script is not None else None
        self._cursor = 0

    @property
    def adapter_id(self) -> str:
        return "mock"

    def invoke(self, request: RuntimeRequest) -> RuntimeResponse:
        if self._script is not None:
            if self._cursor >= len(self._script):
                raise JaiosRuntimeError(
                    RuntimeErrorCode.PROVIDER_ERROR,
                    "MockAgentAdapter script exhausted before completion.",
                    retryable=False,
                )
            item = self._script[self._cursor]
            self._cursor += 1
            if isinstance(item, Exception):
                if isinstance(item, JaiosRuntimeError):
                    raise item
                raise JaiosRuntimeError(
                    RuntimeErrorCode.PROVIDER_ERROR,
                    "Mock adapter raised an error.",
                ) from item
            return item

        return self._default_architecture_summary(request)

    def _default_architecture_summary(self, request: RuntimeRequest) -> RuntimeResponse:
        inventory = _extract_inventory(request)
        candidate_files: list[str] = inventory.get("candidate_files", [])
        top_dirs: list[str] = inventory.get("top_level_directories", [])
        repo_name: str = inventory.get("repository_name", "workspace")

        if not request.previous_tool_results:
            allowed_tools = {m.name for m in request.tool_manifests}
            chosen = [f for f in _PRIORITY_FILES if f in candidate_files]
            if not chosen:
                chosen = candidate_files[:3]
            if "read_workspace_file" in allowed_tools and chosen:
                proposals = tuple(
                    ProposedToolCall(
                        call_id=f"mock-read-{idx + 1}",
                        tool_name="read_workspace_file",
                        arguments={"path": path, "max_chars": 4096},
                    )
                    for idx, path in enumerate(chosen)
                )
                return RuntimeResponse(
                    kind="tool_proposals",
                    proposed_tool_calls=proposals,
                    usage=RuntimeUsage(),
                )

        files_inspected: list[str] = []
        key_components: list[str] = []
        for env in request.previous_tool_results:
            if env.allowed:
                rel_path = str(env.result.get("path", ""))
                if rel_path:
                    files_inspected.append(rel_path)
                    first_heading = _extract_first_heading(str(env.result.get("content", "")))
                    if first_heading:
                        key_components.append(f"{rel_path}: {first_heading}")
                    else:
                        key_components.append(rel_path)

        for d in top_dirs:
            label = f"directory:{d}"
            if label not in key_components:
                key_components.append(label)

        summary_text = (
            f"Read-only deterministic architecture summary for '{repo_name}': "
            f"inspected {len(files_inspected)} file(s) across "
            f"{len(top_dirs)} top-level director(y/ies) with zero modifications."
        )
        return RuntimeResponse(
            kind="structured_output",
            structured_output={
                "repository_name": repo_name,
                "files_inspected": sorted(files_inspected),
                "top_level_directories": sorted(top_dirs),
                "key_components": sorted(key_components),
                "summary": summary_text,
                "read_only_verified": True,
            },
            usage=RuntimeUsage(),
        )


def _extract_inventory(request: RuntimeRequest) -> dict[str, Any]:
    for item in request.untrusted_inputs:
        if item.label == "workspace_inventory":
            try:
                parsed = json.loads(item.content)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                return {}
    return {}


def _extract_first_heading(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()[:120]
    return ""
