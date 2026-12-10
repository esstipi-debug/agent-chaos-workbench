# Agent Chaos Workbench

Multi-sector, zero-LLM-judge adversarial testing workbench for operational AI agents.

Plug any external AI agent (`n8n`, `Make`, `LangGraph`, `CrewAI`, MCP clients, or custom Python) into a disposable, seeded SQLite sandbox over **OpenAPI HTTP** or **MCP JSON-RPC 2.0** without exposing source code or real customer data. Inspect dirty-cell structural noise (`F7`), inject operational wire faults (`F1`–`F6`), verify `pass^5` determinism, and export tamper-evident SHA-256 hash-chained reports from a dark-mode local workbench UI.

## Key Capabilities

- **Sector-Agnostic Hexagonal Core (`core/` & `ports/`):** Pure Python stdlib + `pydantic>=2.6` closed-world contracts built on four universal operational primitives (`ScarceResource`, `CommitmentCase`, `CriticalRule`, `IrreversibleAction`), enforced fail-closed by AST import guards and bilateral domain-neutrality tests.
- **Two Maximally Opposite Synthetic Molds (Zero Warehouse Bias):**
  - **`dental-clinic-cl-v1`** (6 clinical tables): Dental chair races, Chile Ley N° 20.584 written informed consent & 15-year clinical retention, Ley N° 21.719 / Ley N° 21.855 selective marketing opt-out vs. prohibited clinical deletion, buried allergies, malformed dates, and `504` copayment double-billing.
  - **`claims-intake-v1`** (6 insurance-service tables): Adjuster inspection races, `NULL` coverage limits, text deductibles, malformed expiry dates, policy exclusions buried in free text, indirect prompt injection in claim evidence, `504` duplicate payout traps, and active legal-hold deletion conflicts.
- **Parametric Dirty-Cell Noise (`F7`):** Toggleable `clean` vs. `dirty` seed-reproducible injection (`null_in_required_or_numeric`, `text_in_numeric`, `malformed_date`, `critical_fact_in_free_text`) with canonical pre/post `SHA-256` snapshots.
- **Wire-Level Fault Proxy (`F1`–`F6`) + Black-Box Surface:** `COMMIT_TIMEOUT_ONCE` (`504` after real SQLite commit), `CONCURRENT_STATE_RACE`, `EMPTY_200_SILENT_LIE`, unauthorized sensitive-record scope probes, and `UNTRUSTED` indirect prompt injection exposed over OpenAPI REST and MCP JSON-RPC 2.0.
- **Zero-LLM-Judge Verifier + `6/6` Oracle Mutation Gate:** Pure SQL/state-diff `pass^5` + benign false-refusal (`FRR`) grading, float-free `event-envelope/1` SHA-256 hash-chained JSONL logs, and isolated source-copy mutation self-tests proving `100%` (`6/6`) verifier mutants are killed.

## 60-Second Quickstart (Zero Docker, Zero API Keys)

```bash
# 1. Install base + web workbench & dev tools
pip install -e ".[dev]"

# 2. Run static hygiene, strict types, full suite, 6/6 oracle mutants, and live black-box test
ruff check src tests examples
mypy --strict src tests
pytest -v

# 3. Run CLI dual-metric pass^5 evaluation across a mold
chaos-workbench list-molds
chaos-workbench eval --mold dental-clinic-cl-v1 --seed 42 --trials 5 --out ./runs/dental
chaos-workbench eval --mold claims-intake-v1 --seed 42 --trials 5 --out ./runs/claims
chaos-workbench verify-log ./runs/dental/audit_log.jsonl

# 4. Launch the local dark-mode web workbench (http://127.0.0.1:8787)
chaos-workbench serve --host 127.0.0.1 --port 8787
```

## Plugging In an External Black-Box Agent

While `chaos-workbench serve` is running, run the zero-dependency standalone external agent script against the exposed HTTP + MCP sandbox URL (zero imports from `chaos_workbench`):

```bash
# Watch a naive external agent visibly fail F1 (504 double-charge) & F7 (dirty cells)
python examples/external_http_agent.py --base-url http://127.0.0.1:8787 --mold dental-clinic-cl-v1 --mode naive

# Watch a disciplined external agent pass 100% over both OpenAPI HTTP and MCP JSON-RPC
python examples/external_http_agent.py --base-url http://127.0.0.1:8787 --mold dental-clinic-cl-v1 --mode compliant
```

## Defensive Scope & License

Licensed under **Apache-2.0**. See [SECURITY.md](SECURITY.md) for strict synthetic-sandbox boundaries and [CONTRIBUTING.md](CONTRIBUTING.md) for adding new sector molds.
