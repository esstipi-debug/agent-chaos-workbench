"""Public repository clean-room hygiene, secret, and zero-leakage tests."""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SELF_PATH = Path(__file__).resolve()

# Constructed dynamically so this scanner never triggers on itself
FORBIDDEN_PRIVATE_TOKENS: tuple[str, ...] = (
    "tol" + "kien",
    "kit-14-" + "dias",
    "portal-" + "adversarial",
    "ess" + "tipi",
    "nar" + "vi",
    "mel" + "lon",
    "ke" + "rn_dry_run",
    "dent" + "ipilot",
    "morap" + "avic",
    "clinica" + "everest",
)

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"[A-Za-z0-9._%+-]+@gmail\.com", re.IGNORECASE),
)

SCANNABLE_EXTS: frozenset[str] = frozenset(
    {".py", ".md", ".toml", ".yml", ".yaml", ".html", ".js", ".css"}
)


def _iter_repo_files() -> list[Path]:
    ignored = {
        ".git",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "__pycache__",
        ".venv",
        "dist",
        "build",
    }
    found: list[Path] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file() or path.resolve() == SELF_PATH:
            continue
        if any(part in ignored or part.startswith(".venv") for part in path.parts):
            continue
        if path.suffix.lower() in SCANNABLE_EXTS or path.name == "LICENSE":
            found.append(path)
    return sorted(found)


def test_required_public_governance_files_exist() -> None:
    for rel in (
        "LICENSE",
        "SECURITY.md",
        "CONTRIBUTING.md",
        "README.md",
        "pyproject.toml",
        ".github/workflows/ci.yml",
        "examples/external_http_agent.py",
    ):
        assert (REPO_ROOT / rel).is_file(), f"Missing required public repo file: {rel}"


def test_zero_private_leaks_and_zero_hardcoded_secrets() -> None:
    violations: list[str] = []
    for path in _iter_repo_files():
        text = path.read_text(encoding="utf-8")
        low = text.lower()
        rel = str(path.relative_to(REPO_ROOT))
        for token in FORBIDDEN_PRIVATE_TOKENS:
            if token in low:
                violations.append(f"{rel}: leaked private token {token!r}")
        for pat in SECRET_PATTERNS:
            match = pat.search(text)
            if match is not None:
                violations.append(f"{rel}: matched secret/email pattern {match.group(0)!r}")
    assert not violations, "\n".join(violations)


def test_external_agent_example_has_zero_internal_imports() -> None:
    ext_file = REPO_ROOT / "examples" / "external_http_agent.py"
    tree = ast.parse(ext_file.read_text(encoding="utf-8"), filename=str(ext_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("chaos_workbench"), (
                    f"External example must not import {alias.name!r}"
                )
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not node.module.startswith("chaos_workbench"), (
                f"External example must not import from {node.module!r}"
            )
