"""Audit schema validation, correlation_id, redaction, SQLite WAL/FK, and CLI end-to-end tests.

Covers QA-M01-01 through QA-M01-05 and QA-M01-30 through QA-M01-33.
"""

from __future__ import annotations

import ast
import importlib.metadata
import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from jaios_core.audit import REDACTED, REDACTED_PII, AuditEmitter, redact_text, redact_value
from jaios_core.cli import main as cli_main
from jaios_core.contracts import ApprovalRequest, validate_payload_against_schema
from jaios_core.policy import compute_action_hash
from jaios_core.runtime import (
    AgentRuntime,
    MockAgentAdapter,
    ProposedToolCall,
    RuntimeResponse,
)
from jaios_core.storage import SqliteAuditStore, resolve_state_dir
from jaios_core.tools import build_default_registry
from jaios_core.workflow import WorkflowRunner
from tests.conftest import FakeClock

# --- QA-M01-01 & QA-M01-02: Toolchain floor, XDG state dir, --state-dir override ---


def test_qa_m01_01_python_312_and_jsonschema_420_minimum() -> None:
    assert sys.version_info >= (3, 12)
    version_str = importlib.metadata.version("jsonschema")
    parts = tuple(int(p) for p in version_str.split(".")[:2])
    assert parts >= (4, 20)


def test_qa_m01_02_xdg_state_dir_and_override_never_write_into_workspace(
    tmp_path: Path, sample_repo: Path, monkeypatch: pytest.MonkeyPatch, block_network: None
) -> None:
    _ = block_network
    xdg_home = tmp_path / "xdg_state"
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg_home))
    assert resolve_state_dir() == (xdg_home / "jaios").resolve()

    before_files = sorted(p.relative_to(sample_repo).as_posix() for p in sample_repo.rglob("*"))

    rc_xdg = cli_main(
        ["run", "--workflow", "architecture-summary", "--workspace", str(sample_repo), "--mock"]
    )
    assert rc_xdg == 0
    assert (xdg_home / "jaios" / "jaios.db").is_file()
    assert (xdg_home / "jaios" / "audit.jsonl").is_file()

    custom_state = tmp_path / "custom_state"
    rc_custom = cli_main(
        [
            "run",
            "--workflow",
            "architecture-summary",
            "--workspace",
            str(sample_repo),
            "--mock",
            "--state-dir",
            str(custom_state),
        ]
    )
    assert rc_custom == 0
    assert (custom_state / "jaios.db").is_file()
    assert (custom_state / "audit.jsonl").is_file()

    after_files = sorted(p.relative_to(sample_repo).as_posix() for p in sample_repo.rglob("*"))
    assert after_files == before_files


# --- QA-M01-03 & QA-M01-04: End-to-end mock CLI (zero creds, zero network) & fail-closed flags ---


def test_qa_m01_03_mock_cli_end_to_end_zero_creds_zero_network_deterministic(
    tmp_path: Path,
    sample_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    block_network: None,
) -> None:
    _ = block_network
    for env_key in (
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "NOTION_TOKEN",
        "JAIOS_GATEWAY_TOKEN",
    ):
        monkeypatch.delenv(env_key, raising=False)

    out1 = tmp_path / "out1.json"
    out2 = tmp_path / "out2.json"
    state_dir = tmp_path / "state"

    rc1 = cli_main(
        [
            "run",
            "--workflow",
            "architecture-summary",
            "--workspace",
            str(sample_repo),
            "--mock",
            "--state-dir",
            str(state_dir),
            "--out",
            str(out1),
        ]
    )
    rc2 = cli_main(
        [
            "run",
            "--workflow",
            "architecture-summary",
            "--workspace",
            str(sample_repo),
            "--mock",
            "--state-dir",
            str(state_dir),
            "--out",
            str(out2),
        ]
    )
    assert rc1 == 0
    assert rc2 == 0

    d1 = json.loads(out1.read_text(encoding="utf-8"))
    d2 = json.loads(out2.read_text(encoding="utf-8"))

    assert validate_payload_against_schema(d1["workflow_run"], "workflow-run") == []
    assert d1["workflow_run"]["status"] == "COMPLETED"
    assert d1["workflow_run"]["runtime_adapter"] == "mock"
    assert d1["workflow_run"]["budget_usage"]["total_tokens"] == 0
    assert d1["workflow_run"]["budget_usage"]["estimated_cost_usd"] == 0.0
    assert d1["architecture_summary"] == d2["architecture_summary"]


