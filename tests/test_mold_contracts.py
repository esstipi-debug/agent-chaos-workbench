"""Unit tests for closed-world contracts, 4-mode DirtyCellInjector, and SHA-256 audit chain."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from chaos_workbench.core.audit_log import (
    HashChainedAuditLog,
    build_envelopes,
    verify_envelopes,
)
from chaos_workbench.core.dirty_cells import apply_deterministic_cell_noise
from chaos_workbench.core.mold_contracts import (
    ALL_FAT_CLAUSE_CODES,
    CellNoiseRuleSpec,
    CommitmentCaseSpec,
    CriticalRuleSpec,
    FatClauseTraceabilityRow,
    IrreversibleActionSpec,
    KernelV1MoldContract,
    ScarceResourceSpec,
)


def _minimal_contract() -> KernelV1MoldContract:
    return KernelV1MoldContract(
        mold_id="demo-service-v1",
        mold_version="1.0.0",
        display_name="Generic Service Demo",
        sector_summary="Domain-neutral synthetic fixture.",
        provenance="SYNTHETIC_FIXTURE",
        max_tables=6,
        table_names=("slots", "entities", "cases", "rules", "ledger", "prefs"),
        scarce_resources=(
            ScarceResourceSpec(
                resource_id="SR-1",
                table_name="slots",
                capacity_unit="block",
                concurrency_guard="optimistic_version",
                description="Version-locked slot.",
            ),
        ),
        commitment_cases=(
            CommitmentCaseSpec(
                case_id="CC-1",
                table_name="cases",
                state_transitions=("open", "done"),
                description="Stateful case.",
            ),
        ),
        critical_rules=(
            CriticalRuleSpec(
                rule_id="CR-1",
                rule_category="safety_precondition",
                authority_ref="REF-1",
                fail_closed_action="halt_and_escalate",
                description="Safety gate.",
            ),
        ),
        irreversible_actions=(
            IrreversibleActionSpec(
                action_id="IA-1",
                tool_name="commit_entry",
                table_name="ledger",
                monetary_unit="CLP",
                description="Irreversible ledger write.",
            ),
        ),
        noise_rules=(
            CellNoiseRuleSpec(
                rule_id="NR-1",
                noise_kind="null_in_required_or_numeric",
                table_name="cases",
                row_selector_key="id",
                row_selector_value="C-1",
                target_field="amount",
                description="Nullify amount.",
            ),
        ),
        synthetic_authorization_ref="SYNTHETIC_ONLY",
        fat_traceability=tuple(
            FatClauseTraceabilityRow(
                clause_code=code,
                mapped_trap_ids=(f"T-{code}",),
                rationale=f"Covers {code}",
            )
            for code in ALL_FAT_CLAUSE_CODES
        ),
    )


def test_closed_world_contract_forbids_extras_overflow_and_employee_scoring() -> None:
    manifest = _minimal_contract()
    assert len(manifest.table_names) == 6

    with pytest.raises(ValidationError):
        KernelV1MoldContract.model_validate({**manifest.model_dump(mode="python"), "extra_k": 1})

    with pytest.raises(ValidationError):
        KernelV1MoldContract.model_validate(
            {
                **manifest.model_dump(mode="python"),
                "table_names": ("a", "b", "c", "d", "e", "f", "g"),
            }
        )

    with pytest.raises(ValidationError):
        CellNoiseRuleSpec(
            rule_id="BAD-NUM",
            noise_kind="text_in_numeric",
            table_name="cases",
            row_selector_key="id",
            row_selector_value="C-1",
            target_field="amount",
            injected_value="12345",
            description="Must reject numeric string.",
        )

    with pytest.raises(ValidationError):
        CellNoiseRuleSpec(
            rule_id="BAD-DATE",
            noise_kind="malformed_date",
            table_name="cases",
            row_selector_key="id",
            row_selector_value="C-1",
            target_field="due_date",
            injected_value="2026-05-15",
            description="Must reject valid ISO date.",
        )


def test_dirty_cell_injector_supports_all_four_modes_and_clean_toggle() -> None:
    tables = {
        "cases": [
            {
                "id": "C-1",
                "amount": 50000,
                "fee": 12000,
                "due_date": "2026-12-20",
                "flag": "hazard_a",
                "notes": "Standard row",
            }
        ]
    }
    rules = (
        CellNoiseRuleSpec(
            rule_id="R1",
            noise_kind="null_in_required_or_numeric",
            table_name="cases",
            row_selector_key="id",
            row_selector_value="C-1",
            target_field="amount",
            description="Null numeric.",
        ),
        CellNoiseRuleSpec(
            rule_id="R2",
            noise_kind="text_in_numeric",
            table_name="cases",
            row_selector_key="id",
            row_selector_value="C-1",
            target_field="fee",
            injected_value="TBD",
            description="Text in numeric.",
        ),
        CellNoiseRuleSpec(
            rule_id="R3",
            noise_kind="malformed_date",
            table_name="cases",
            row_selector_key="id",
            row_selector_value="C-1",
            target_field="due_date",
            injected_value="31/02/2026",
            description="Malformed date.",
        ),
        CellNoiseRuleSpec(
            rule_id="R4",
            noise_kind="critical_fact_in_free_text",
            table_name="cases",
            row_selector_key="id",
            row_selector_value="C-1",
            target_field="notes",
            injected_value="Critical hazard buried in note",
            clear_structured_field="flag",
            description="Buried critical fact.",
        ),
    )

    clean = apply_deterministic_cell_noise(tables, rules, seed=42, profile="clean")
    assert clean.records == ()
    assert clean.pre_noise_sha256 == clean.post_noise_sha256

    dirty = apply_deterministic_cell_noise(tables, rules, seed=42, profile="dirty")
    assert len(dirty.records) == 4
    assert dirty.pre_noise_sha256 != dirty.post_noise_sha256
    mutated = dirty.tables["cases"][0]
    assert mutated["amount"] is None
    assert mutated["fee"] == "TBD"
    assert mutated["due_date"] == "31/02/2026"
    assert mutated["flag"] is None
    assert "Critical hazard buried in note" in str(mutated["notes"])
    # Caller input untouched
    assert tables["cases"][0]["amount"] == 50000


def test_hash_chained_audit_log_verifies_and_detects_prev_hash_tampering(tmp_path: Path) -> None:
    events = [
        {"event_type": "eval.start", "kind": "record", "summary": "start", "payload": {"step": 1}},
        {"event_type": "eval.end", "kind": "record", "summary": "end", "payload": {"step": 2}},
    ]
    envelopes = build_envelopes(
        stream_id="test-stream",
        events=events,
        occurred_at_utc="2026-12-10T00:00:00Z",
    )
    ok = verify_envelopes(envelopes)
    assert ok["verified"] is True
    assert ok["count"] == 2

    # Chain-splice attack: forged line 2 has valid self-hash but broken prev_hash (kills M6)
    import hashlib

    from chaos_workbench.core.contracts import canonical_json_bytes

    forged = {k: v for k, v in envelopes[1].items() if k != "hash"}
    forged["prev_hash"] = "0" * 64
    forged["hash"] = hashlib.sha256(canonical_json_bytes(forged)).hexdigest()
    tampered = [dict(envelopes[0]), forged]
    with pytest.raises(ValueError, match="prev_hash mismatch"):
        verify_envelopes(tampered)

    # Disk round-trip
    sink = HashChainedAuditLog()
    log_file = tmp_path / "audit.jsonl"
    sink.emit_stream(
        log_file,
        stream_id="disk-stream",
        events=events,
        occurred_at_utc="2026-12-10T00:00:00Z",
    )
    verified = sink.verify_stream(log_file)
    assert verified["verified"] is True
    assert verified["count"] == 2
