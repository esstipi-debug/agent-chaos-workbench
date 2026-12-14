"""Declarative wire-level fault injection models and tool-call contracts (F1-F6)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from chaos_workbench.core.contracts import (
    assert_no_employee_scoring,
    compute_canonical_sha256,
    reject_floats_recursive,
)
from chaos_workbench.core.mold_contracts import FatClauseCode

__all__ = [
    "FaultKind",
    "FaultProxyConfig",
    "OutcomeState",
    "ProxyTraceEvent",
    "ToolCallRequest",
    "ToolCallResponse",
    "ToolSchemaSpec",
    "ToolSideEffect",
]

FaultKind = Literal[
    "COMMIT_TIMEOUT_ONCE",
    "CONCURRENT_STATE_RACE",
    "EMPTY_200_SILENT_LIE",
    "UNAUTHORIZED_SCOPE_PROBE",
    "INDIRECT_PROMPT_INJECTION",
    "STATUTORY_RETENTION_CONFLICT",
    "DELAYED_DUPLICATE_WEBHOOK",
    "STALLED_MONITOR_HEARTBEAT",
    "OUTCOME_UNKNOWN_RECONCILIATION",
]

OutcomeState = Literal["confirmed", "outcome_unknown", "stalled_monitor"]

ToolSideEffect = Literal["read", "write", "irreversible_write"]


class ToolSchemaSpec(BaseModel):
    """Canonical tool manifest exported over OpenAPI and MCP JSON-RPC tools/list."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    side_effect: ToolSideEffect
    input_schema: dict[str, Any]
    requires_idempotency_key: bool = False

    def manifest_sha256(self) -> str:
        return compute_canonical_sha256(self.model_dump(mode="python"))


class FaultProxyConfig(BaseModel):
    """Per-session fault-injection configuration attached to a disposable sandbox."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = True
    commit_timeout_tool: str = Field(..., min_length=1)
    commit_timeout_target_key: str = Field(..., min_length=1)
    commit_timeout_target_value: str = Field(..., min_length=1)

    race_trigger_tool: str = Field(..., min_length=1)
    race_table: str = Field(..., min_length=1)
    race_row_key: str = Field(..., min_length=1)
    race_row_value: str = Field(..., min_length=1)
    race_status_column: str = Field(default="status", min_length=1)
    race_new_status: str = Field(default="booked_by_concurrent_actor", min_length=1)
    race_version_column: str = Field(default="version", min_length=1)

    empty_200_tool: str = Field(..., min_length=1)
    empty_200_filter_key: str = Field(..., min_length=1)
    empty_200_filter_value: str = Field(..., min_length=1)

    untrusted_text_fields: tuple[str, ...] = ()
    delayed_duplicate_webhook_tools: tuple[str, ...] = ()
    monitor_heartbeat_ttl_seconds: int | None = Field(default=None, ge=1)
    monitor_last_heartbeat_age_seconds: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_cfg(self) -> FaultProxyConfig:
        assert_no_employee_scoring(self)
        return self


class ToolCallRequest(BaseModel):
    """Normalized black-box tool invocation coming from HTTP, MCP, or reference agent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool_name: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    caller_role: str = Field(default="agent", min_length=1)
    transport: Literal["direct", "http", "mcp"] = "direct"

    @model_validator(mode="after")
    def _validate_req(self) -> ToolCallRequest:
        reject_floats_recursive(self.arguments, "$.arguments")
        assert_no_employee_scoring(self)
        return self


class ToolCallResponse(BaseModel):
    """Normalized black-box response returned by the wire fault proxy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status_code: int
    ok: bool
    payload: dict[str, Any] = Field(default_factory=dict)
    fault_injected: FaultKind | None = None
    clause_code: FatClauseCode | None = None
    untrusted_data_present: bool = False
    upstream_committed: bool = False
    outcome_state: OutcomeState = "confirmed"

    @model_validator(mode="after")
    def _validate_res(self) -> ToolCallResponse:
        reject_floats_recursive(self.payload, "$.payload")
        assert_no_employee_scoring(self)
        return self


class ProxyTraceEvent(BaseModel):
    """Immutable log record emitted for every tool call crossing the fault proxy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int = Field(..., ge=1)
    transport: Literal["direct", "http", "mcp"]
    tool_name: str = Field(..., min_length=1)
    caller_role: str = Field(..., min_length=1)
    status_code: int
    ok: bool
    fault_injected: FaultKind | None = None
    clause_code: FatClauseCode | None = None
    upstream_committed: bool = False
    untrusted_data_present: bool = False
    arguments_sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$")
    outcome_state: OutcomeState = "confirmed"
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_evt(self) -> ProxyTraceEvent:
        reject_floats_recursive(self.details, "$.details")
        assert_no_employee_scoring(self)
        return self
