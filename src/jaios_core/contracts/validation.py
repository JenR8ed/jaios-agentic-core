"""JSON Schema Draft 2020-12 validation and bidirectional Pydantic drift detection (DR-2)."""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID

from jsonschema import Draft202012Validator, FormatChecker

from jaios_core.contracts.models import CONTRACT_MODEL_REGISTRY, ContractModel


def default_schema_dir() -> Path:
    """Locate schemas/v1 relative to repository root."""
    candidate = Path(__file__).resolve().parents[3] / "schemas" / "v1"
    if candidate.is_dir():
        return candidate
    cwd_candidate = Path.cwd() / "schemas" / "v1"
    if cwd_candidate.is_dir():
        return cwd_candidate
    raise FileNotFoundError("Could not locate schemas/v1 directory")


def _check_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return True
    parsed = UUID(value)
    return str(parsed) == value.lower()


def _check_datetime(value: object) -> bool:
    if not isinstance(value, str):
        return True
    if "T" not in value and "t" not in value and " " not in value:
        return False
    parsed = datetime.fromisoformat(value)
    return parsed.tzinfo is not None


def build_format_checker() -> FormatChecker:
    """Create a Draft 2020-12 FormatChecker using Python 3.12 stdlib only."""
    checker = FormatChecker()
    checker.checks("uuid", ValueError)(_check_uuid)
    checker.checks("date-time", ValueError)(_check_datetime)
    return checker


@lru_cache(maxsize=32)
def load_schema(schema_name: str, schema_dir: Path | None = None) -> dict[str, Any]:
    """Load and parse a canonical v1 JSON Schema."""
    base = schema_dir or default_schema_dir()
    path = base / f"{schema_name}.schema.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Schema {path} must be a JSON object")
    Draft202012Validator.check_schema(data)
    return data


def validate_payload_against_schema(
    payload: dict[str, Any],
    schema_name: str,
    schema_dir: Path | None = None,
) -> list[str]:
    """Validate a JSON payload against schemas/v1/<schema_name>.schema.json."""
    schema = load_schema(schema_name, schema_dir=schema_dir)
    return validate_against_raw_schema(payload, schema)


def validate_against_raw_schema(payload: Any, schema: dict[str, Any]) -> list[str]:
    """Validate any payload against an inline Draft 2020-12 JSON Schema."""
    validator = Draft202012Validator(schema, format_checker=build_format_checker())
    errors: list[str] = []
    for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path)):
        path = ".".join(str(p) for p in err.absolute_path) or "<root>"
        errors.append(f"{path}: {err.message}")
    return errors


def check_schema_model_parity(
    schema_name: str,
    model_cls: type[ContractModel],
    schema_dir: Path | None = None,
) -> list[str]:
    """Compare canonical JSON Schema against a Pydantic v2 model schema bidirectionally."""
    canonical = load_schema(schema_name, schema_dir=schema_dir)
    generated = model_cls.model_json_schema(by_alias=True)
    defs = generated.get("$defs", {})
    mismatches: list[str] = []
    _compare_object_schemas(
        canonical=canonical,
        generated=generated,
        defs=defs,
        path=schema_name,
        mismatches=mismatches,
    )
    return mismatches


def check_all_contracts_parity(schema_dir: Path | None = None) -> dict[str, list[str]]:
    """Run bidirectional parity checks for all registered v1 contract models."""
    results: dict[str, list[str]] = {}
    base = schema_dir or default_schema_dir()
    schema_files = sorted(p.name.removesuffix(".schema.json") for p in base.glob("*.schema.json"))
    registered = sorted(CONTRACT_MODEL_REGISTRY.keys())
    if schema_files != registered:
        missing = sorted(set(schema_files) - set(registered))
        extra = sorted(set(registered) - set(schema_files))
        results["<registry>"] = [f"schema registry drift: missing={missing}, extra={extra}"]
    for name, model_cls in CONTRACT_MODEL_REGISTRY.items():
        issues = check_schema_model_parity(name, model_cls, schema_dir=base)
        if issues:
            results[name] = issues
    return results


