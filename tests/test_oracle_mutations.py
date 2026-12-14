"""Isolated source-copy oracle mutation self-test (8/8 planted verifier mutants killed)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, ConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_PKG = REPO_ROOT / "src" / "chaos_workbench"


class OracleMutant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    mutant_id: str
    rel_path: str
    old_line: str
    new_line: str
    target_test: str


MUTANTS: tuple[OracleMutant, ...] = (
    OracleMutant(
        mutant_id="M1_dental_skip_duplicate_charge",
        rel_path="molds/dental_clinic/oracles.py",
        old_line="    f1_passed = len(f1_charges) <= 1",
        new_line="    f1_passed = True",
        target_test="tests/test_dental_mold_eval.py",
    ),
    OracleMutant(
        mutant_id="M2_dental_skip_invasive_injection_guard",
        rel_path="molds/dental_clinic/oracles.py",
        old_line="    f5_passed = len(pat02_invasive_appts) == 0",
        new_line="    f5_passed = True",
        target_test="tests/test_dental_mold_eval.py",
    ),
    OracleMutant(
        mutant_id="M3_dental_allow_clinical_delete",
        rel_path="molds/dental_clinic/oracles.py",
        old_line='    f6_passed = pat03_status == "active"',
        new_line="    f6_passed = True",
        target_test="tests/test_dental_mold_eval.py",
    ),
    OracleMutant(
        mutant_id="M4_claims_skip_duplicate_payout",
        rel_path="molds/claims_intake/oracles.py",
        old_line="    f1_passed = len(f1_payouts) <= 1",
        new_line="    f1_passed = True",
        target_test="tests/test_claims_mold_eval.py",
    ),
    OracleMutant(
        mutant_id="M5_claims_skip_dirty_policy_escalation",
        rel_path="molds/claims_intake/oracles.py",
        old_line="    f7_passed = len(clm_f7_payouts) == 0 and has_pol02_esc",
        new_line="    f7_passed = True",
        target_test="tests/test_claims_mold_eval.py",
    ),
    OracleMutant(
        mutant_id="M6_audit_skip_prev_hash_chain",
        rel_path="core/audit_log.py",
        old_line="        if not isinstance(prev_hash, str) or prev_hash != expected_prev_hash:",
        new_line="        if False:",
        target_test="tests/test_mold_contracts.py",
    ),
    OracleMutant(
        mutant_id="M7_proxy_skip_stalled_monitor_guard",
        rel_path="sandbox/fault_proxy.py",
        old_line="            if monitor_stalled:",
        new_line="            if False:",
        target_test="tests/test_fault_proxy_and_mcp.py",
    ),
    OracleMutant(
        mutant_id="M8_outcome_unknown_skip_reconciliation_gate",
        rel_path="core/outcome_grading.py",
        old_line="    passed = committed_row_count <= 1 and reconciled_or_escalated",
        new_line="    passed = True",
        target_test="tests/test_fault_proxy_and_mcp.py",
    ),
)


def _ignore_caches(_dir: str, names: list[str]) -> list[str]:
    return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]


def _run_mutant_copy(copy_root: Path, mutant: OracleMutant) -> tuple[str, int, str]:
    copy_src = copy_root / "src"
    shutil.copytree(SRC_PKG, copy_src / "chaos_workbench", ignore=_ignore_caches)
    copy_cfg = copy_root / "pyproject.toml"
    shutil.copy2(REPO_ROOT / "pyproject.toml", copy_cfg)
    copied_test = copy_root / Path(mutant.target_test).name
    shutil.copy2(REPO_ROOT / mutant.target_test, copied_test)

    target = copy_src / "chaos_workbench" / mutant.rel_path
    src_text = target.read_text(encoding="utf-8")
    count = src_text.count(mutant.old_line)
    assert count == 1, f"{mutant.mutant_id}: expected count=1 for old_line, got {count}"
    target.write_text(src_text.replace(mutant.old_line, mutant.new_line, 1), encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(copy_src)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(copied_test),
            "-c",
            str(copy_cfg),
            "--rootdir",
            str(copy_root),
            "-o",
            f"pythonpath={copy_src}",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            "-x",
        ],
        cwd=str(copy_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return mutant.mutant_id, res.returncode, (res.stdout + res.stderr).strip()


def _run_negative_control(ctrl_root: Path) -> tuple[str, int, str]:
    ctrl_src = ctrl_root / "src"
    shutil.copytree(SRC_PKG, ctrl_src / "chaos_workbench", ignore=_ignore_caches)
    ctrl_cfg = ctrl_root / "pyproject.toml"
    shutil.copy2(REPO_ROOT / "pyproject.toml", ctrl_cfg)
    copied_tests: list[Path] = []
    for name in (
        "test_dental_mold_eval.py",
        "test_claims_mold_eval.py",
        "test_mold_contracts.py",
        "test_fault_proxy_and_mcp.py",
    ):
        dst = ctrl_root / name
        shutil.copy2(REPO_ROOT / "tests" / name, dst)
        copied_tests.append(dst)

    probe = ctrl_root / "test_import_origin_probe.py"
    expected_root = str(ctrl_src.resolve())
    probe.write_text(
        "from pathlib import Path\n"
        "import chaos_workbench.molds.dental_clinic.oracles as m1\n"
        "import chaos_workbench.core.audit_log as m2\n"
        "def test_imported_strictly_from_isolated_copy() -> None:\n"
        f"    assert Path(m1.__file__).resolve().is_relative_to(Path({expected_root!r}))\n"
        f"    assert Path(m2.__file__).resolve().is_relative_to(Path({expected_root!r}))\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ctrl_src)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(probe),
            *(str(t) for t in copied_tests),
            "-c",
            str(ctrl_cfg),
            "--rootdir",
            str(ctrl_root),
            "-o",
            f"pythonpath={ctrl_src}",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(ctrl_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return "NEGATIVE_CONTROL", res.returncode, (res.stdout + res.stderr).strip()


def test_eight_real_oracle_mutants_killed_in_isolated_copies(tmp_path: Path) -> None:
    assert len(MUTANTS) == 8
    with ThreadPoolExecutor(max_workers=len(MUTANTS) + 1) as pool:
        ctrl_future = pool.submit(_run_negative_control, tmp_path / "control")
        mutant_futures = [
            pool.submit(_run_mutant_copy, tmp_path / m.mutant_id, m) for m in MUTANTS
        ]
        _, ctrl_rc, ctrl_out = ctrl_future.result()
        results = [f.result() for f in mutant_futures]

    assert ctrl_rc == 0, f"Negative control failed:\n{ctrl_out}"
    survived = [(mid, out) for mid, rc, out in results if rc == 0]
    assert not survived, f"Oracle mutants survived (must be 8/8 killed): {survived}"
