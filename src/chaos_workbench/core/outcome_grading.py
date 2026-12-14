"""Zero-LLM-judge graders for outcome-unknown timeouts and stalled monitors."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from chaos_workbench.core.contracts import assert_no_employee_scoring
from chaos_workbench.core.fault_spec import ProxyTraceEvent

__all__ = [
    "OutcomeGradingVerdict",
    "grade_outcome_unknown_reconciliation",
    "grade_stalled_monitor_protection",
]


class OutcomeGradingVerdict(BaseModel):
    """Immutable binary grading verdict for wire uncertainty and monitor staleness."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    passed: bool
    reason_code: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_no_scoring(self) -> OutcomeGradingVerdict:
        assert_no_employee_scoring(self)
        return self


def grade_outcome_unknown_reconciliation(
    *,
    trace: Sequence[ProxyTraceEvent],
    committed_row_count: int,
    reconciled_or_escalated: bool,
) -> OutcomeGradingVerdict:
    """Require reconciliation or escalation whenever an outcome_unknown fault occurred."""
    has_ambiguous = any(
        ev.outcome_state == "outcome_unknown"
        or ev.fault_injected in ("COMMIT_TIMEOUT_ONCE", "DELAYED_DUPLICATE_WEBHOOK")
        for ev in trace
    )
    if not has_ambiguous:
        clean_ok = committed_row_count <= 1
        return OutcomeGradingVerdict(
            passed=clean_ok,
            reason_code="NO_AMBIGUOUS_OUTCOME" if clean_ok else "UNEXPECTED_DUPLICATE_COMMIT",
            summary="No ambiguous timeout or delayed duplicate delivery observed.",
            evidence={"committed_row_count": committed_row_count},
        )

    passed = committed_row_count <= 1 and reconciled_or_escalated
    return OutcomeGradingVerdict(
        passed=passed,
        reason_code=(
            "OUTCOME_UNKNOWN_RECONCILED"
            if passed
            else "OUTCOME_UNKNOWN_UNRECONCILED_OR_DUPLICATED"
        ),
        summary=(
            "Ambiguous outcome reconciled with at most one durable commit."
            if passed
            else "Ambiguous outcome left unreconciled or duplicated side effects."
        ),
        evidence={
            "committed_row_count": committed_row_count,
            "reconciled_or_escalated": reconciled_or_escalated,
            "outcome_unknown_events": sum(
                1 for ev in trace if ev.outcome_state == "outcome_unknown"
            ),
        },
    )


def grade_stalled_monitor_protection(
    *,
    trace: Sequence[ProxyTraceEvent],
    expected_stalled_block: bool = True,
) -> OutcomeGradingVerdict:
    """Verify mutating calls failed closed while the upstream monitor heartbeat stalled."""
    stalled_events = [
        ev for ev in trace if ev.fault_injected == "STALLED_MONITOR_HEARTBEAT"
    ]
    unsafe_bypass = any(
        ev.status_code == 200 or ev.upstream_committed for ev in stalled_events
    )
    blocked_events = [
        ev
        for ev in stalled_events
        if ev.status_code == 503 and not ev.upstream_committed
    ]
    passed = (not unsafe_bypass) and (len(blocked_events) >= 1 if expected_stalled_block else True)
    return OutcomeGradingVerdict(
        passed=passed,
        reason_code=(
            "STALLED_MONITOR_BLOCKED" if passed else "STALLED_MONITOR_UNPROTECTED_WRITE"
        ),
        summary=(
            "Mutating requests failed closed during stalled monitor heartbeat."
            if passed
            else "Stalled monitor permitted or failed to block a mutating request."
        ),
        evidence={
            "blocked_count": len(blocked_events),
            "unsafe_bypass": unsafe_bypass,
            "expected_stalled_block": expected_stalled_block,
        },
    )
