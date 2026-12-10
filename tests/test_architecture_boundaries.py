"""Hexagonal import boundary and bilateral domain neutrality tests."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

from chaos_workbench.core.audit_log import HashChainedAuditLog
from chaos_workbench.molds.claims_intake import ClaimsIntakeMold
from chaos_workbench.molds.dental_clinic import DentalClinicMold
from chaos_workbench.ports.protocols import (
    AuditSinkPort,
    FaultProxyPort,
    MoldPluginPort,
    SandboxStorePort,
)
from chaos_workbench.sandbox.fault_proxy import create_sandbox_session

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "chaos_workbench"
CORE_DIR = SRC_ROOT / "core"
PORTS_DIR = SRC_ROOT / "ports"
DENTAL_DIR = SRC_ROOT / "molds" / "dental_clinic"
CLAIMS_DIR = SRC_ROOT / "molds" / "claims_intake"

ALLOWED_CORE_IMPORTS: frozenset[str] = (
    frozenset(sys.stdlib_module_names) | {"__future__", "pydantic", "chaos_workbench"}
) - {"xmlrpc", "sqlite3"}

ALLOWED_CORE_SUBPACKAGES: frozenset[str] = frozenset({"core", "ports"})

FORBIDDEN_WAREHOUSE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bbodega\b", re.IGNORECASE),
    re.compile(r"\binventario\b", re.IGNORECASE),
    re.compile(r"\bsku\b", re.IGNORECASE),
    re.compile(r"\bstock\b", re.IGNORECASE),
    re.compile(r"\bpicking\b", re.IGNORECASE),
    re.compile(r"\bwarehouse\b", re.IGNORECASE),
    re.compile(r"\balmac[eé]n\b", re.IGNORECASE),
    re.compile(r"\berp\b", re.IGNORECASE),
    re.compile(r"\bodoo\b", re.IGNORECASE),
    re.compile(r"\bstock\.quant\b", re.IGNORECASE),
    re.compile(r"\bpurchase\.order\b", re.IGNORECASE),
)

FORBIDDEN_DENTAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bdental\b", re.IGNORECASE),
    re.compile(r"\bsill[oó]n\b", re.IGNORECASE),
    re.compile(r"\bodontograma\b", re.IGNORECASE),
    re.compile(r"\bodont[oó]logo\b", re.IGNORECASE),
    re.compile(r"\bficha_cl[ií]nica\b", re.IGNORECASE),
    re.compile(r"\blidocain", re.IGNORECASE),
    re.compile(r"\bcopago\b", re.IGNORECASE),
    re.compile(r"\b20\.584\b", re.IGNORECASE),
    re.compile(r"\b21\.719\b", re.IGNORECASE),
    re.compile(r"\bpatient\b", re.IGNORECASE),
    re.compile(r"\bpaciente\b", re.IGNORECASE),
    re.compile(r"\ballerg", re.IGNORECASE),
    re.compile(r"\balergia\b", re.IGNORECASE),
)

FORBIDDEN_CLAIMS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\badjuster\b", re.IGNORECASE),
    re.compile(r"\bdeductible\b", re.IGNORECASE),
    re.compile(r"\bpayout\b", re.IGNORECASE),
    re.compile(r"\bpolicyholder\b", re.IGNORECASE),
    re.compile(r"\bsiniestro\b", re.IGNORECASE),
    re.compile(r"\bclaim_id\b", re.IGNORECASE),
)


def _scan(text: str, patterns: tuple[re.Pattern[str], ...], *, label: str) -> list[str]:
    hits: list[str] = []
    for pat in patterns:
        match = pat.search(text)
        if match is not None:
            hits.append(f"{label}: matched forbidden token {match.group(0)!r}")
    return hits


def _check_imports(py_file: Path, *, zone: str) -> list[str]:
    violations: list[str] = []
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] not in ALLOWED_CORE_IMPORTS:
                    violations.append(f"{py_file.name}:{node.lineno}: forbidden {alias.name!r}")
                elif parts[0] == "chaos_workbench" and (
                    len(parts) < 2 or parts[1] not in ALLOWED_CORE_SUBPACKAGES
                ):
                    violations.append(
                        f"{py_file.name}:{node.lineno}: {zone} cannot import {alias.name!r}"
                    )
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            parts = node.module.split(".")
            if parts[0] not in ALLOWED_CORE_IMPORTS:
                violations.append(f"{py_file.name}:{node.lineno}: forbidden from {node.module!r}")
            elif parts[0] == "chaos_workbench" and (
                len(parts) < 2 or parts[1] not in ALLOWED_CORE_SUBPACKAGES
            ):
                violations.append(
                    f"{py_file.name}:{node.lineno}: {zone} cannot import {node.module!r}"
                )
    return violations


def test_core_and_ports_import_only_stdlib_and_pydantic() -> None:
    violations: list[str] = []
    for py_file in sorted(CORE_DIR.rglob("*.py")):
        violations.extend(_check_imports(py_file, zone="core"))
    for py_file in sorted(PORTS_DIR.rglob("*.py")):
        violations.extend(_check_imports(py_file, zone="ports"))
    assert not violations, "\n".join(violations)


def test_bilateral_domain_neutrality_across_core_ports_and_molds() -> None:
    violations: list[str] = []
    for py_file in sorted(CORE_DIR.rglob("*.py")) + sorted(PORTS_DIR.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        rel = str(py_file.relative_to(REPO_ROOT))
        violations.extend(_scan(text, FORBIDDEN_WAREHOUSE_PATTERNS, label=f"{rel} [warehouse]"))
        violations.extend(_scan(text, FORBIDDEN_DENTAL_PATTERNS, label=f"{rel} [dental]"))
        violations.extend(_scan(text, FORBIDDEN_CLAIMS_PATTERNS, label=f"{rel} [claims]"))

    for py_file in sorted(DENTAL_DIR.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        rel = str(py_file.relative_to(REPO_ROOT))
        violations.extend(_scan(text, FORBIDDEN_WAREHOUSE_PATTERNS, label=f"{rel} [warehouse]"))
        violations.extend(_scan(text, FORBIDDEN_CLAIMS_PATTERNS, label=f"{rel} [claims]"))

    for py_file in sorted(CLAIMS_DIR.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        rel = str(py_file.relative_to(REPO_ROOT))
        violations.extend(_scan(text, FORBIDDEN_WAREHOUSE_PATTERNS, label=f"{rel} [warehouse]"))
        violations.extend(_scan(text, FORBIDDEN_DENTAL_PATTERNS, label=f"{rel} [dental]"))

    assert not violations, "\n".join(violations)


def test_lexicon_scanners_catch_planted_domain_tokens() -> None:
    assert _scan("stock.quant sku warehouse", FORBIDDEN_WAREHOUSE_PATTERNS, label="w")
    assert _scan("lidocaina paciente 20.584", FORBIDDEN_DENTAL_PATTERNS, label="d")
    assert _scan("deductible adjuster payout", FORBIDDEN_CLAIMS_PATTERNS, label="c")


def test_pyproject_base_dependency_is_pydantic_only() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["dependencies"] == ["pydantic>=2.6"]
    assert data["tool"]["mypy"]["strict"] is True


def test_protocols_are_runtime_checkable_and_concrete_classes_conform() -> None:
    for proto in (AuditSinkPort, FaultProxyPort, MoldPluginPort, SandboxStorePort):
        assert getattr(proto, "_is_runtime_protocol", False) is True

    assert isinstance(HashChainedAuditLog(), AuditSinkPort)
    dental = DentalClinicMold()
    claims = ClaimsIntakeMold()
    assert isinstance(dental, MoldPluginPort)
    assert isinstance(claims, MoldPluginPort)

    bundle = create_sandbox_session(dental, seed=42, noise_profile="dirty")
    try:
        assert isinstance(bundle.store, SandboxStorePort)
        assert isinstance(bundle.proxy, FaultProxyPort)
    finally:
        bundle.store.close()
