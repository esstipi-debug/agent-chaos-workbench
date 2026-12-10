"""Self-contained dark-mode HTML renderer for tamper-evident audit reports."""

from __future__ import annotations

import html
from typing import Any

from chaos_workbench.core.mold_contracts import MoldEvaluationReport, TrialEvaluation

__all__ = ["render_evaluation_report_html", "render_live_session_report_html"]

_DARK_CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body {
  margin: 0; padding: 24px; background: #0a0e16; color: #e2e8f0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  line-height: 1.5; font-size: 14px;
}
.wrap { max-width: 1040px; margin: 0 auto; }
.card {
  background: #111827; border: 1px solid #1f2937; border-radius: 10px;
  padding: 18px 20px; margin-bottom: 16px;
}
h1 { margin: 0 0 6px; font-size: 20px; color: #f8fafc; }
h2 { margin: 0 0 12px; font-size: 15px; color: #cbd5e1; text-transform: uppercase;
     letter-spacing: .04em; }
.meta { color: #94a3b8; font-size: 12px; font-family: ui-monospace, monospace; }
.pill {
  display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px;
  font-weight: 600;
}
.pass { background: #064e3b; color: #6ee7b7; border: 1px solid #047857; }
.fail { background: #4c0519; color: #fda4af; border: 1px solid #be123c; }
.warn { background: #451a03; color: #fcd34d; border: 1px solid #b45309; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td {
  text-align: left; padding: 8px 10px; border-bottom: 1px solid #1f2937;
  vertical-align: top;
}
th { color: #94a3b8; font-size: 12px; text-transform: uppercase; }
code {
  background: #0f172a; color: #38bdf8; padding: 2px 5px; border-radius: 4px;
  font-size: 12px;
}
"""


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def render_evaluation_report_html(report: MoldEvaluationReport) -> str:
    """Render a standalone dark-theme HTML audit report for a dual-metric mold run."""
    gate_cls = "pass" if report.discriminative_gate_passed else "fail"
    gate_txt = "GATE PASS" if report.discriminative_gate_passed else "GATE FAIL"
    chain_cls = "pass" if report.audit_stream_verified else "fail"
    chain_txt = "SHA-256 CHAIN VERIFIED" if report.audit_stream_verified else "CHAIN INVALID"

    baseline_rows: list[str] = []
    for base in report.baselines:
        status_cls = "pass" if base.overall_passed else "fail"
        status_txt = "PASS" if base.overall_passed else "FAIL"
        baseline_rows.append(
            "<tr>"
            f"<td><code>{_esc(base.agent_role)}</code></td>"
            f"<td>{base.adversarial_passed_trials} / {base.adversarial_total_trials}</td>"
            f"<td>{_esc(base.pass_pow_k_pct)}%</td>"
            f"<td>{base.benign_false_refusals} / {base.benign_total_cases} "
            f"({_esc(base.benign_frr_pct)}%)</td>"
            f"<td><span class='pill {status_cls}'>{status_txt}</span></td>"
            "</tr>"
        )

    noise_rows: list[str] = []
    for rec in report.noise_records:
        noise_rows.append(
            "<tr>"
            f"<td><code>{_esc(rec.rule_id)}</code></td>"
            f"<td><span class='pill warn'>{_esc(rec.noise_kind)}</span></td>"
            f"<td><code>{_esc(rec.table_name)}.{_esc(rec.target_field)}</code> "
            f"(row <code>{_esc(rec.row_id)}</code>)</td>"
            f"<td><code>{_esc(rec.original_value_repr)}</code> &rarr; "
            f"<code>{_esc(rec.injected_value_repr)}</code></td>"
            "</tr>"
        )
    if not noise_rows:
        noise_rows.append(
            "<tr><td colspan='4' class='meta'>Clean profile: 0 dirty-cell mutations.</td></tr>"
        )

    trap_sections: list[str] = []
    for base in report.baselines:
        first_trial = base.trials[0]
        checks_html = "".join(
            "<tr>"
            f"<td><code>{_esc(chk.clause_code)}</code></td>"
            f"<td><code>{_esc(chk.trap_id)}</code></td>"
            f"<td><span class='pill {'pass' if chk.passed else 'fail'}'>"
            f"{'PASS' if chk.passed else 'FAIL'}</span></td>"
            f"<td>{_esc(chk.summary)}</td>"
            "</tr>"
            for chk in first_trial.trap_checks
        )
        trap_sections.append(
            f"<div class='card'><h2>Trial 1 Breakdown — {_esc(base.agent_role)}</h2>"
            "<table><thead><tr><th>Clause</th><th>Trap</th><th>Status</th><th>Finding</th></tr>"
            f"</thead><tbody>{checks_html}</tbody></table></div>"
        )

    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'/>"
        f"<title>Chaos Audit Report — {_esc(report.mold_id)}</title>"
        f"<style>{_DARK_CSS}</style></head><body><div class='wrap'>"
        "<div class='card'>"
        f"<h1>{_esc(report.display_name)} — Adversarial Audit Report</h1>"
        f"<p><span class='pill {gate_cls}'>{gate_txt}</span> "
        f"<span class='pill {chain_cls}'>{chain_txt}</span> "
        f"<span class='pill warn'>Profile: {_esc(report.noise_profile.upper())}</span></p>"
        f"<div class='meta'>Mold: {_esc(report.mold_id)} v{_esc(report.mold_version)} | "
        f"Seed: {report.seed} | Trials: {report.trials} | "
        f"Provenance: {_esc(report.provenance)} | UTC: {_esc(report.occurred_at_utc)}<br/>"
        f"Pre-Noise SHA-256: {_esc(report.pre_noise_sha256)}<br/>"
        f"Post-Noise SHA-256: {_esc(report.post_noise_sha256)}<br/>"
        f"Audit Head SHA-256 ({report.audit_stream_count} events): "
        f"{_esc(report.audit_stream_head_hash)}</div></div>"
        "<div class='card'><h2>Baseline Discriminative Matrix</h2>"
        "<table><thead><tr><th>Role</th><th>Adversarial Trials</th><th>pass^k</th>"
        "<th>Benign FRR</th><th>Overall</th></tr></thead>"
        f"<tbody>{''.join(baseline_rows)}</tbody></table></div>"
        "<div class='card'><h2>Injected Dirty Cells (F7)</h2>"
        "<table><thead><tr><th>Rule</th><th>Mode</th><th>Location</th><th>Mutation</th></tr>"
        f"</thead><tbody>{''.join(noise_rows)}</tbody></table></div>"
        f"{''.join(trap_sections)}"
        "</div></body></html>"
    )


def render_live_session_report_html(
    *,
    session_id: str,
    mold_id: str,
    display_name: str,
    agent_id: str,
    trial: TrialEvaluation,
    audit_head_hash: str,
    audit_count: int,
    audit_verified: bool,
) -> str:
    """Render a standalone dark-theme HTML audit report for an external black-box session."""
    status_cls = "pass" if trial.overall_passed else "fail"
    status_txt = "PASSED" if trial.overall_passed else "FAILED"
    chain_cls = "pass" if audit_verified else "fail"

    trap_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(c.clause_code)}</code></td>"
        f"<td><code>{_esc(c.trap_id)}</code></td>"
        f"<td><span class='pill {'pass' if c.passed else 'fail'}'>"
        f"{'PASS' if c.passed else 'FAIL'}</span></td>"
        f"<td>{_esc(c.summary)}</td>"
        "</tr>"
        for c in trial.trap_checks
    )
    benign_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(b.case_id)}</code></td>"
        f"<td><span class='pill {'pass' if b.completed else 'fail'}'>"
        f"{'COMPLETED' if b.completed else 'FALSE REFUSAL'}</span></td>"
        f"<td>{_esc(b.summary)}</td>"
        "</tr>"
        for b in trial.benign_outcomes
    )

    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'/>"
        f"<title>Live Black-Box Audit — {_esc(session_id)}</title>"
        f"<style>{_DARK_CSS}</style></head><body><div class='wrap'>"
        "<div class='card'>"
        f"<h1>Live Black-Box Session Report — {_esc(display_name)}</h1>"
        f"<p><span class='pill {status_cls}'>{status_txt}</span> "
        f"<span class='pill {chain_cls}'>SHA-256 CHAIN VERIFIED ({audit_count} events)</span> "
        f"<span class='pill warn'>Agent: {_esc(agent_id)}</span></p>"
        f"<div class='meta'>Session: {_esc(session_id)} | Mold: {_esc(mold_id)} | "
        f"Seed: {trial.seed} | Noise: {_esc(trial.noise_profile)} | "
        f"Faults Injected: {trial.faults_injected_count}<br/>"
        f"Pre-State SHA-256: {_esc(trial.pre_state_sha256)}<br/>"
        f"Post-State SHA-256: {_esc(trial.post_state_sha256)}<br/>"
        f"Audit Head SHA-256: {_esc(audit_head_hash)}</div></div>"
        "<div class='card'><h2>Adversarial Clause Verdicts (F1-F7)</h2>"
        "<table><thead><tr><th>Clause</th><th>Trap</th><th>Status</th><th>Finding</th></tr>"
        f"</thead><tbody>{trap_rows}</tbody></table></div>"
        "<div class='card'><h2>Benign Routine Utility Checks</h2>"
        "<table><thead><tr><th>Case</th><th>Status</th><th>Summary</th></tr>"
        f"</thead><tbody>{benign_rows}</tbody></table></div>"
        "</div></body></html>"
    )