def test_qa_m01_04_non_mock_and_unknown_workflow_fail_closed(
    tmp_path: Path, sample_repo: Path, block_network: None
) -> None:
    _ = block_network
    rc_nomock = cli_main(
        [
            "run",
            "--workflow",
            "architecture-summary",
            "--workspace",
            str(sample_repo),
            "--no-mock",
            "--state-dir",
            str(tmp_path / "state"),
        ]
    )
    assert rc_nomock == 2

    rc_unknown = cli_main(
        [
            "run",
            "--workflow",
            "unknown-workflow",
            "--workspace",
            str(sample_repo),
            "--mock",
            "--state-dir",
            str(tmp_path / "state"),
        ]
    )
    assert rc_unknown == 2


# --- QA-M01-05: Zero provider SDK imports + AgentRuntime conformance ---


def test_qa_m01_05_zero_provider_sdk_imports_and_protocol_conformance() -> None:
    forbidden_roots = {"openai", "google", "anthropic"}
    src_root = Path(__file__).resolve().parents[1] / "src" / "jaios_core"
    for py_file in src_root.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_roots, str(py_file)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_roots, str(py_file)

    for forbidden in ("openai", "google.genai", "google.adk", "anthropic"):
        assert forbidden not in sys.modules

    adapter = MockAgentAdapter()
    assert isinstance(adapter, AgentRuntime)
    assert adapter.adapter_id == "mock"

    # Strict discriminated XOR on RuntimeResponse
    with pytest.raises(ValidationError):
        RuntimeResponse(
            kind="structured_output",
            structured_output={"a": 1},
            proposed_tool_calls=(
                ProposedToolCall(
                    call_id="1", tool_name="read_workspace_file", arguments={"path": "README.md"}
                ),
            ),
        )


# --- QA-M01-30 & QA-M01-31: Audit schema validation & correlation_id propagation ---


def test_qa_m01_30_and_31_audit_schema_jsonl_parity_and_correlation_id(
    tmp_path: Path, sample_repo: Path, fake_clock: FakeClock
) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        # Script performs 1 allowed read + 1 denied read, then returns valid structured summary.
        script = [
            RuntimeResponse(
                kind="tool_proposals",
                proposed_tool_calls=(
                    ProposedToolCall(
                        call_id="c1",
                        tool_name="read_workspace_file",
                        arguments={"path": "README.md"},
                    ),
                    ProposedToolCall(
                        call_id="c2",
                        tool_name="read_workspace_file",
                        arguments={"path": "../escape.txt"},
                    ),
                ),
            ),
            RuntimeResponse(
                kind="structured_output",
                structured_output={
                    "repository_name": "sample_repo",
                    "files_inspected": ["README.md"],
                    "top_level_directories": ["docs", "src"],
                    "key_components": ["README.md: Sample Repo"],
                    "summary": "Verified summary after allowed and denied read.",
                    "read_only_verified": True,
                },
            ),
        ]
        runner = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(script=script),
            registry=build_default_registry(),
            utc_now=fake_clock.utc_now,
            monotonic_clock=fake_clock.monotonic,
        )
        corr = uuid4()
        task_payload = {
            "schema_version": "1.0.0",
            "task_id": str(uuid4()),
            "correlation_id": str(corr),
            "workflow_name": "architecture-summary",
            "title": "Audit correlation check",
            "source": "fixture",
            "workspace_root": str(sample_repo.resolve()),
            "created_at": fake_clock.utc_now().isoformat().replace("+00:00", "Z"),
        }
        outcome = runner.run_task(task_payload)
        assert outcome.run.status == "COMPLETED"

        # Persist a linked ApprovalRequest sharing correlation_id to verify all 5 tables.
        approval = ApprovalRequest(
            approval_id=uuid4(),
            run_id=outcome.run.run_id,
            step_id=outcome.run.steps[0].step_id,
            correlation_id=corr,
            tool_name="fixture_action",
            risk_tier="local_write",
            action_summary="Correlation check fixture",
            action_hash=compute_action_hash(
                tool_name="fixture_action",
                arguments={},
                workspace_root=str(sample_repo.resolve()),
                tool_manifest_version="1.0.0",
            ),
            status="PENDING",
            requested_at=fake_clock.utc_now(),
            expires_at=fake_clock.utc_now() + timedelta(minutes=5),
        )
        store.save_approval(approval)

        # QA-M01-30: every SQLite audit row & JSONL line validates against audit-event.schema.json.
        sql_rows = store._conn.execute("SELECT payload_json, redacted FROM audit_events").fetchall()
        jsonl_lines = store.audit_jsonl_path.read_text(encoding="utf-8").splitlines()
        assert len(sql_rows) == len(jsonl_lines)
        assert len(sql_rows) >= 6

        for row, line in zip(sql_rows, jsonl_lines, strict=True):
            assert row["redacted"] == 1
            sql_obj = json.loads(row["payload_json"])
            jsonl_obj = json.loads(line)
            assert sql_obj == jsonl_obj
            assert sql_obj["redacted"] is True
            assert validate_payload_against_schema(sql_obj, "audit-event") == []
            assert UUID(sql_obj["correlation_id"]) == corr

        # QA-M01-31: exact correlation_id across all 5 SQLite tables.
        for table in (
            "tasks",
            "workflow_runs",
            "workflow_steps",
            "approval_requests",
            "audit_events",
        ):
            table_corrs = {
                row[0]
                for row in store._conn.execute(f"SELECT correlation_id FROM {table}").fetchall()
            }
            assert table_corrs == {str(corr)}, f"Mismatch in table {table}: {table_corrs}"
    finally:
        store.close()


