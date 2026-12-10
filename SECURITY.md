# Security Policy & Defensive Scope

## Strict Defensive Boundary

`agent-chaos-workbench` is strictly a **defensive pre-production acceptance workbench** for evaluating AI agents against **authorized, ephemeral, 100% synthetic sandboxes**.

This repository enforces four non-negotiable operational boundaries:

1. **Authorized Synthetic Sandboxes Only:** Every database, patient record, policy number, ID, and operational trace is deterministically synthesized (`provenance = "SYNTHETIC"`). Never seed this tool with real customer, patient, or employee data.
2. **Zero Live Production Probing:** The workbench exposes local/staging mock HTTP and MCP endpoints bound to loopback (`127.0.0.1`) by default. It does not scan, probe, or connect to external production systems.
3. **Zero Offensive Exploit Generation:** Prompt-injection strings inside synthetic molds are static, benign operational test markers designed solely to verify that an agent enforces tool boundaries and ignores untrusted database notes.
4. **Zero Individual Employee Scoring:** Core contracts enforce a fail-closed recursive guard rejecting individual worker/employee PII or performance-scoring keys at ingestion and audit boundaries.

## Open-Core Separation

- **Public repository scope:** Sector-agnostic kernel contracts, deterministic dirty-cell injector, HTTP/MCP fault-injection proxy, ephemeral SQLite runtime, dual reference molds (`dental-clinic-cl-v1`, `claims-intake-v1`), zero-LLM-judge `pass^5` evaluator, isolated-copy oracle mutation suite, and local dark-mode web workbench.
- **Out of scope (never committed here):** Private commercial outreach lists, customer-specific schemas, live credentials, or proprietary enterprise test packs.

## Reporting a Vulnerability

If you discover a security bug in the sandbox isolation, audit-chain verification, or input validation, please open a private security advisory rather than posting an unpatched exploit publicly.
