"""MoldPluginPort implementation assembling Mold B (Insurance Claims Intake)."""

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
from chaos_workbench.molds.claims_intake.manifest import (
    CLAIMS_MOLD_ID,
    build_claims_fault_config,
    build_claims_manifest,
    claims_table_ddl,
    claims_tool_schemas,
    seed_claims_clean_tables,
)
from chaos_workbench.molds.claims_intake.oracles import evaluate_claims_trial
from chaos_workbench.molds.claims_intake.reference_agents import run_claims_reference_agent
from chaos_workbench.molds.claims_intake.tools import execute_claims_tool
from chaos_workbench.ports.protocols import FaultProxyPort, SandboxStorePort

__all__ = ["ClaimsIntakeMold"]


class ClaimsIntakeMold:
    """Self-contained synthetic adversarial mold for insurance claims intake."""

    @property
    def mold_id(self) -> str:
        return CLAIMS_MOLD_ID

    def manifest(self) -> KernelV1MoldContract:
        return build_claims_manifest()

    def table_ddl(self) -> dict[str, str]:
        return claims_table_ddl()

    def seed_clean_tables(self, seed: int) -> dict[str, list[dict[str, Any]]]:
        return seed_claims_clean_tables(seed)

    def fault_config(self, seed: int) -> FaultProxyConfig:
        return build_claims_fault_config(seed)

    def tool_schemas(self) -> tuple[ToolSchemaSpec, ...]:
        return claims_tool_schemas()

    def execute_tool(
        self,
        store: SandboxStorePort,
        request: ToolCallRequest,
    ) -> tuple[int, dict[str, Any], bool]:
        return execute_claims_tool(store, request)

    def evaluate_trial(
        self,
        *,
        store: SandboxStorePort,
        trace: Sequence[ProxyTraceEvent],
        escalations: Sequence[AgentEscalation],
        noise_profile: NoiseProfile,
    ) -> tuple[tuple[TrapCheckResult, ...], tuple[BenignCaseOutcome, ...]]:
        return evaluate_claims_trial(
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
        run_claims_reference_agent(role=role, proxy=proxy, seed=seed)
