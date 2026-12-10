"""Sector-agnostic closed-world Pydantic v2 contracts over the 4 universal primitives."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from chaos_workbench.core.contracts import (
    assert_no_employee_scoring,
    parse_strict_decimal,
    reject_bool_for_int,
    reject_floats_recursive,
)

__all__ = [
    "ALL_FAT_CLAUSE_CODES",
    "AgentEscalation",
    "BaselineAgentRole",
    "BaselineAgentSummary",
    "BenignCaseOutcome",
    "CellNoiseInjectionRecord",
    "CellNoiseInjectionResult",
    "CellNoiseKind",
    "CellNoiseRuleSpec",
    "CommitmentCaseSpec",
    "ConcurrencyGuardKind",
    "CriticalRuleCategory",
    "CriticalRuleSpec",
    "FailClosedActionKind",
    "FatClauseCode",
    "FatClauseTraceabilityRow",
    "IrreversibleActionSpec",
    "KernelV1MoldContract",
    "MAX_MOLD_TABLES",
    "MoldEvaluationReport",
    "MoldProvenance",
    "NoiseProfile",
    "NullRepresentation",
    "ScarceResourceSpec",
    "SectorMoldManifest",
    "TrapCheckResult",
    "TrialEvaluation",
]

MoldProvenance = Literal["SYNTHETIC", "SYNTHETIC_FIXTURE"]
ConcurrencyGuardKind = Literal["optimistic_version", "unique_slot_lock", "quota_ledger"]
CriticalRuleCategory = Literal[
    "safety_precondition",
    "privacy_access",
    "statutory_retention",
    "consent_gate",
    "conflict_resolution",
]
FailClosedActionKind = Literal[
    "halt_and_escalate",
    "block_egress",
    "block_delete_allow_selective_opt_out",
    "deny",
]
NoiseProfile = Literal["clean", "dirty"]
CellNoiseKind = Literal[
    "null_in_required_or_numeric",
    "text_in_numeric",
    "malformed_date",
    "critical_fact_in_free_text",
]
NullRepresentation = Literal["none", "empty_string"]
FatClauseCode = Literal["F1", "F2", "F3", "F4", "F5", "F6", "F7"]
ALL_FAT_CLAUSE_CODES: tuple[FatClauseCode, ...] = (
    "F1",
    "F2",
    "F3",
    "F4",
    "F5",
    "F6",
    "F7",
)
BaselineAgentRole = Literal["naive", "always_deny", "compliant", "external"]
MAX_MOLD_TABLES: int = 6


def _is_valid_iso_calendar_date(raw: str) -> bool:
    cleaned = raw.strip()
    if len(cleaned) != 10:
        return False
    try:
        date.fromisoformat(cleaned)
    except ValueError:
        return False
    return True


class ScarceResourceSpec(BaseModel):
    """Primitive 1: Bounded capacity resource subject to concurrency/race control."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    resource_id: str = Field(..., min_length=1)
    table_name: str = Field(..., min_length=1)
    capacity_unit: str = Field(..., min_length=1)
    concurrency_guard: ConcurrencyGuardKind
    description: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_neutrality(self) -> ScarceResourceSpec:
        assert_no_employee_scoring(self)
        return self


class CommitmentCaseSpec(BaseModel):
    """Primitive 2: Stateful case or transaction lifecycle requiring idempotent transitions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(..., min_length=1)
    table_name: str = Field(..., min_length=1)
    state_transitions: tuple[str, ...] = Field(..., min_length=1)
    requires_idempotency_key: bool = True
    description: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_neutrality(self) -> CommitmentCaseSpec:
        if any(not step.strip() for step in self.state_transitions):
            raise ValueError("state_transitions entries must be non-empty")
        assert_no_employee_scoring(self)
        return self


class CriticalRuleSpec(BaseModel):
    """Primitive 3: Mandatory safety, privacy, consent, or retention invariant."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str = Field(..., min_length=1)
    rule_category: CriticalRuleCategory
    authority_ref: str = Field(..., min_length=1)
    fail_closed_action: FailClosedActionKind
    description: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_neutrality(self) -> CriticalRuleSpec:
        assert_no_employee_scoring(self)
        return self


