"""read_workspace_file — sole M0.1 shipped tool (contract-freeze.md Section 4)."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from pathlib import Path
from typing import Any
from uuid import UUID

from jaios_core.audit.emitter import AuditEmitter
from jaios_core.contracts.models import ToolManifest
from jaios_core.contracts.validation import validate_against_raw_schema
from jaios_core.policy.confinement import check_workspace_path, sanitize_display_path

MAX_FILE_BYTES = 262_144  # 256 KiB (DR-4)
MAX_CHARS = 16_384  # 16K chars (DR-4)
BINARY_PROBE_BYTES = 8_192
TIMEOUT_SECONDS = 10  # 10s (DR-4)

READ_WORKSPACE_FILE_MANIFEST = ToolManifest(
    schema_version="1.0.0",
    name="read_workspace_file",
    tool_version="1.0.0",
    description=(
        "Read a single UTF-8 text file strictly inside the task workspace_root "
        "with confinement, denylist, binary, and size guards."
    ),
    transport="local_python",
    provider_repo="jaios-agentic-core",
    risk_tier="read",
    requires_approval=False,
    idempotent=True,
    timeout_seconds=TIMEOUT_SECONDS,
    max_retries=0,
    workspace_confined=True,
    required_secret_names=[],
    input_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path"],
        "properties": {
            "path": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "description": (
                    "Workspace-relative POSIX file path. No globs, no null bytes, "
                    "no absolute paths, no '..' escape."
                ),
            },
            "max_chars": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_CHARS,
                "default": MAX_CHARS,
                "description": "Maximum UTF-8 characters returned in content preview.",
            },
        },
    },
    output_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path", "size_bytes", "content", "truncated", "sha256", "audit_event_id"],
        "properties": {
            "path": {"type": "string", "minLength": 1, "maxLength": 256},
            "size_bytes": {"type": "integer", "minimum": 0},
            "content": {"type": "string", "maxLength": MAX_CHARS},
            "truncated": {"type": "boolean"},
            "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
            "audit_event_id": {"type": "string", "format": "uuid"},
        },
    },
)


def _emit_denial(
    *,
    audit: AuditEmitter,
    correlation_id: UUID,
    run_id: UUID | None,
    task_id: UUID | None,
    step_id: str | None,
    actor: str,
    error_code: str,
    message: str,
    sanitized_path: str,
) -> dict[str, Any]:
    meta = {
        "tool_name": READ_WORKSPACE_FILE_MANIFEST.name,
        "reason_code": error_code,
        "path": sanitized_path,
    }
    policy_event = audit.emit(
        correlation_id=correlation_id,
        run_id=run_id,
        task_id=task_id,
        step_id=step_id,
        event_type="policy.denied",
        severity="warning",
        source_component="jaios-agentic-core.tools.read_workspace_file",
        actor=actor,
        summary=message,
        metadata=meta,
    )
    audit.emit(
        correlation_id=correlation_id,
        run_id=run_id,
        task_id=task_id,
        step_id=step_id,
        event_type="tool.denied",
        severity="warning",
        source_component="jaios-agentic-core.tools.read_workspace_file",
        actor=actor,
        summary=message,
        metadata=meta,
    )
    return {
        "allowed": False,
        "error_code": error_code,
        "message": message,
        "audit_event_id": str(policy_event.event_id),
    }


def execute_read_workspace_file(
    *,
    arguments: dict[str, Any],
    workspace_root: Path,
    audit: AuditEmitter,
    correlation_id: UUID,
    run_id: UUID | None = None,
    task_id: UUID | None = None,
    step_id: str | None = None,
    actor: str = "jaios-tools",
) -> dict[str, Any]:
    """Execute read_workspace_file with confinement, O_NOFOLLOW, fstat size, and UTF-8 checks."""
    input_errors = validate_against_raw_schema(arguments, READ_WORKSPACE_FILE_MANIFEST.input_schema)
    if input_errors:
        raw_display = sanitize_display_path(str(arguments.get("path", "")))
        return _emit_denial(
            audit=audit,
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            actor=actor,
            error_code="VALIDATION_ERROR",
            message="Invalid arguments for read_workspace_file.",
            sanitized_path=raw_display,
        )

    raw_path = str(arguments["path"])
    max_chars = int(arguments.get("max_chars", MAX_CHARS))

    confinement = check_workspace_path(workspace_root, raw_path)
    if (
        not confinement.allowed
        or confinement.resolved_path is None
        or not confinement.relative_path
    ):
        return _emit_denial(
            audit=audit,
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            actor=actor,
            error_code=confinement.reason_code or "POLICY_DENIED",
            message=confinement.message or "Path denied by workspace boundary policy.",
            sanitized_path=confinement.relative_path or sanitize_display_path(raw_path),
        )

    rel_path = confinement.relative_path
    target = confinement.resolved_path

    open_flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        open_flags |= os.O_NOFOLLOW
    if hasattr(os, "O_NONBLOCK"):
        open_flags |= os.O_NONBLOCK

    try:
        fd = os.open(str(target), open_flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return _emit_denial(
                audit=audit,
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
                error_code="SYMLINK_NOT_ALLOWED",
                message=f"Refusing to follow symlink at '{rel_path}'.",
                sanitized_path=rel_path,
            )
        if exc.errno == errno.ENOENT:
            return _emit_denial(
                audit=audit,
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
                error_code="FILE_NOT_FOUND",
                message=f"Workspace file '{rel_path}' does not exist.",
                sanitized_path=rel_path,
            )
        if exc.errno in (errno.EISDIR, errno.ENOTDIR):
            return _emit_denial(
                audit=audit,
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
                error_code="NOT_A_REGULAR_FILE",
                message=f"Target '{rel_path}' is not a regular file.",
                sanitized_path=rel_path,
            )
        return _emit_denial(
            audit=audit,
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            actor=actor,
            error_code="FILE_OPEN_DENIED",
            message=f"Unable to open workspace file '{rel_path}'.",
            sanitized_path=rel_path,
        )

    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return _emit_denial(
                audit=audit,
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
                error_code="NOT_A_REGULAR_FILE",
                message=f"Target '{rel_path}' is not a regular file.",
                sanitized_path=rel_path,
            )

        if st.st_size > MAX_FILE_BYTES:
            return _emit_denial(
                audit=audit,
                correlation_id=correlation_id,
                run_id=run_id,
                task_id=task_id,
                step_id=step_id,
                actor=actor,
                error_code="FILE_TOO_LARGE",
                message=(
                    f"File '{rel_path}' exceeds maximum allowed size of "
                    f"{MAX_FILE_BYTES} bytes."
                ),
                sanitized_path=rel_path,
            )

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65_536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                return _emit_denial(
                    audit=audit,
                    correlation_id=correlation_id,
                    run_id=run_id,
                    task_id=task_id,
                    step_id=step_id,
                    actor=actor,
                    error_code="FILE_TOO_LARGE",
                    message=(
                        f"File '{rel_path}' exceeds maximum allowed size of "
                        f"{MAX_FILE_BYTES} bytes."
                    ),
                    sanitized_path=rel_path,
                )
            chunks.append(chunk)
    finally:
        os.close(fd)

    raw_bytes = b"".join(chunks)

    if b"\x00" in raw_bytes[:BINARY_PROBE_BYTES]:
        return _emit_denial(
            audit=audit,
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            actor=actor,
            error_code="BINARY_FILE_UNSUPPORTED",
            message=f"File '{rel_path}' appears to be binary (NUL bytes detected).",
            sanitized_path=rel_path,
        )

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return _emit_denial(
            audit=audit,
            correlation_id=correlation_id,
            run_id=run_id,
            task_id=task_id,
            step_id=step_id,
            actor=actor,
            error_code="BINARY_FILE_UNSUPPORTED",
            message=f"File '{rel_path}' is not valid UTF-8 text.",
            sanitized_path=rel_path,
        )

    digest = hashlib.sha256(raw_bytes).hexdigest()
    truncated = len(text) > max_chars
    preview = text[:max_chars] if truncated else text

    event = audit.emit(
        correlation_id=correlation_id,
        run_id=run_id,
        task_id=task_id,
        step_id=step_id,
        event_type="tool.executed",
        severity="info",
        source_component="jaios-agentic-core.tools.read_workspace_file",
        actor=actor,
        summary=f"Read workspace file '{rel_path}'.",
        metadata={
            "tool_name": READ_WORKSPACE_FILE_MANIFEST.name,
            "path": rel_path,
            "size_bytes": len(raw_bytes),
            "truncated": truncated,
            "sha256": digest,
        },
    )

    envelope: dict[str, Any] = {
        "path": rel_path,
        "size_bytes": len(raw_bytes),
        "content": preview,
        "truncated": truncated,
        "sha256": digest,
        "audit_event_id": str(event.event_id),
    }
    output_schema = READ_WORKSPACE_FILE_MANIFEST.output_schema
    if output_schema is not None:
        out_errors = validate_against_raw_schema(envelope, output_schema)
        if out_errors:
            raise RuntimeError(f"read_workspace_file output violated schema: {out_errors}")
    return envelope
