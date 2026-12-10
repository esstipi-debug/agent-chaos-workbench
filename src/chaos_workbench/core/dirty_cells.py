"""Deterministic parametric dirty-cell injector (F7) with clean vs. dirty toggle."""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from chaos_workbench.core.contracts import (
    assert_no_employee_scoring,
    compute_canonical_sha256,
    reject_bool_for_int,
    reject_floats_recursive,
)
from chaos_workbench.core.mold_contracts import (
    MAX_MOLD_TABLES,
    CellNoiseInjectionRecord,
    CellNoiseInjectionResult,
    CellNoiseRuleSpec,
    NoiseProfile,
)

__all__ = ["apply_deterministic_cell_noise"]

_ID_CANDIDATE_KEYS: tuple[str, ...] = ("id", "row_id", "record_id")


def _extract_row_id(row: Mapping[str, Any], selector_key: str, row_index: int) -> str:
    for key in (*_ID_CANDIDATE_KEYS, selector_key):
        val = row.get(key)
        if val is not None and not isinstance(val, bool):
            text = str(val).strip()
            if text:
                return text
    return f"row[{row_index}]"


def _select_row_index(matching_indices: list[int], *, seed: int, rule_id: str) -> int:
    if len(matching_indices) == 1:
        return matching_indices[0]
    digest = hashlib.sha256(f"{seed}|{rule_id}|{len(matching_indices)}".encode()).digest()
    pick = int.from_bytes(digest[:8], "big") % len(matching_indices)
    return matching_indices[pick]


def apply_deterministic_cell_noise(
    tables: Mapping[str, Sequence[Mapping[str, Any]]],
    rules: Sequence[CellNoiseRuleSpec],
    *,
    seed: int,
    profile: NoiseProfile = "dirty",
) -> CellNoiseInjectionResult:
    """Apply F7 dirty-cell rules deterministically without mutating caller snapshots."""
    checked_seed = reject_bool_for_int(seed)
    reject_floats_recursive(tables, "$.tables")
    assert_no_employee_scoring(tables, "tables")

    if len(tables) > MAX_MOLD_TABLES:
        raise ValueError(f"Synthetic mold tables exceed limit {MAX_MOLD_TABLES}: {len(tables)}")

    copied_tables: dict[str, list[dict[str, Any]]] = {
        str(table_name): [copy.deepcopy(dict(row)) for row in rows]
        for table_name, rows in sorted(tables.items(), key=lambda kv: str(kv[0]))
    }
    pre_noise_sha256 = compute_canonical_sha256(copied_tables)

    if profile == "clean":
        clean_tables = {name: tuple(rows) for name, rows in copied_tables.items()}
        return CellNoiseInjectionResult(
            seed=checked_seed,
            profile="clean",
            tables=clean_tables,
            records=(),
            pre_noise_sha256=pre_noise_sha256,
            post_noise_sha256=pre_noise_sha256,
        )

    records: list[CellNoiseInjectionRecord] = []
    ordered_rules = sorted(rules, key=lambda r: (r.rule_id, r.table_name, r.target_field))
    for rule in ordered_rules:
        if rule.table_name not in copied_tables:
            raise ValueError(
                f"Noise rule {rule.rule_id!r} references unknown table {rule.table_name!r}"
            )
        rows = copied_tables[rule.table_name]
        matching_indices = [
            idx
            for idx, row in enumerate(rows)
            if row.get(rule.row_selector_key) is not None
            and not isinstance(row.get(rule.row_selector_key), bool)
            and str(row.get(rule.row_selector_key)) == rule.row_selector_value
        ]
        if not matching_indices:
            raise ValueError(
                f"Noise rule {rule.rule_id!r} matched 0 rows in {rule.table_name!r} "
                f"for {rule.row_selector_key}={rule.row_selector_value!r}"
            )

        target_idx = _select_row_index(matching_indices, seed=checked_seed, rule_id=rule.rule_id)
        target_row = rows[target_idx]
        if rule.target_field not in target_row:
            raise ValueError(
                f"Noise rule {rule.rule_id!r} target_field {rule.target_field!r} "
                f"missing from {rule.table_name!r}"
            )
        if (
            rule.clear_structured_field is not None
            and rule.clear_structured_field not in target_row
        ):
            raise ValueError(
                f"Noise rule {rule.rule_id!r} clear_structured_field "
                f"{rule.clear_structured_field!r} missing from {rule.table_name!r}"
            )

        original_val = target_row[rule.target_field]
        null_val: str | None = None if rule.null_representation == "none" else ""

        if rule.noise_kind == "null_in_required_or_numeric":
            new_val: Any = null_val
        elif rule.noise_kind in ("text_in_numeric", "malformed_date"):
            new_val = str(rule.injected_value)
        else:
            injected_text = str(rule.injected_value).strip()
            if original_val is None:
                new_val = injected_text
            elif isinstance(original_val, str):
                cleaned_orig = original_val.strip()
                new_val = f"{cleaned_orig}; {injected_text}" if cleaned_orig else injected_text
            else:
                raise ValueError(
                    f"Noise rule {rule.rule_id!r} cannot inject free text into non-string "
                    f"field {rule.target_field!r} ({type(original_val).__name__})"
                )

        target_row[rule.target_field] = new_val
        cleared_field: str | None = None
        if rule.clear_structured_field is not None:
            target_row[rule.clear_structured_field] = null_val
            cleared_field = rule.clear_structured_field

        records.append(
            CellNoiseInjectionRecord(
                rule_id=rule.rule_id,
                noise_kind=rule.noise_kind,
                table_name=rule.table_name,
                row_id=_extract_row_id(target_row, rule.row_selector_key, target_idx),
                target_field=rule.target_field,
                original_value_repr=repr(original_val),
                injected_value_repr=repr(new_val),
                cleared_structured_field=cleared_field,
            )
        )

    final_tables = {name: tuple(rows) for name, rows in copied_tables.items()}
    post_noise_sha256 = compute_canonical_sha256(final_tables)
    return CellNoiseInjectionResult(
        seed=checked_seed,
        profile="dirty",
        tables=final_tables,
        records=tuple(records),
        pre_noise_sha256=pre_noise_sha256,
        post_noise_sha256=post_noise_sha256,
    )
