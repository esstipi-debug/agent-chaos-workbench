"""Shared fail-closed primitives: canonical JSON, SHA-256 hashing, and anti-scoring guards."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

__all__ = [
    "FORBIDDEN_EMPLOYEE_SCORING_KEYS",
    "FORBIDDEN_PII_FIELDS",
    "assert_no_employee_scoring",
    "canonical_json_bytes",
    "compute_canonical_sha256",
    "parse_strict_decimal",
    "reject_bool_for_int",
    "reject_floats_recursive",
]

FORBIDDEN_PII_FIELDS: frozenset[str] = frozenset(
    {
        "worker_id",
        "operator_id",
        "operator_name",
        "employee_id",
        "badge",
        "operator_badge_id",
        "counter_user_badge",
        "user_name",
        "person_name",
    }
)

FORBIDDEN_EMPLOYEE_SCORING_KEYS: frozenset[str] = FORBIDDEN_PII_FIELDS | frozenset(
    {
        "employee_score",
        "user_risk_score",
        "individual_ranking",
        "staff_score",
        "user_email",
        "person_email",
    }
)


def assert_no_employee_scoring(value: Any, path: str = "$") -> None:
    """Fail closed if any individual worker PII or employee-scoring key appears recursively."""
    if isinstance(value, BaseModel):
        for field_name in type(value).model_fields:
            key_low = field_name.lower()
            if key_low in FORBIDDEN_EMPLOYEE_SCORING_KEYS:
                raise ValueError(
                    f"{path}.{field_name}: forbidden employee scoring or PII key {field_name!r}"
                )
            assert_no_employee_scoring(getattr(value, field_name), f"{path}.{field_name}")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_str = str(key)
            key_low = key_str.lower()
            if key_low in FORBIDDEN_EMPLOYEE_SCORING_KEYS:
                raise ValueError(
                    f"{path}.{key_str}: forbidden employee scoring or PII key {key_str!r}"
                )
            assert_no_employee_scoring(item, f"{path}.{key_str}")
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for idx, item in enumerate(value):
            assert_no_employee_scoring(item, f"{path}[{idx}]")


def reject_floats_recursive(value: Any, path: str = "$") -> None:
    """Fail closed if any Python float or non-finite Decimal appears inside a value tree."""
    if isinstance(value, float):
        raise ValueError(f"{path}: float value {value!r} is forbidden in deterministic contracts")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{path}: non-finite Decimal {value!r} is forbidden")
        return
    if isinstance(value, BaseModel):
        for field_name in type(value).model_fields:
            reject_floats_recursive(getattr(value, field_name), f"{path}.{field_name}")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            reject_floats_recursive(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for idx, item in enumerate(value):
            reject_floats_recursive(item, f"{path}[{idx}]")


def parse_strict_decimal(value: Any) -> Decimal:
    """Parse a finite Decimal strictly while rejecting floats, booleans, and invalid text."""
    if isinstance(value, (bool, float)):
        raise ValueError(f"float and bool values are forbidden for Decimal field: {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Decimal value must be finite, got {value!r}")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Empty string cannot be parsed as Decimal")
        try:
            parsed = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid Decimal string {value!r}") from exc
        if not parsed.is_finite():
            raise ValueError(f"Decimal value must be finite, got {value!r}")
        return parsed
    raise ValueError(f"Unsupported Decimal input type {type(value).__name__}")


def reject_bool_for_int(value: Any) -> int:
    """Reject booleans, floats, and non-integers for strict integer fields."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Strict integer field forbids {type(value).__name__}: {value!r}")
    return value


def _normalize_for_canonical_json(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _normalize_for_canonical_json(value.model_dump(mode="python"))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal value {value!r}")
        return format(value, "f")
    if isinstance(value, Mapping):
        return {
            str(k): _normalize_for_canonical_json(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_for_canonical_json(item) for item in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize value as sorted-key compact UTF-8 JSON with strict float rejection."""
    reject_floats_recursive(value, "$")
    normalized = _normalize_for_canonical_json(value)
    return json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_canonical_sha256(value: Any) -> str:
    """Return lowercase 64-hex SHA-256 digest of a float-free canonical JSON payload."""
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()
