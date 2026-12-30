"""M0.1 vertical-slice workflow: read-only architecture-summary."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any

from jaios_core.contracts.models import StepExecution, UntrustedInput
from jaios_core.policy.confinement import is_denylisted_relative_path

WORKFLOW_ARCHITECTURE_SUMMARY = "architecture-summary"

ARCHITECTURE_SUMMARY_OUTPUT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "repository_name",
        "files_inspected",
        "top_level_directories",
        "key_components",
        "summary",
        "read_only_verified",
    ],
    "properties": {
        "repository_name": {"type": "string", "minLength": 1, "maxLength": 128},
        "files_inspected": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 256},
        },
        "top_level_directories": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 128},
        },
        "key_components": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 256},
        },
        "summary": {"type": "string", "minLength": 1, "maxLength": 2000},
        "read_only_verified": {"const": True},
    },
}

_SKIP_TOP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        "node_modules",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)


def build_architecture_summary_steps() -> list[StepExecution]:
    """Deterministic 3-step plan for the M0.1 vertical slice."""
    return [
        StepExecution(
            step_id="discover-workspace",
            name="Discover workspace layout (read-only)",
            kind="deterministic",
            status="PENDING",
        ),
        StepExecution(
            step_id="inspect-and-summarize",
            name="Inspect key workspace files and synthesize architecture summary",
            kind="agent_call",
            status="PENDING",
        ),
        StepExecution(
            step_id="verify-summary",
            name="Verify structured output schema and read-only guarantees",
            kind="verification",
            status="PENDING",
        ),
    ]


def collect_workspace_inventory(workspace_root: Path) -> UntrustedInput:
    """Collect read-only candidate filenames and top-level dirs inside workspace_root."""
    root = workspace_root.resolve(strict=True)
    top_dirs: list[str] = []
    candidate_files: list[str] = []

    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink():
            continue
        if entry.is_dir():
            if entry.name in _SKIP_TOP_DIRS:
                continue
            top_dirs.append(entry.name)
            if entry.name == "docs":
                for sub in ("README.md", "m01/contract-freeze.md"):
                    sub_path = entry / sub
                    if sub_path.is_file() and not sub_path.is_symlink():
                        rel = PurePosixPath("docs", sub)
                        denied, _ = is_denylisted_relative_path(rel)
                        if not denied:
                            candidate_files.append(rel.as_posix())
        elif entry.is_file():
            rel = PurePosixPath(entry.name)
            denied, _ = is_denylisted_relative_path(rel)
            if not denied:
                candidate_files.append(rel.as_posix())

    inventory = {
        "repository_name": root.name,
        "top_level_directories": top_dirs,
        "candidate_files": candidate_files,
    }
    return UntrustedInput(
        label="workspace_inventory",
        origin="repo_file",
        content=json.dumps(inventory, sort_keys=True, separators=(",", ":")),
    )