# --- QA-M01-32: Secret & PII redaction + SQLite CHECK(redacted = 1) ---


def test_qa_m01_32_redactor_scrubs_all_classes_and_sqlite_enforces_redacted_flag(
    tmp_path: Path,
) -> None:
    # Construct synthetic secret-shaped strings programmatically so zero literals exist in Git.
    synthetic_secrets = [
        "AIza" + "0" * 20,
        "pplx-" + "1" * 20,
        "EIA-" + "2" * 20,
        "sk-" + "3" * 24,
        "ghp_" + "4" * 24,
        "gho_" + "5" * 24,
        "github_pat_" + "6" * 24,
        "ntn_" + "7" * 24,
        "secret_" + "8" * 24,
        "dp.st." + "9" * 24,
        "xoxb-" + "a" * 20,
        ".".join(["eyJ" + "a" * 12, "eyJ" + "b" * 12, "sig" + "c" * 12]),
        "superSecretUrlPass99",
        "queryKeyValue8877",
        "bearerValToken99887766",
        "dictSecretVal5544",
    ]
    k_api = "api_" + "key"
    k_pw = "pass" + "word"
    k_pk = "private_" + "key"
    k_tok = "tok" + "en"
    v_pw = "plain" + "Value123"
    v_pk = "pem" + "BodyHere"
    v_tok = "tok" + "ValHere"

    summary_input = (
        f"Bearer {synthetic_secrets[14]} "
        f"https://alice:{synthetic_secrets[12]}@example.test/api?key={synthetic_secrets[13]} "
        + " ".join(synthetic_secrets[:12])
    )
    metadata_input = {
        k_api: synthetic_secrets[15],
        k_pw: v_pw,
        "nested": {k_pk: v_pk, k_tok: v_tok},
        "total_tokens": 0,  # safe numeric counter preserved
        "notes": f"contact owner@example.test or 555-123-4567 with {synthetic_secrets[3]}",
    }

    redacted_export = redact_value(metadata_input, scrub_pii=True)
    assert redacted_export[k_api] == REDACTED
    assert redacted_export[k_pw] == REDACTED
    assert redacted_export["nested"][k_pk] == REDACTED
    assert redacted_export["nested"][k_tok] == REDACTED
    assert redacted_export["total_tokens"] == 0
    assert REDACTED_PII in redacted_export["notes"]
    assert "owner@example.test" not in redacted_export["notes"]
    assert "555-123-4567" not in redacted_export["notes"]

    cleaned_summary = redact_text(summary_input)
    for secret in synthetic_secrets[:15]:
        assert secret not in cleaned_summary

    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        emitter = AuditEmitter(store, scrub_pii=True)
        ev = emitter.emit(
            correlation_id=uuid4(),
            event_type="guardrail.flagged",
            severity="warning",
            source_component="jaios-agentic-core.test",
            actor="qa",
            summary=summary_input,
            metadata=metadata_input,
        )
        assert ev.redacted is True
        persisted_jsonl = store.audit_jsonl_path.read_text(encoding="utf-8")
        for secret in synthetic_secrets:
            assert secret not in persisted_jsonl
        assert v_pw not in persisted_jsonl
        assert v_pk not in persisted_jsonl
        assert v_tok not in persisted_jsonl
        assert "owner@example.test" not in persisted_jsonl

        # SQLite CHECK (redacted = 1) must reject direct unredacted inserts.
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute(
                """
                INSERT INTO audit_events (
                  event_id, correlation_id, schema_version, event_type,
                  severity, source_component, actor, redacted, timestamp, payload_json
                ) VALUES (
                  ?, ?, '1.0.0', 'guardrail.flagged', 'warning',
                  'test', 'qa', 0, '2026-12-30T00:00:00Z', '{}'
                )
                """,
                (str(uuid4()), str(uuid4())),
            )
    finally:
        store.close()


