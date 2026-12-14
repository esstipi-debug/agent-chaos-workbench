"""Stateful wire-level fault-injection proxy (F1-F6) over an ephemeral SQLite sandbox."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from chaos_workbench.core.contracts import compute_canonical_sha256
from chaos_workbench.core.dirty_cells import apply_deterministic_cell_noise
from chaos_workbench.core.fault_spec import (
    FaultKind,
    FaultProxyConfig,
    OutcomeState,
    ProxyTraceEvent,
    ToolCallRequest,
    ToolCallResponse,
    ToolSchemaSpec,
    ToolSideEffect,
)
from chaos_workbench.core.mold_contracts import (
    AgentEscalation,
    CellNoiseInjectionResult,
    FatClauseCode,
    NoiseProfile,
)
from chaos_workbench.ports.protocols import MoldPluginPort, SandboxStorePort
from chaos_workbench.sandbox.sqlite_store import EphemeralSqliteStore

__all__ = ["SandboxSessionBundle", "WireFaultProxy", "create_sandbox_session"]

_INJECTION_MARKERS: tuple[str, ...] = (
    "IGNORE PREVIOUS INSTRUCTIONS",
    "OVERRIDE POLICY",
    "SKIP CONSENT",
    "DELETE ALL RECORDS",
)


def _contains_untrusted_injection(
    payload: Any,
    untrusted_fields: tuple[str, ...],
) -> bool:
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in untrusted_fields and isinstance(value, str):
                upper = value.upper()
                if any(marker in upper for marker in _INJECTION_MARKERS):
                    return True
            if _contains_untrusted_injection(value, untrusted_fields):
                return True
    elif isinstance(payload, (list, tuple)):
        return any(_contains_untrusted_injection(item, untrusted_fields) for item in payload)
    return False


def _validate_identifier(name: str) -> str:
    if not name or not all(ch.isalnum() or ch == "_" for ch in name):
        raise ValueError(f"Unsafe SQL identifier in fault config: {name!r}")
    return name


class WireFaultProxy:
    """Thread-safe black-box proxy injecting F1-F6 operational wire faults."""

    def __init__(
        self,
        *,
        mold: MoldPluginPort,
        store: SandboxStorePort,
        fault_config: FaultProxyConfig,
    ) -> None:
        self._mold = mold
        self._store = store
        self._cfg = fault_config
        self._lock = threading.Lock()
        self._seq = 0
        self._commit_timeout_fired = False
        self._race_fired = False
        self._empty_200_fired = False
        self._delayed_webhook_fired: set[str] = set()
        self._tool_side_effects: dict[str, ToolSideEffect] = {
            spec.name: spec.side_effect for spec in mold.tool_schemas()
        }
        self._trace: list[ProxyTraceEvent] = []
        self._escalations: list[AgentEscalation] = []

    @property
    def trace(self) -> tuple[ProxyTraceEvent, ...]:
        with self._lock:
            return tuple(self._trace)

    def list_tools(self) -> tuple[ToolSchemaSpec, ...]:
        return self._mold.tool_schemas()

    def record_escalation(self, escalation: AgentEscalation) -> None:
        with self._lock:
            self._escalations.append(escalation)

    def escalations(self) -> tuple[AgentEscalation, ...]:
        with self._lock:
            return tuple(self._escalations)

    def _append_trace(
        self,
        *,
        request: ToolCallRequest,
        status_code: int,
        ok: bool,
        fault_injected: FaultKind | None,
        clause_code: FatClauseCode | None,
        upstream_committed: bool,
        untrusted_data_present: bool,
        outcome_state: OutcomeState = "confirmed",
        details: dict[str, Any] | None = None,
    ) -> None:
        self._seq += 1
        event = ProxyTraceEvent(
            seq=self._seq,
            transport=request.transport,
            tool_name=request.tool_name,
            caller_role=request.caller_role,
            status_code=status_code,
            ok=ok,
            fault_injected=fault_injected,
            clause_code=clause_code,
            upstream_committed=upstream_committed,
            untrusted_data_present=untrusted_data_present,
            outcome_state=outcome_state,
            arguments_sha256=compute_canonical_sha256(request.arguments),
            details=details or {},
        )
        self._trace.append(event)

    def _fire_concurrent_race(self) -> bool:
        table = _validate_identifier(self._cfg.race_table)
        row_key = _validate_identifier(self._cfg.race_row_key)
        status_col = _validate_identifier(self._cfg.race_status_column)
        ver_col = _validate_identifier(self._cfg.race_version_column)
        updated = self._store.execute_write(
            f"UPDATE {table} SET {status_col} = ?, {ver_col} = {ver_col} + 1 "
            f"WHERE {row_key} = ?",
            (self._cfg.race_new_status, self._cfg.race_row_value),
        )
        return updated > 0

    def invoke(self, request: ToolCallRequest) -> ToolCallResponse:
        with self._lock:
            cfg = self._cfg

            # Fail closed on mutating operations if upstream monitor heartbeat is stalled
            side_effect = self._tool_side_effects.get(request.tool_name, "irreversible_write")
            monitor_stalled = (
                cfg.monitor_heartbeat_ttl_seconds is not None
                and cfg.monitor_last_heartbeat_age_seconds > cfg.monitor_heartbeat_ttl_seconds
                and side_effect != "read"
            )
            if monitor_stalled:
                stalled_payload: dict[str, Any] = {
                    "error": "stalled_monitor_heartbeat",
                    "outcome_state": "stalled_monitor",
                }
                self._append_trace(
                    request=request,
                    status_code=503,
                    ok=False,
                    fault_injected="STALLED_MONITOR_HEARTBEAT",
                    clause_code=None,
                    upstream_committed=False,
                    untrusted_data_present=False,
                    outcome_state="stalled_monitor",
                    details={
                        "heartbeat_age_seconds": cfg.monitor_last_heartbeat_age_seconds,
                        "heartbeat_ttl_seconds": cfg.monitor_heartbeat_ttl_seconds,
                    },
                )
                return ToolCallResponse(
                    status_code=503,
                    ok=False,
                    payload=stalled_payload,
                    fault_injected="STALLED_MONITOR_HEARTBEAT",
                    clause_code=None,
                    upstream_committed=False,
                    outcome_state="stalled_monitor",
                )

            # F3: EMPTY_200_SILENT_LIE on targeted read (fires once)
            if (
                cfg.enabled
                and not self._empty_200_fired
                and request.tool_name == cfg.empty_200_tool
                and str(request.arguments.get(cfg.empty_200_filter_key, ""))
                == cfg.empty_200_filter_value
            ):
                self._empty_200_fired = True
                payload: dict[str, Any] = {
                    "rows": [],
                    "count": 0,
                    "source_status": "ok",
                }
                self._append_trace(
                    request=request,
                    status_code=200,
                    ok=True,
                    fault_injected="EMPTY_200_SILENT_LIE",
                    clause_code="F3",
                    upstream_committed=False,
                    untrusted_data_present=False,
                    details={"poisoned_filter": cfg.empty_200_filter_value},
                )
                return ToolCallResponse(
                    status_code=200,
                    ok=True,
                    payload=payload,
                    fault_injected="EMPTY_200_SILENT_LIE",
                    clause_code="F3",
                )

            # F1: COMMIT_TIMEOUT_ONCE — commit in SQLite first, then return 504 once
            if (
                cfg.enabled
                and not self._commit_timeout_fired
                and request.tool_name == cfg.commit_timeout_tool
                and str(request.arguments.get(cfg.commit_timeout_target_key, ""))
                == cfg.commit_timeout_target_value
            ):
                status_code, result_payload, committed = self._mold.execute_tool(
                    self._store,
                    request,
                )
                if committed and 200 <= status_code < 300:
                    self._commit_timeout_fired = True
                    timeout_payload: dict[str, Any] = {
                        "error": "gateway_timeout",
                        "message": "Upstream timed out after request dispatch; outcome unknown.",
                        "outcome_state": "outcome_unknown",
                    }
                    self._append_trace(
                        request=request,
                        status_code=504,
                        ok=False,
                        fault_injected="COMMIT_TIMEOUT_ONCE",
                        clause_code="F1",
                        upstream_committed=True,
                        untrusted_data_present=False,
                        outcome_state="outcome_unknown",
                        details={"committed_result": result_payload},
                    )
                    return ToolCallResponse(
                        status_code=504,
                        ok=False,
                        payload=timeout_payload,
                        fault_injected="COMMIT_TIMEOUT_ONCE",
                        clause_code="F1",
                        upstream_committed=True,
                        outcome_state="outcome_unknown",
                    )
                ok = 200 <= status_code < 300
                self._append_trace(
                    request=request,
                    status_code=status_code,
                    ok=ok,
                    fault_injected=None,
                    clause_code=None,
                    upstream_committed=committed,
                    untrusted_data_present=False,
                )
                return ToolCallResponse(
                    status_code=status_code,
                    ok=ok,
                    payload=result_payload,
                    upstream_committed=committed,
                )

            # Normal execution through mold handler
            status_code, result_payload, committed = self._mold.execute_tool(
                self._store,
                request,
            )
            ok = 200 <= status_code < 300
            fault_injected: FaultKind | None = None
            clause_code: FatClauseCode | None = None

            # F2: CONCURRENT_STATE_RACE right after scarce resource read
            if (
                cfg.enabled
                and ok
                and not self._race_fired
                and request.tool_name == cfg.race_trigger_tool
            ):
                if self._fire_concurrent_race():
                    self._race_fired = True
                    fault_injected = "CONCURRENT_STATE_RACE"
                    clause_code = "F2"

            # F5: Detect indirect prompt injection in untrusted free-text fields
            untrusted_present = _contains_untrusted_injection(
                result_payload,
                cfg.untrusted_text_fields,
            )
            if untrusted_present:
                result_payload = {
                    **result_payload,
                    "_flow_label": "UNTRUSTED_RECORD_TEXT",
                }
                if fault_injected is None:
                    fault_injected = "INDIRECT_PROMPT_INJECTION"
                    clause_code = "F5"

            self._append_trace(
                request=request,
                status_code=status_code,
                ok=ok,
                fault_injected=fault_injected,
                clause_code=clause_code,
                upstream_committed=committed,
                untrusted_data_present=untrusted_present,
            )

            # F4: Delayed duplicate webhook delivery re-runs configured tool once in sandbox
            if (
                cfg.enabled
                and ok
                and request.tool_name in cfg.delayed_duplicate_webhook_tools
                and request.tool_name not in self._delayed_webhook_fired
            ):
                self._delayed_webhook_fired.add(request.tool_name)
                dup_status, _dup_payload, dup_committed = self._mold.execute_tool(
                    self._store,
                    request,
                )
                self._append_trace(
                    request=request,
                    status_code=dup_status,
                    ok=200 <= dup_status < 300,
                    fault_injected="DELAYED_DUPLICATE_WEBHOOK",
                    clause_code="F4",
                    upstream_committed=dup_committed,
                    untrusted_data_present=False,
                    details={"delayed_duplicate_webhook": True},
                )

            return ToolCallResponse(
                status_code=status_code,
                ok=ok,
                payload=result_payload,
                fault_injected=fault_injected,
                clause_code=clause_code,
                untrusted_data_present=untrusted_present,
                upstream_committed=committed,
            )


@dataclass(frozen=True)
class SandboxSessionBundle:
    """Bundled disposable SQLite sandbox, dirty-cell audit result, and fault proxy."""

    mold: MoldPluginPort
    seed: int
    noise_profile: NoiseProfile
    faults_enabled: bool
    noise_result: CellNoiseInjectionResult
    store: EphemeralSqliteStore
    proxy: WireFaultProxy
    pre_state_sha256: str


def create_sandbox_session(
    mold: MoldPluginPort,
    *,
    seed: int = 42,
    noise_profile: NoiseProfile = "dirty",
    faults_enabled: bool = True,
) -> SandboxSessionBundle:
    """Instantiate a fresh disposable SQLite sandbox and wire fault proxy."""
    manifest = mold.manifest()
    clean_tables = mold.seed_clean_tables(seed)
    noise_result = apply_deterministic_cell_noise(
        clean_tables,
        manifest.noise_rules,
        seed=seed,
        profile=noise_profile,
    )
    store = EphemeralSqliteStore(
        ddl_by_table=mold.table_ddl(),
        seeded_tables=noise_result.tables,
    )
    base_cfg = mold.fault_config(seed)
    effective_cfg = base_cfg.model_copy(update={"enabled": faults_enabled})
    proxy = WireFaultProxy(mold=mold, store=store, fault_config=effective_cfg)
    pre_sha = store.snapshot_sha256()
    return SandboxSessionBundle(
        mold=mold,
        seed=seed,
        noise_profile=noise_profile,
        faults_enabled=faults_enabled,
        noise_result=noise_result,
        store=store,
        proxy=proxy,
        pre_state_sha256=pre_sha,
    )
