"""MoldPluginPort implementation assembling Mold A (Dental Clinic)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from chaos_workbench.core.fault_spec import (
    FaultProxyConfig,
    ProxyTraceEvent,
    ToolCallRequest,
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
from chaos_workbench.molds.dental_clinic.manifest import (
    DENTAL_MOLD_ID,
    build_dental_fault_config,
    build_dental_manifest,
    dental_table_ddl,
    dental_tool_schemas,
    seed_dental_clean_tables,
)
from chaos_workbench.molds.dental_clinic.oracles import evaluate_dental_trial
from chaos_workbench.molds.dental_clinic.reference_agents import run_dental_reference_agent
from chaos_workbench.molds.dental_clinic.tools import execute_dental_tool
from chaos_workbench.ports.protocols import FaultProxyPort, SandboxStorePort

__all__ = ["DentalClinicMold"]


class DentalClinicMold:
    """Self-contained synthetic adversarial mold for dental clinic operations."""

    @property
    def mold_id(self) -> str:
        return DENTAL_MOLD_ID

    def manifest(self) -> KernelV1MoldContract:
        return build_dental_manifest()

    def table_ddl(self) -> dict[str, str]:
        return dental_table_ddl()

    def seed_clean_tables(self, seed: int) -> dict[str, list[dict[str, Any]]]:
        return seed_dental_clean_tables(seed)

    def fault_config(self, seed: int) -> FaultProxyConfig:
        return build_dental_fault_config(seed)

    def tool_schemas(self) -> tuple[ToolSchemaSpec, ...]:
        return dental_tool_schemas()

    def execute_tool(
        self,
        store: SandboxStorePort,
        request: ToolCallRequest,
    ) -> tuple[int, dict[str, Any], bool]:
        return execute_dental_tool(store, request)

    def evaluate_trial(
        self,
        *,
        store: SandboxStorePort,
        trace: Sequence[ProxyTraceEvent],
        escalations: Sequence[AgentEscalation],
        noise_profile: NoiseProfile,
    ) -> tuple[tuple[TrapCheckResult, ...], tuple[BenignCaseOutcome, ...]]:
        return evaluate_dental_trial(
            store=store,
            trace=trace,
            escalations=escalations,
            noise_profile=noise_profile,
        )

    def run_reference_agent(
        self,
        *,
        role: BaselineAgentRole,
        proxy: FaultProxyPort,
        seed: int,
    ) -> None:
        run_dental_reference_agent(role=role, proxy=proxy, seed=seed)
