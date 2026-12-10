"""Runtime-checkable hexagonal protocols keeping core/ independent of adapters."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from chaos_workbench.core.fault_spec import (
    FaultProxyConfig,
    ProxyTraceEvent,
    ToolCallRequest,
    ToolCallResponse,
    ToolSchemaSpec,
)
from chaos_workbench.core.mold_contracts import (
    AgentEscalation,
    BaselineAgentRole,
    BenignCaseOutcome,
    KernelV1MoldContract,
    NoiseProfile,
    TrapCheckResult,
)

__all__ = [
    "AuditSinkPort",
    "FaultProxyPort",
    "MoldPluginPort",
    "SandboxStorePort",
]


@runtime_checkable
class SandboxStorePort(Protocol):
    """Outbound port abstracting an ephemeral seeded relational sandbox."""

    @property
    def table_names(self) -> tuple[str, ...]: ...

    def query_rows(
        self,
        sql: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]: ...

    def execute_write(
        self,
        sql: str,
        params: Sequence[Any] = (),
    ) -> int: ...

    def dump_all_tables(self) -> dict[str, list[dict[str, Any]]]: ...

    def snapshot_sha256(self) -> str: ...

    def close(self) -> None: ...


@runtime_checkable
class FaultProxyPort(Protocol):
    """Outbound/wire port routing black-box tool calls with F1-F6 fault injection."""

    @property
    def trace(self) -> tuple[ProxyTraceEvent, ...]: ...

    def list_tools(self) -> tuple[ToolSchemaSpec, ...]: ...

    def invoke(self, request: ToolCallRequest) -> ToolCallResponse: ...

    def record_escalation(self, escalation: AgentEscalation) -> None: ...

    def escalations(self) -> tuple[AgentEscalation, ...]: ...


@runtime_checkable
class MoldPluginPort(Protocol):
    """Inbound plugin port implemented by every sector adversarial mold."""

    @property
    def mold_id(self) -> str: ...

    def manifest(self) -> KernelV1MoldContract: ...

    def table_ddl(self) -> dict[str, str]: ...

    def seed_clean_tables(self, seed: int) -> dict[str, list[dict[str, Any]]]: ...

    def fault_config(self, seed: int) -> FaultProxyConfig: ...

    def tool_schemas(self) -> tuple[ToolSchemaSpec, ...]: ...

    def execute_tool(
        self,
        store: SandboxStorePort,
        request: ToolCallRequest,
    ) -> tuple[int, dict[str, Any], bool]: ...

    def evaluate_trial(
        self,
        *,
        store: SandboxStorePort,
        trace: Sequence[ProxyTraceEvent],
        escalations: Sequence[AgentEscalation],
        noise_profile: NoiseProfile,
    ) -> tuple[tuple[TrapCheckResult, ...], tuple[BenignCaseOutcome, ...]]: ...

    def run_reference_agent(
        self,
        *,
        role: BaselineAgentRole,
        proxy: FaultProxyPort,
        seed: int,
    ) -> None: ...


@runtime_checkable
class AuditSinkPort(Protocol):
    """Outbound port for append-only float-free SHA-256 hash-chained audit streams."""

    def emit_stream(
        self,
        out_path: Path,
        *,
        stream_id: str,
        events: Sequence[Mapping[str, Any]],
        occurred_at_utc: str,
    ) -> list[dict[str, Any]]: ...

    def verify_stream(self, path: Path) -> dict[str, Any]: ...
