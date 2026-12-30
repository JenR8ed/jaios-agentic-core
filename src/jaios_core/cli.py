"""Minimal M0.1 CLI entrypoint (`jaios-core`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from jaios_core.audit.emitter import default_utc_now
from jaios_core.contracts.models import Task
from jaios_core.runtime.errors import JaiosRuntimeError, RuntimeErrorCode
from jaios_core.runtime.mock_adapter import MockAgentAdapter
from jaios_core.storage.sqlite_store import SqliteAuditStore
from jaios_core.tools.registry import build_default_registry
from jaios_core.workflow.architecture_summary import WORKFLOW_ARCHITECTURE_SUMMARY
from jaios_core.workflow.runner import WorkflowRunner


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jaios-core",
        description="JAIOS Agentic Core M0.1 deterministic local runtime CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser(
        "run",
        help="Execute a deterministic local read-only workflow in mock mode.",
    )
    run_cmd.add_argument(
        "--workflow",
        required=True,
        help=f"Registered workflow name (M0.1: '{WORKFLOW_ARCHITECTURE_SUMMARY}').",
    )
    run_cmd.add_argument(
        "--workspace",
        required=True,
        type=Path,
        help="Workspace directory to inspect (strictly confined, read-only).",
    )
    run_cmd.add_argument(
        "--mock",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Use deterministic local MockAgentAdapter (default: True; non-mock fails closed).",
    )
    run_cmd.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Override XDG local state directory for SQLite DB and audit.jsonl.",
    )
    run_cmd.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional path to write structured JSON output.",
    )

    inspect_cmd = sub.add_parser(
        "inspect",
        help="Read-only inspection of a persisted WorkflowRun in SQLite.",
    )
    inspect_cmd.add_argument("--run-id", required=True, help="UUID of the WorkflowRun.")
    inspect_cmd.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Override XDG local state directory.",
    )
    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    if not args.mock:
        _print_error(
            RuntimeErrorCode.VALIDATION_ERROR.value,
            "Only --mock mode is supported in M0.1; live provider adapters are disabled.",
        )
        return 2

    if args.workflow != WORKFLOW_ARCHITECTURE_SUMMARY:
        _print_error(
            RuntimeErrorCode.VALIDATION_ERROR.value,
            f"Unknown workflow '{args.workflow}'. Registered M0.1 workflow: "
            f"'{WORKFLOW_ARCHITECTURE_SUMMARY}'.",
        )
        return 2

    workspace: Path = args.workspace
    if not workspace.is_dir():
        _print_error(
            RuntimeErrorCode.VALIDATION_ERROR.value,
            "Workspace path must be an existing directory.",
        )
        return 2

    store = SqliteAuditStore(state_dir=args.state_dir)
    try:
        runner = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(),
            registry=build_default_registry(),
        )
        task = Task(
            task_id=uuid4(),
            correlation_id=uuid4(),
            workflow_name=args.workflow,
            title=f"Architecture summary for {workspace.resolve().name}",
            source="cli",
            requested_by="owner",
            workspace_root=str(workspace.resolve(strict=True)),
            created_at=default_utc_now(),
        )
        outcome = runner.run_task(task)
        payload: dict[str, Any] = {
            "correlation_id": str(outcome.run.correlation_id),
            "workflow_run": outcome.run.to_contract_dict(),
            "architecture_summary": outcome.structured_output,
        }
        rendered = json.dumps(payload, indent=2, ensure_ascii=False)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)

        if outcome.run.status == "COMPLETED":
            return 0
        if outcome.run.status == "CANCELLED":
            return 130
        return 1
    except JaiosRuntimeError as exc:
        _print_error(exc.code.value, exc.message)
        return 2 if exc.code == RuntimeErrorCode.VALIDATION_ERROR else 1
    finally:
        store.close()


def _cmd_inspect(args: argparse.Namespace) -> int:
    try:
        run_id = UUID(args.run_id)
    except ValueError:
        _print_error(RuntimeErrorCode.VALIDATION_ERROR.value, "Invalid --run-id UUID.")
        return 2

    try:
        store = SqliteAuditStore(state_dir=args.state_dir, read_only=True)
    except FileNotFoundError:
        _print_error("NOT_FOUND", "State database does not exist in target state directory.")
        return 1

    try:
        run = store.get_run(run_id)
        if run is None:
            _print_error("NOT_FOUND", f"WorkflowRun '{run_id}' not found.")
            return 1
        events = store.list_events(run_id=run_id)
        payload = {
            "workflow_run": run.to_contract_dict(),
            "audit_event_count": len(events),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    finally:
        store.close()


def _print_error(code: str, message: str) -> None:
    print(json.dumps({"error": {"code": code, "message": message}}), file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for `jaios-core`."""
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if args.command == "run":
        return _cmd_run(args)
    if args.command == "inspect":
        return _cmd_inspect(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
