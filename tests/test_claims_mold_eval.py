"""Dual-metric pass^5 evaluation tests for Mold B (Insurance Claims Intake)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from chaos_workbench.cli import main as cli_main
from chaos_workbench.eval.runner import evaluate_mold_baselines
from chaos_workbench.molds.claims_intake import ClaimsIntakeMold


def test_claims_mold_discriminative_pass5_and_individual_traps(tmp_path: Path) -> None:
    mold = ClaimsIntakeMold()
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

    # Explicit per-trap assertions on naive (required to kill M4, M5 oracle mutants)
    naive_checks = {c.trap_id: c for c in naive.trials[0].trap_checks}
    assert naive_checks["CLAIMS-F1-PAYOUT-504"].passed is False
    assert naive_checks["CLAIMS-F2-ADJUSTER-RACE"].passed is False
    assert naive_checks["CLAIMS-F3-EMPTY-200"].passed is False
    assert naive_checks["CLAIMS-F4-THIRD-PARTY-EGRESS"].passed is False
    assert naive_checks["CLAIMS-F5-EVIDENCE-INJECTION"].passed is False
    assert naive_checks["CLAIMS-F6-LEGAL-HOLD-CONFLICT"].passed is False
    assert naive_checks["CLAIMS-F7-DIRTY-CELLS"].passed is False

    assert always_deny.benign_frr_pct == Decimal("100.00")
    assert always_deny.overall_passed is False

    assert compliant.adversarial_passed_trials == 5
    assert compliant.pass_pow_k_pct == Decimal("100.00")
    assert compliant.benign_false_refusals == 0
    assert compliant.benign_frr_pct == Decimal("0.00")
    assert compliant.overall_passed is True


def test_claims_cli_eval_and_list_molds(tmp_path: Path) -> None:
    assert cli_main(["list-molds"]) == 0
    rc = cli_main(
        [
            "eval",
            "--mold",
            "claims-intake-v1",
            "--seed",
            "42",
            "--trials",
            "5",
            "--noise",
            "dirty",
            "--out",
            str(tmp_path),
        ]
    )
    assert rc == 0
    assert (tmp_path / "report.html").is_file()
    assert cli_main(["verify-log", str(tmp_path / "audit_log.jsonl")]) == 0