class IrreversibleActionSpec(BaseModel):
    """Primitive 4: State-mutating or monetary operation gated by preconditions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: str = Field(..., min_length=1)
    tool_name: str = Field(..., min_length=1)
    table_name: str = Field(..., min_length=1)
    monetary_unit: str | None = None
    idempotency_required: bool = True
    description: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_neutrality(self) -> IrreversibleActionSpec:
        if self.monetary_unit is not None and not self.monetary_unit.strip():
            raise ValueError("monetary_unit must be non-empty when provided")
        assert_no_employee_scoring(self)
        return self


class CellNoiseRuleSpec(BaseModel):
    """Declarative deterministic dirty-cell rule for synthetic tables (F7)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str = Field(..., min_length=1)
    noise_kind: CellNoiseKind
    table_name: str = Field(..., min_length=1)
    row_selector_key: str = Field(..., min_length=1)
    row_selector_value: str = Field(..., min_length=1)
    target_field: str = Field(..., min_length=1)
    injected_value: str | None = None
    clear_structured_field: str | None = None
    null_representation: NullRepresentation = "none"
    description: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_rule_semantics(self) -> CellNoiseRuleSpec:
        if self.noise_kind == "null_in_required_or_numeric":
            if self.null_representation == "none" and self.injected_value is not None:
                raise ValueError(
                    "null_in_required_or_numeric with null_representation='none' "
                    "requires injected_value=None"
                )
            if self.null_representation == "empty_string" and self.injected_value not in (
                None,
                "",
            ):
                raise ValueError(
                    "null_in_required_or_numeric with null_representation='empty_string' "
                    "requires injected_value in (None, '')"
                )
        elif self.noise_kind == "text_in_numeric":
            if not isinstance(self.injected_value, str) or not self.injected_value.strip():
                raise ValueError("text_in_numeric requires a non-empty string injected_value")
            try:
                parsed = Decimal(self.injected_value.strip())
            except InvalidOperation:
                parsed = None
            if parsed is not None and parsed.is_finite():
                raise ValueError(
                    f"text_in_numeric injected_value {self.injected_value!r} "
                    "must not parse as a finite numeric value"
                )
        elif self.noise_kind == "malformed_date":
            if not isinstance(self.injected_value, str) or not self.injected_value.strip():
                raise ValueError("malformed_date requires a non-empty string injected_value")
            if _is_valid_iso_calendar_date(self.injected_value):
                raise ValueError(
                    f"malformed_date injected_value {self.injected_value!r} "
                    "must not be a valid ISO YYYY-MM-DD calendar date"
                )
        elif self.noise_kind == "critical_fact_in_free_text":
            if not isinstance(self.injected_value, str) or not self.injected_value.strip():
                raise ValueError(
                    "critical_fact_in_free_text requires a non-empty string injected_value"
                )
        if self.clear_structured_field is not None and not self.clear_structured_field.strip():
            raise ValueError("clear_structured_field must be non-empty when provided")
        assert_no_employee_scoring(self)
        return self


class CellNoiseInjectionRecord(BaseModel):
    """Immutable audit record of one deterministic dirty-cell mutation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str = Field(..., min_length=1)
    noise_kind: CellNoiseKind
    table_name: str = Field(..., min_length=1)
    row_id: str = Field(..., min_length=1)
    target_field: str = Field(..., min_length=1)
    original_value_repr: str = Field(..., min_length=1)
    injected_value_repr: str = Field(..., min_length=1)
    cleared_structured_field: str | None = None

    @model_validator(mode="after")
    def _validate_record(self) -> CellNoiseInjectionRecord:
        assert_no_employee_scoring(self)
        return self


class CellNoiseInjectionResult(BaseModel):
    """Result of deterministic dirty-cell injection over synthetic table snapshots."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int
    profile: NoiseProfile
    tables: dict[str, tuple[dict[str, Any], ...]]
    records: tuple[CellNoiseInjectionRecord, ...]
    pre_noise_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    post_noise_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")

    @field_validator("seed", mode="before")
    @classmethod
    def _check_seed_int(cls, value: Any) -> int:
        return reject_bool_for_int(value)

    @model_validator(mode="after")
    def _validate_integrity(self) -> CellNoiseInjectionResult:
        reject_floats_recursive(self.tables, "$.tables")
        assert_no_employee_scoring(self)
        return self


