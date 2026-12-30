"""Contract conformance, bidirectional drift detection, capability & intake tests.

Covers QA-M01-18, QA-M01-34, QA-M01-35, QA-M01-37.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pytest
from pydantic import ConfigDict, Field, ValidationError

from jaios_core.contracts import (
    CONTRACT_MODEL_REGISTRY,
    ExecutionReport,
    Task,
    VerificationResult,
    check_all_contracts_parity,
    check_schema_model_parity,
    default_schema_dir,
    validate_payload_against_schema,
)
from jaios_core.runtime import JaiosRuntimeError, MockAgentAdapter, RuntimeErrorCode
from jaios_core.storage import SqliteAuditStore
from jaios_core.tools import build_default_registry
from jaios_core.workflow import WorkflowRunner

# --- QA-M01-35: Bidirectional JSON Schema <-> Pydantic v2 parity & negative drift ---


def test_qa_m01_35_all_eight_v1_contracts_zero_drift() -> None:
    issues = check_all_contracts_parity()
    assert issues == {}, f"Unexpected schema/Pydantic drift: {issues}"
    assert len(CONTRACT_MODEL_REGISTRY) == 8


@pytest.mark.parametrize(
    "schema_name",
    ["agent-assignment", "execution-report", "verification-result"],
)
def test_qa_m01_35_example_fixtures_validate_bidirectionally(schema_name: str) -> None:
    fixture_path = default_schema_dir() / "examples" / f"{schema_name}.example.json"
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))

    schema_errors = validate_payload_against_schema(raw, schema_name)
    assert schema_errors == []

    model_cls = CONTRACT_MODEL_REGISTRY[schema_name]
    parsed = model_cls.model_validate(raw)
    roundtrip_errors = validate_payload_against_schema(parsed.to_contract_dict(), schema_name)
    assert roundtrip_errors == []


def test_qa_m01_35_negative_drift_extra_property_fails_loudly() -> None:
    class DriftedTaskExtraField(Task):
        unexpected_field: str = "drift"

    issues = check_schema_model_parity("task", DriftedTaskExtraField)
    assert any("extra properties" in msg for msg in issues)


def test_qa_m01_35_negative_drift_altered_enum_fails_loudly() -> None:
    class DriftedTaskEnum(Task):
        priority: Literal["low", "normal", "high"] = "normal"  # type: ignore[assignment]

    issues = check_schema_model_parity("task", DriftedTaskEnum)
    assert any("enum mismatch" in msg for msg in issues)


def test_qa_m01_35_negative_drift_weakened_extra_forbid_fails_loudly() -> None:
    class DriftedTaskAllowExtra(Task):
        model_config = ConfigDict(extra="allow")

    issues = check_schema_model_parity("task", DriftedTaskAllowExtra)
    assert any("additionalProperties=false" in msg for msg in issues)


def test_qa_m01_35_negative_drift_altered_const_fails_loudly() -> None:
    class DriftedTaskVersion(Task):
        schema_version: Literal["2.0.0"] = "2.0.0"  # type: ignore[assignment]

    issues = check_schema_model_parity("task", DriftedTaskVersion)
    assert any("const mismatch" in msg for msg in issues)


def test_qa_m01_35_negative_drift_dropped_length_constraint_fails_loudly() -> None:
    class DriftedTaskTitle(Task):
        title: str = Field(min_length=1, max_length=999)

    issues = check_schema_model_parity("task", DriftedTaskTitle)
    assert any("maxLength mismatch" in msg for msg in issues)


# --- QA-M01-34: Capability boundary verified strictly via ToolManifest ---


def test_qa_m01_34_shipped_registry_exposes_only_read_workspace_file() -> None:
    registry = build_default_registry()
    manifests = registry.manifests()

    assert set(manifests.keys()) == {"read_workspace_file"}
    manifest = manifests["read_workspace_file"]

    schema_errors = validate_payload_against_schema(manifest.to_contract_dict(), "tool-manifest")
    assert schema_errors == []

    assert manifest.risk_tier == "read"
    assert manifest.requires_approval is False
    assert manifest.workspace_confined is True
    assert manifest.transport == "local_python"
    assert manifest.required_secret_names == []

    forbidden_tiers = {"local_write", "external_write", "destructive"}
    forbidden_transports = {"cli_allowlisted", "mcp_http", "mcp_stdio"}
    for m in manifests.values():
        assert m.risk_tier not in forbidden_tiers
        assert m.transport not in forbidden_transports


# --- QA-M01-18: Malformed Task intake rejected + task.rejected audited ---


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_correlation_id",
        "invalid_uuid",
        "extra_property",
        "wrong_schema_version",
        "invalid_source",
        "empty_title",
    ],
)
def test_qa_m01_18_malformed_task_rejected_and_audited(tmp_path: Path, mutation: str) -> None:
    store = SqliteAuditStore(state_dir=tmp_path / "state")
    try:
        runner = WorkflowRunner(
            store=store,
            runtime=MockAgentAdapter(),
            registry=build_default_registry(),
        )
        base_payload: dict[str, object] = {
            "schema_version": "1.0.0",
            "task_id": str(uuid4()),
            "correlation_id": str(uuid4()),
            "workflow_name": "architecture-summary",
            "title": "Valid task title",
            "source": "cli",
            "workspace_root": str(tmp_path),
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }

        if mutation == "missing_correlation_id":
            base_payload.pop("correlation_id")
        elif mutation == "invalid_uuid":
            base_payload["correlation_id"] = "not-a-uuid"
        elif mutation == "extra_property":
            base_payload["undeclared_extra"] = "blocked"
        elif mutation == "wrong_schema_version":
            base_payload["schema_version"] = "2.0.0"
        elif mutation == "invalid_source":
            base_payload["source"] = "untrusted_magic"
        elif mutation == "empty_title":
            base_payload["title"] = ""

        with pytest.raises(JaiosRuntimeError) as exc_info:
            runner.run_task(base_payload)

        assert exc_info.value.code == RuntimeErrorCode.VALIDATION_ERROR

        # Zero WorkflowRun persisted; task.rejected emitted and schema-valid.
        events = store.list_events()
        assert len(events) == 1
        assert events[0].event_type == "task.rejected"
        assert events[0].severity in ("warning", "error")
        assert validate_payload_against_schema(events[0].to_contract_dict(), "audit-event") == []
    finally:
        store.close()


# --- QA-M01-37: Milestone ExecutionReport & VerificationResult contracts ---


def test_qa_m01_37_completed_execution_report_requires_evidence_refs() -> None:
    fixture = default_schema_dir() / "examples" / "execution-report.example.json"
    valid = json.loads(fixture.read_text(encoding="utf-8"))
    assert validate_payload_against_schema(valid, "execution-report") == []
    assert ExecutionReport.model_validate(valid).execution_status == "completed"

    invalid = json.loads(fixture.read_text(encoding="utf-8"))
    invalid["verification"]["evidence_refs"] = []

    assert len(validate_payload_against_schema(invalid, "execution-report")) >= 1
    with pytest.raises(ValidationError):
        ExecutionReport.model_validate(invalid)


def test_qa_m01_37_verification_result_contract_validation() -> None:
    fixture = default_schema_dir() / "examples" / "verification-result.example.json"
    raw = json.loads(fixture.read_text(encoding="utf-8"))
    assert validate_payload_against_schema(raw, "verification-result") == []
    parsed = VerificationResult.model_validate(raw)
    assert parsed.redacted is True
    assert parsed.overall_status == "pass"
