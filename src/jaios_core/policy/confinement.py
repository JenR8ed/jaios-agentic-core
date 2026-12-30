"""Workspace path confinement and credential denylist enforcement."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MAX_PATH_LENGTH = 256
_GLOB_CHARS = frozenset({"*", "?", "[", "]"})
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")

_ALLOWED_ENV_TEMPLATES: frozenset[str] = frozenset(
    {".env.example", ".env.sample", ".env.template"}
)
_DENIED_BASENAMES: frozenset[str] = frozenset(
    {
        "credentials.json",
        "token.json",
        ".git-credentials",
        "id_rsa",
        "id_ed25519",
    }
)
_DENIED_SUFFIXES: frozenset[str] = frozenset({".pem", ".key", ".p12", ".pfx", ".crd"})


@dataclass(frozen=True)
class ConfinementResult:
    allowed: bool
    reason_code: str | None = None
    message: str | None = None
    relative_path: str | None = None
    resolved_path: Path | None = None


def sanitize_display_path(raw_path: str) -> str:
    """Return a safe, bounded representation of a candidate path without host disclosure."""
    cleaned = raw_path.replace("\x00", "<NUL>").strip()
    if not cleaned:
        return "<empty>"
    if cleaned.startswith("/") or _WINDOWS_DRIVE_RE.match(cleaned):
        return "<absolute-path-redacted>"
    return cleaned[:MAX_PATH_LENGTH]


def is_denylisted_relative_path(posix_rel: PurePosixPath) -> tuple[bool, str | None]:
    """Check case-insensitive credential and git-internal denylist rules."""
    parts_lower = [part.lower() for part in posix_rel.parts]
    if not parts_lower:
        return True, "INVALID_PATH"

    if len(parts_lower) >= 2 and parts_lower[0] == ".git" and parts_lower[1] in {"config", "hooks"}:
        return True, "CREDENTIAL_DENYLIST"

    name_lower = parts_lower[-1]
    if name_lower == ".env":
        return True, "CREDENTIAL_DENYLIST"
    if name_lower.startswith(".env.") and name_lower not in _ALLOWED_ENV_TEMPLATES:
        return True, "CREDENTIAL_DENYLIST"
    if name_lower in _DENIED_BASENAMES:
        return True, "CREDENTIAL_DENYLIST"
    for suffix in _DENIED_SUFFIXES:
        if name_lower.endswith(suffix):
            return True, "CREDENTIAL_DENYLIST"

    return False, None


def check_workspace_path(workspace_root: Path, raw_path: str) -> ConfinementResult:
    """Validate and confine a workspace-relative POSIX path strictly inside workspace_root."""
    if not isinstance(raw_path, str) or not raw_path:
        return ConfinementResult(
            allowed=False,
            reason_code="INVALID_PATH",
            message="Path must be a non-empty workspace-relative string.",
            relative_path="<empty>",
        )

    if len(raw_path) > MAX_PATH_LENGTH:
        return ConfinementResult(
            allowed=False,
            reason_code="INVALID_PATH",
            message=f"Path exceeds maximum length of {MAX_PATH_LENGTH} characters.",
            relative_path=sanitize_display_path(raw_path),
        )

    if "\x00" in raw_path:
        return ConfinementResult(
            allowed=False,
            reason_code="INVALID_PATH",
            message="Path must not contain NUL bytes.",
            relative_path=sanitize_display_path(raw_path),
        )

    if any(ch in _GLOB_CHARS for ch in raw_path):
        return ConfinementResult(
            allowed=False,
            reason_code="INVALID_PATH",
            message="Glob characters are not permitted in workspace paths.",
            relative_path=sanitize_display_path(raw_path),
        )

    if "\\" in raw_path:
        return ConfinementResult(
            allowed=False,
            reason_code="PATH_TRAVERSAL",
            message="Backslashes are not permitted; use workspace-relative POSIX paths.",
            relative_path=sanitize_display_path(raw_path),
        )

    if raw_path.startswith("/") or _WINDOWS_DRIVE_RE.match(raw_path):
        return ConfinementResult(
            allowed=False,
            reason_code="ABSOLUTE_PATH_DENIED",
            message="Absolute paths are not permitted; provide a workspace-relative path.",
            relative_path=sanitize_display_path(raw_path),
        )

    posix_rel = PurePosixPath(raw_path)
    parts = posix_rel.parts
    if not parts or any(part == ".." for part in parts):
        return ConfinementResult(
            allowed=False,
            reason_code="PATH_TRAVERSAL",
            message="Parent directory traversal ('..') is not permitted.",
            relative_path=sanitize_display_path(raw_path),
        )

    normalized_parts = [p for p in parts if p != "."]
    if not normalized_parts:
        return ConfinementResult(
            allowed=False,
            reason_code="INVALID_PATH",
            message="Path must identify a file inside the workspace.",
            relative_path=".",
        )

    clean_rel = PurePosixPath(*normalized_parts)
    clean_rel_str = clean_rel.as_posix()

    denied, deny_code = is_denylisted_relative_path(clean_rel)
    if denied:
        return ConfinementResult(
            allowed=False,
            reason_code=deny_code or "CREDENTIAL_DENYLIST",
            message=f"Access to '{clean_rel_str}' is denied by credential policy.",
            relative_path=clean_rel_str,
        )

    root_resolved = workspace_root.resolve(strict=True)

    # Walk each path component to catch symlink escapes before touching the leaf file.
    current = root_resolved
    for part in normalized_parts:
        current = current / part
        if current.is_symlink():
            target_resolved = current.resolve(strict=False)
            if not target_resolved.is_relative_to(root_resolved):
                return ConfinementResult(
                    allowed=False,
                    reason_code="SYMLINK_ESCAPE",
                    message=f"Symlink escape outside workspace denied for '{clean_rel_str}'.",
                    relative_path=clean_rel_str,
                )

    candidate = root_resolved.joinpath(*normalized_parts)
    resolved_target = candidate.resolve(strict=False)
    if not resolved_target.is_relative_to(root_resolved):
        return ConfinementResult(
            allowed=False,
            reason_code="PATH_OUTSIDE_WORKSPACE",
            message=f"Resolved target for '{clean_rel_str}' escapes workspace root.",
            relative_path=clean_rel_str,
        )

    # Also check denylist against the resolved relative path (e.g., symlink pointing at .env).
    resolved_rel = PurePosixPath(resolved_target.relative_to(root_resolved).as_posix())
    denied_resolved, deny_code_resolved = is_denylisted_relative_path(resolved_rel)
    if denied_resolved:
        return ConfinementResult(
            allowed=False,
            reason_code=deny_code_resolved or "CREDENTIAL_DENYLIST",
            message=f"Access to '{clean_rel_str}' is denied by credential policy.",
            relative_path=clean_rel_str,
        )

    return ConfinementResult(
        allowed=True,
        relative_path=clean_rel_str,
        resolved_path=candidate,
    )
