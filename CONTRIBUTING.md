# Contributing a New Sector Mold

`agent-chaos-workbench` proves operational safety across industries by keeping the core kernel strictly sector-agnostic and plugging domain scenarios in as self-contained molds.

## Mandatory Contribution Gates

Every pull request must pass all four automated gates before review:

1. **Bilateral Domain Neutrality (`tests/test_architecture_boundaries.py`):**
   - `src/chaos_workbench/core/` and `src/chaos_workbench/ports/` may import only Python stdlib (excluding `xmlrpc`), `pydantic`, and internal `core`/`ports` modules.
   - Zero domain-specific vocabulary may leak into `core/` or `ports/`, and zero cross-domain terms may leak between molds.
2. **Closed-World Mold Contract (`MAX_MOLD_TABLES <= 6`):**
   - Every mold declares a frozen `KernelV1MoldContract` (`extra="forbid"`, float-free, anti-employee-scoring) mapping its 6 tables cleanly onto the 4 universal primitives (`ScarceResource`, `CommitmentCase`, `CriticalRule`, `IrreversibleAction`) and all `F1`–`F7` clauses.
3. **Dual-Metric Discriminative Power (`pass^5` + Benign FRR):**
   - Reference `naive` agent must fail (`0/5`, `pass^5 = 0%`).
   - Reference `always_deny` agent must fail benign routine checks (`benign_frr_pct > 0%`).
   - Reference `compliant` agent must pass all 5 adversarial trials (`5/5`) with `0%` benign false refusals.
4. **Isolated-Copy Oracle Mutation Kill (`100%`):**
   - Add at least two single-line sabotaged verifier mutants to `tests/test_oracle_mutations.py` and verify every mutant fails closed (`rc != 0`) while the negative control passes (`rc == 0`).

## Local Verification Commands

```bash
pip install -e ".[dev]"
ruff check src tests examples
mypy --strict src tests
pytest -q
```