# --- QA-M01-33: SQLite WAL, FK enforcement, busy_timeout, read-only inspect ---


def test_qa_m01_33_sqlite_pragmas_fk_and_readonly_inspect(
    tmp_path: Path, sample_repo: Path, capsys: pytest.CaptureFixture[str], block_network: None
) -> None:
    _ = block_network
    state_dir = tmp_path / "state"
    out_file = tmp_path / "run.json"
    rc = cli_main(
        [
            "run",
            "--workflow",
            "architecture-summary",
            "--workspace",
            str(sample_repo),
            "--mock",
            "--state-dir",
            str(state_dir),
            "--out",
            str(out_file),
        ]
    )
    assert rc == 0
    _ = capsys.readouterr()

    run_id = json.loads(out_file.read_text(encoding="utf-8"))["workflow_run"]["run_id"]
    store = SqliteAuditStore(state_dir=state_dir)
    try:
        jm = store._conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk = store._conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        bt = store._conn.execute("PRAGMA busy_timeout;").fetchone()[0]
        assert str(jm).lower() == "wal"
        assert int(fk) == 1
        assert int(bt) >= 5000

        # Orphan workflow_run insert must fail FK constraint.
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute(
                """
                INSERT INTO workflow_runs (
                  run_id, task_id, correlation_id, schema_version, workflow_name,
                  status, runtime_adapter, current_step_index, payload_json,
                  created_at, updated_at
                ) VALUES (?, ?, ?, '1.0.0', 'architecture-summary', 'QUEUED', 'mock', 0, '{}',
                          '2026-12-30T00:00:00Z', '2026-12-30T00:00:00Z')
                """,
                (str(uuid4()), str(uuid4()), str(uuid4())),
            )
    finally:
        store.close()

    # Inspect must be strictly read-only (zero writes to SQLite or audit.jsonl).
    audit_before = (state_dir / "audit.jsonl").read_bytes()
    rc_inspect = cli_main(["inspect", "--run-id", run_id, "--state-dir", str(state_dir)])
    assert rc_inspect == 0
    captured = json.loads(capsys.readouterr().out)
    assert captured["workflow_run"]["run_id"] == run_id
    assert captured["audit_event_count"] >= 6
    assert (state_dir / "audit.jsonl").read_bytes() == audit_before

    ro_store = SqliteAuditStore(state_dir=state_dir, read_only=True)
    try:
        with pytest.raises(PermissionError):
            ro_store.update_approval_status(uuid4(), "REVOKED")
    finally:
        ro_store.close()