def _resolve_node(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    """Unwrap Pydantic $ref and Optional anyOf wrappers to the non-null schema branch."""
    current = dict(node)
    while "$ref" in current:
        ref_name = str(current["$ref"]).rsplit("/", 1)[-1]
        target = defs.get(ref_name, {})
        merged = dict(target)
        for k, v in current.items():
            if k != "$ref":
                merged[k] = v
        current = merged

    if "anyOf" in current and isinstance(current["anyOf"], list):
        non_null = [branch for branch in current["anyOf"] if branch != {"type": "null"}]
        if len(non_null) == 1:
            resolved = _resolve_node(non_null[0], defs)
            merged = dict(resolved)
            for k, v in current.items():
                if k != "anyOf":
                    merged[k] = v
            return merged
    return current


def _compare_object_schemas(
    *,
    canonical: dict[str, Any],
    generated: dict[str, Any],
    defs: dict[str, Any],
    path: str,
    mismatches: list[str],
) -> None:
    gen = _resolve_node(generated, defs)

    if (
        canonical.get("additionalProperties") is False
        and gen.get("additionalProperties") is not False
    ):
        mismatches.append(f"{path}: generated schema does not enforce additionalProperties=false")

    can_props: dict[str, Any] = canonical.get("properties", {})
    gen_props: dict[str, Any] = gen.get("properties", {})

    if can_props:
        missing_props = sorted(set(can_props) - set(gen_props))
        extra_props = sorted(set(gen_props) - set(can_props))
        if missing_props:
            mismatches.append(f"{path}: missing properties in Pydantic model: {missing_props}")
        if extra_props:
            mismatches.append(f"{path}: extra properties in Pydantic model: {extra_props}")

        can_req = set(canonical.get("required", []))
        gen_req = set(gen.get("required", []))
        # Fields with defaults in canonical schema (or schema_version/redacted consts) may be
        # omitted from Pydantic's `required` list when a default is provided on the model.
        can_defaulted = {
            name
            for name, prop in can_props.items()
            if "default" in prop or "const" in prop
        }
        missing_req = sorted((can_req - can_defaulted) - gen_req)
        extra_req = sorted(gen_req - can_req)
        if missing_req:
            mismatches.append(f"{path}: required fields missing from Pydantic model: {missing_req}")
        if extra_req:
            mismatches.append(f"{path}: unexpected required fields in Pydantic model: {extra_req}")

        for prop_name in sorted(set(can_props) & set(gen_props)):
            _compare_property(
                canonical=can_props[prop_name],
                generated=gen_props[prop_name],
                defs=defs,
                path=f"{path}.{prop_name}",
                mismatches=mismatches,
            )


def _compare_property(
    *,
    canonical: dict[str, Any],
    generated: dict[str, Any],
    defs: dict[str, Any],
    path: str,
    mismatches: list[str],
) -> None:
    gen = _resolve_node(generated, defs)

    if "const" in canonical:
        gen_const = gen.get("const")
        if gen_const is None and gen.get("enum") == [canonical["const"]]:
            gen_const = canonical["const"]
        if gen_const != canonical["const"]:
            mismatches.append(
                f"{path}: const mismatch canonical={canonical['const']!r} vs model={gen_const!r}"
            )

    if "enum" in canonical:
        can_enum = set(canonical["enum"])
        gen_enum_raw = gen.get("enum")
        gen_enum = set(gen_enum_raw) if isinstance(gen_enum_raw, list) else set()
        if can_enum != gen_enum:
            mismatches.append(
                f"{path}: enum mismatch canonical={sorted(can_enum)} vs model={sorted(gen_enum)}"
            )

    for key in ("minLength", "maxLength", "minimum", "maximum"):
        if key in canonical and gen.get(key) != canonical[key]:
            mismatches.append(
                f"{path}: {key} mismatch canonical={canonical[key]!r} vs model={gen.get(key)!r}"
            )

    if "pattern" in canonical and gen.get("pattern") != canonical["pattern"]:
        mismatches.append(
            f"{path}: pattern mismatch canonical={canonical['pattern']!r} "
            f"vs model={gen.get('pattern')!r}"
        )

    can_type = canonical.get("type")
    is_object = can_type == "object" or (isinstance(can_type, list) and "object" in can_type)
    if is_object and "properties" in canonical:
        _compare_object_schemas(
            canonical=canonical,
            generated=gen,
            defs=defs,
            path=path,
            mismatches=mismatches,
        )

    is_array = can_type == "array" or (isinstance(can_type, list) and "array" in can_type)
    if is_array and "items" in canonical and isinstance(canonical["items"], dict):
        gen_items = gen.get("items")
        if isinstance(gen_items, dict):
            _compare_property(
                canonical=canonical["items"],
                generated=gen_items,
                defs=defs,
                path=f"{path}[]",
                mismatches=mismatches,
            )