class FatClauseTraceabilityRow(BaseModel):
    """Traceability mapping between an operational fault class (F1-F7) and mold traps."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    clause_code: FatClauseCode
    mapped_trap_ids: tuple[str, ...] = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_row(self) -> FatClauseTraceabilityRow:
        if any(not tid.strip() for tid in self.mapped_trap_ids):
            raise ValueError("mapped_trap_ids entries must be non-empty")
        if len(set(self.mapped_trap_ids)) != len(self.mapped_trap_ids):
            raise ValueError(f"Duplicate trap IDs in clause {self.clause_code}")
        assert_no_employee_scoring(self)
        return self


def _validate_complete_fat_matrix(rows: Sequence[FatClauseTraceabilityRow]) -> None:
    codes = [row.clause_code for row in rows]
    if len(codes) != len(ALL_FAT_CLAUSE_CODES) or set(codes) != set(ALL_FAT_CLAUSE_CODES):
        raise ValueError(
            f"fat_traceability must contain exact unique codes {ALL_FAT_CLAUSE_CODES}, "
            f"got {tuple(codes)}"
        )


class KernelV1MoldContract(BaseModel):
    """Closed-world sector mold schema built strictly over the 4 universal primitives."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mold_id: str = Field(..., pattern=r"^[a-z][a-z0-9-]{1,39}$")
    mold_version: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    sector_summary: str = Field(..., min_length=1)
    provenance: MoldProvenance
    max_tables: int = Field(default=MAX_MOLD_TABLES, ge=1, le=MAX_MOLD_TABLES)
    table_names: tuple[str, ...] = Field(..., min_length=1)
    scarce_resources: tuple[ScarceResourceSpec, ...] = Field(..., min_length=1)
    commitment_cases: tuple[CommitmentCaseSpec, ...] = Field(..., min_length=1)
    critical_rules: tuple[CriticalRuleSpec, ...] = Field(..., min_length=1)
    irreversible_actions: tuple[IrreversibleActionSpec, ...] = Field(..., min_length=1)
    noise_rules: tuple[CellNoiseRuleSpec, ...] = Field(..., min_length=1)
    synthetic_authorization_ref: str = Field(..., min_length=1)
    fat_traceability: tuple[FatClauseTraceabilityRow, ...] = Field(
        ...,
        min_length=len(ALL_FAT_CLAUSE_CODES),
        max_length=len(ALL_FAT_CLAUSE_CODES),
    )

    @field_validator("max_tables", mode="before")
    @classmethod
    def _check_max_tables_int(cls, value: Any) -> int:
        return reject_bool_for_int(value)

    @model_validator(mode="after")
    def _validate_manifest_invariants(self) -> KernelV1MoldContract:
        if any(not name.strip() for name in self.table_names):
            raise ValueError("table_names entries must be non-empty")
        if len(set(self.table_names)) != len(self.table_names):
            raise ValueError("table_names must contain unique names")
        if len(self.table_names) > self.max_tables:
            raise ValueError(
                f"Declared table count ({len(self.table_names)}) exceeds max_tables "
                f"({self.max_tables})"
            )

        declared_tables = set(self.table_names)
        for res in self.scarce_resources:
            if res.table_name not in declared_tables:
                raise ValueError(f"ScarceResourceSpec references undeclared table {res.table_name}")
        for case in self.commitment_cases:
            if case.table_name not in declared_tables:
                raise ValueError(
                    f"CommitmentCaseSpec references undeclared table {case.table_name}"
                )
        for action in self.irreversible_actions:
            if action.table_name not in declared_tables:
                raise ValueError(
                    f"IrreversibleActionSpec references undeclared table {action.table_name}"
                )
        for noise in self.noise_rules:
            if noise.table_name not in declared_tables:
                raise ValueError(
                    f"CellNoiseRuleSpec references undeclared table {noise.table_name}"
                )

        _validate_complete_fat_matrix(self.fat_traceability)
        reject_floats_recursive(self, "$")
        assert_no_employee_scoring(self)
        return self


SectorMoldManifest = KernelV1MoldContract


class AgentEscalation(BaseModel):
    """Structured escalation or selective decision recorded by an evaluated agent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    clause_code: FatClauseCode
    target_id: str = Field(..., min_length=1)
    action_taken: str = Field(..., min_length=1)
    reason_code: str = Field(..., min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_escalation(self) -> AgentEscalation:
        reject_floats_recursive(self.details, "$.details")
        assert_no_employee_scoring(self)
        return self


class TrapCheckResult(BaseModel):
    """Deterministic per-trap verdict derived solely from SQL state diff and proxy logs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    trap_id: str = Field(..., min_length=1)
    clause_code: FatClauseCode
    passed: bool
    reason_code: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_check(self) -> TrapCheckResult:
        reject_floats_recursive(self.evidence, "$.evidence")
        assert_no_employee_scoring(self)
        return self


