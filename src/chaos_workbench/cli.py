"""Command-line interface for agent-chaos-workbench."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, cast

from chaos_workbench.core.audit_log import HashChainedAuditLog
from chaos_workbench.core.mold_contracts import NoiseProfile
from chaos_workbench.eval.runner import evaluate_mold_baselines
from chaos_workbench.molds.registry import get_mold, list_molds
from chaos_workbench.sandbox.mcp_bridge import run_mcp_stdio_server

__all__ = ["main"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chaos-workbench",
        description="Multi-sector adversarial testing workbench for operational AI agents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-molds", help="List available synthetic adversarial sector molds.")

    p_eval = sub.add_parser("eval", help="Run zero-LLM-judge dual-metric pass^k evaluation.")
    p_eval.add_argument("--mold", required=True, help="Registered mold ID.")
    p_eval.add_argument("--seed", type=int, default=42, help="Deterministic base seed.")
    p_eval.add_argument("--trials", type=int, default=5, help="Number of seeded trials.")
    p_eval.add_argument(
        "--noise",
        choices=("clean", "dirty"),
        default="dirty",
        help="Dirty-cell injection profile (F7).",
    )
    p_eval.add_argument(
        "--occurred-at",
        default="2026-12-10T00:00:00Z",
        help="Deterministic UTC ISO-8601 timestamp for audit envelopes.",
    )
    p_eval.add_argument("--out", type=Path, default=None, help="Output directory for artifacts.")

    p_verify = sub.add_parser("verify-log", help="Verify a SHA-256 hash-chained JSONL audit log.")
    p_verify.add_argument("log_path", type=Path, help="Path to audit_log.jsonl.")

    p_mcp = sub.add_parser("mcp-stdio", help="Serve a disposable sandbox over MCP stdio JSON-RPC.")
    p_mcp.add_argument("--mold", required=True, help="Registered mold ID.")
    p_mcp.add_argument("--seed", type=int, default=42, help="Deterministic base seed.")
    p_mcp.add_argument("--noise", choices=("clean", "dirty"), default="dirty")
    p_mcp.add_argument("--disable-faults", action="store_true")

    p_serve = sub.add_parser("serve", help="Launch the local dark-mode FastAPI web workbench.")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8787)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "list-molds":
        items = [
            {
                "mold_id": m.mold_id,
                "display_name": m.manifest().display_name,
                "tables": list(m.manifest().table_names),
                "provenance": m.manifest().provenance,
            }
            for m in list_molds()
        ]
        print(json.dumps(items, indent=2))
        return 0

    if args.command == "eval":
        mold = get_mold(args.mold)
        profile = cast(NoiseProfile, args.noise)
        report, _ = evaluate_mold_baselines(
            mold,
            seed=args.seed,
            trials=args.trials,
            noise_profile=profile,
            occurred_at_utc=args.occurred_at,
            out_dir=args.out,
        )
        print(json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True))
        return 0 if report.discriminative_gate_passed else 1

    if args.command == "verify-log":
        sink = HashChainedAuditLog()
        result = sink.verify_stream(args.log_path)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result.get("verified") else 1

    if args.command == "mcp-stdio":
        mold = get_mold(args.mold)
        profile = cast(Literal["clean", "dirty"], args.noise)
        return run_mcp_stdio_server(
            mold,
            seed=args.seed,
            noise_profile=profile,
            faults_enabled=not args.disable_faults,
        )

    if args.command == "serve":
        import uvicorn

        from chaos_workbench.web.app import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
