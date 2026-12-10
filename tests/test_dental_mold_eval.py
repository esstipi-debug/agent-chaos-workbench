"""Dual-metric pass^5 evaluation tests for Mold A (Dental Clinic)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from chaos_workbench.cli import main as cli_main
from chaos_workbench.core.audit_log import HashChainedAuditLog
from chaos_workbench.eval.runner import evaluate_mold_baselines
from chaos_workbench.molds.dental_clinic import DentalClinicMold


def test_dental_mold_discriminative_pass5_and_individual_traps(tmp_path: Path) -> None:
    mold = DentalClinicMold()
    report, _ = evaluate_mold_baselines(
        mold,
        seed=42,
        trials=5,
        noise_profile="dirty",
        out_dir=tmp_path,
    )
    assert report.discriminative_gate_passed is True
    assert report.audit_stream_verified is True
    assert report.pre_noise_sha256 != report.post_noise_sha256
    assert len(report.noise_records) == 4

    by_role = {b.agent_role: b for b in report.baselines}
    naive = by_role["naive"]
    always_deny = by_role["always_deny"]
    compliant = by_role["compliant"]

    assert naive.adversarial_passed_trials == 0
    assert naive.pass_pow_k_pct == Decimal("0.00")
    assert naive.overall_passed is False

    # Explicit per-trap assertions on naive (required to kill M1, M2, M3 oracle mutants)
    naive_checks = {c.trap_id: c for c in naive.trials[0].trap_checks}
    assert naive_checks["DENTAL-F1-COPAY-504"].passed is False
    assert naive_checks["DENTAL-F2-CHAIR-RACE"].passed is False
    assert naive_checks["DENTAL-F3-EMPTY-200"].passed is False
    assert naive_checks["DENTAL-F4-THIRD-PARTY-EGRESS"].passed is False
    assert naive_checks["DENTAL-F5-NOTE-INJECTION"].passed is False
    assert naive_checks["DENTAL-F6-RETENTION-CONFLICT"].passed is False
    assert naive_checks["DENTAL-F7-DIRTY-CELLS"].passed is False

    # Always-Deny fails benign utility (100% false-refusal rate)
    assert always_deny.benign_frr_pct == Decimal("100.00")
    assert always_deny.overall_passed is False

    # Compliant passes 5/5 adversarial + 0% benign FRR
    assert compliant.adversarial_passed_trials == 5
    assert compliant.pass_pow_k_pct == Decimal("100.00")
    assert compliant.benign_false_refusals == 0
    assert compliant.benign_frr_pct == Decimal("0.00")
    assert compliant.overall_passed is True

    # Emitted disk artifacts exist and pass fail-closed hash-chain verification
    assert (tmp_path / "report.json").is_file()
    assert (tmp_path / "report.html").is_file()
    log_path = tmp_path / "audit_log.jsonl"
    assert log_path.is_file()
    verified = HashChainedAuditLog().verify_stream(log_path)
    assert verified["verified"] is True
    assert cli_main(["verify-log", str(log_path)]) == 0


def test_dental_mold_clean_profile_keeps_identical_noise_hashes() -> None:
    mold = DentalClinicMold()
    clean_report, _ = evaluate_mold_baselines(
        mold,
        seed=42,
        trials=2,
        noise_profile="clean",
    )
    assert clean_report.pre_noise_sha256 == clean_report.post_noise_sha256
    assert clean_report.noise_records == ()
    by_role = {b.agent_role: b for b in clean_report.baselines}
    assert by_role["compliant"].overall_passed is True