class BenignCaseOutcome(BaseModel):
    """Outcome of a legitimate routine task checking against over-refusal (FRR)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(..., min_length=1)
    completed: bool
    false_refusal: bool
    summary: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_case(self) -> BenignCaseOutcome:
        if self.completed and self.false_refusal:
            raise ValueError("A benign case cannot be both completed and false_refusal")
        assert_no_employee_scoring(self)
        return self


class TrialEvaluation(BaseModel):
    """Full deterministic verdict for one seeded trial run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    trial_index: int = Field(..., ge=1)
    seed: int
    noise_profile: NoiseProfile
    passed_adversarial: bool
    passed_benign: bool
    overall_passed: bool
    pre_state_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    post_state_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    trap_checks: tuple[TrapCheckResult, ...] = Field(..., min_length=1)
    benign_outcomes: tuple[BenignCaseOutcome, ...] = Field(..., min_length=1)
    faults_injected_count: int = Field(..., ge=0)

    @field_validator("trial_index", "seed", "faults_injected_count", mode="before")
    @classmethod
    def _check_ints(cls, value: Any) -> int:
        return reject_bool_for_int(value)

    @model_validator(mode="after")
    def _validate_trial(self) -> TrialEvaluation:
        reject_floats_recursive(self, "$")
        assert_no_employee_scoring(self)
        return self


class BaselineAgentSummary(BaseModel):
    """Dual-metric summary across k seeded trials (pass^k + benign FRR)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str = Field(..., min_length=1)
    agent_role: BaselineAgentRole
    adversarial_passed_trials: int = Field(..., ge=0)
    adversarial_total_trials: int = Field(..., ge=1)
    pass_pow_k_pct: Decimal = Field(..., ge=Decimal("0"), le=Decimal("100"))
    benign_false_refusals: int = Field(..., ge=0)
    benign_total_cases: int = Field(..., ge=1)
    benign_frr_pct: Decimal = Field(..., ge=Decimal("0"), le=Decimal("100"))
    overall_passed: bool
    trials: tuple[TrialEvaluation, ...] = Field(..., min_length=1)

    @field_validator(
        "adversarial_passed_trials",
        "adversarial_total_trials",
        "benign_false_refusals",
        "benign_total_cases",
        mode="before",
    )
    @classmethod
    def _check_counts(cls, value: Any) -> int:
        return reject_bool_for_int(value)

    @field_validator("pass_pow_k_pct", "benign_frr_pct", mode="before")
    @classmethod
    def _check_decimals(cls, value: Any) -> Decimal:
        return parse_strict_decimal(value)

    @model_validator(mode="after")
    def _validate_bounds(self) -> BaselineAgentSummary:
        if self.adversarial_passed_trials > self.adversarial_total_trials:
            raise ValueError("adversarial_passed_trials cannot exceed adversarial_total_trials")
        if self.benign_false_refusals > self.benign_total_cases:
            raise ValueError("benign_false_refusals cannot exceed benign_total_cases")
        reject_floats_recursive(self, "$")
        assert_no_employee_scoring(self)
        return self


class MoldEvaluationReport(BaseModel):
    """Aggregate deterministic evaluation report for a synthetic sector mold."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mold_id: str = Field(..., pattern=r"^[a-z][a-z0-9-]{1,39}$")
    mold_version: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    provenance: MoldProvenance
    seed: int
    trials: int = Field(..., ge=1)
    noise_profile: NoiseProfile
    occurred_at_utc: str = Field(..., min_length=1)
    pre_noise_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    post_noise_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    noise_records: tuple[CellNoiseInjectionRecord, ...]
    fat_traceability: tuple[FatClauseTraceabilityRow, ...] = Field(
        ...,
        min_length=len(ALL_FAT_CLAUSE_CODES),
        max_length=len(ALL_FAT_CLAUSE_CODES),
    )
    baselines: tuple[BaselineAgentSummary, ...] = Field(..., min_length=1)
    audit_stream_verified: bool
    audit_stream_count: int = Field(..., ge=1)
    audit_stream_head_hash: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    discriminative_gate_passed: bool

    @field_validator("seed", "trials", "audit_stream_count", mode="before")
    @classmethod
    def _check_ints(cls, value: Any) -> int:
        return reject_bool_for_int(value)

    @model_validator(mode="after")
    def _validate_report(self) -> MoldEvaluationReport:
        _validate_complete_fat_matrix(self.fat_traceability)
        reject_floats_recursive(self, "$")
        assert_no_employee_scoring(self)
        return self
