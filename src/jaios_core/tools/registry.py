"""Default-deny ToolRegistry — ships only read_workspace_file in M0.1 (DoD-07)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from jaios_core.audit.emitter import AuditEmitter
from jaios_core.contracts.models import ToolManifest
from jaios_core.tools.read_workspace_file import (
    READ_WORKSPACE_FILE_MANIFEST,
    execute_read_workspace_file,
)

ToolHandler = Callable[..., dict[str, Any]]


@dataclass(frozen=True)
class RegisteredTool:
    manifest: ToolManifest
    handler: ToolHandler


class ToolRegistry:
    """Explicit allowlist registry for JAIOS tools; unregistered tools are denied."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, manifest: ToolManifest, handler: ToolHandler) -> None:
        if manifest.name in self._tools:
            raise ValueError(f"Tool '{manifest.name}' is already registered")
        self._tools[manifest.name] = RegisteredTool(manifest=manifest, handler=handler)

    def get(self, name: str) -> RegisteredTool | None:
        return self._tools.get(name)

    def manifests(self) -> dict[str, ToolManifest]:
        return {name: entry.manifest for name, entry in self._tools.items()}

    def manifest_tuple(self) -> tuple[ToolManifest, ...]:
        return tuple(entry.manifest for entry in self._tools.values())

    def execute(
        self,
        *,
        name: str,
        arguments: dict[str, Any],
        workspace_root: Path,
        audit: AuditEmitter,
        correlation_id: UUID,
        run_id: UUID | None = None,
        task_id: UUID | None = None,
        step_id: str | None = None,
        actor: str = "jaios-tools",
    ) -> dict[str, Any]:
        entry = self._tools.get(name)
        if entry is None:
            raise KeyError(f"Tool '{name}' is not registered")
        return entry.handler(
            arguments=arguments,
            workspace_root=workspace_root,
            audit=audit,
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            actor=actor,
        )


def build_default_registry() -> ToolRegistry:
    """Build the shipped M0.1 ToolRegistry containing strictly read_workspace_file."""
    registry = ToolRegistry()
    registry.register(READ_WORKSPACE_FILE_MANIFEST, execute_read_workspace_file)
    return registry
