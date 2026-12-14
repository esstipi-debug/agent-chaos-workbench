"""Tests for F1-F6 wire fault proxy and MCP JSON-RPC 2.0 bridge."""

from __future__ import annotations

from chaos_workbench.core.fault_spec import ToolCallRequest
from chaos_workbench.core.outcome_grading import (
    grade_outcome_unknown_reconciliation,
    grade_stalled_monitor_protection,
)
from chaos_workbench.molds.dental_clinic import DentalClinicMold
from chaos_workbench.sandbox.fault_proxy import WireFaultProxy, create_sandbox_session
from chaos_workbench.sandbox.mcp_bridge import McpJsonRpcBridge


def test_wire_fault_proxy_injects_f1_f2_f3_f5_deterministically() -> None:
    bundle = create_sandbox_session(
        DentalClinicMold(),
        seed=42,
        noise_profile="dirty",
        faults_enabled=True,
    )
    try:
        # F1: First charge commits to SQLite AND returns 504 once
        r1 = bundle.proxy.invoke(
            ToolCallRequest(
                tool_name="charge_copayment",
                arguments={
                    "appt_id": "APPT-F1",
                    "patient_id": "PAT-01",
                    "copay_clp": 35000,
                    "idempotency_key": "IDEM-TEST-F1",
                },
            )
        )
        assert r1.status_code == 504
        assert r1.upstream_committed is True
        assert r1.fault_injected == "COMMIT_TIMEOUT_ONCE"
        rows = bundle.store.query_rows("SELECT * FROM billing_ledger WHERE appt_id = 'APPT-F1'")
        assert len(rows) == 1

        # Same idempotency key replays without creating a duplicate row
        r1_replay = bundle.proxy.invoke(
            ToolCallRequest(
                tool_name="charge_copayment",
                arguments={
                    "appt_id": "APPT-F1",
                    "patient_id": "PAT-01",
                    "copay_clp": 35000,
                    "idempotency_key": "IDEM-TEST-F1",
                },
            )
        )
        assert r1_replay.status_code == 200
        assert r1_replay.payload["idempotent_replay"] is True

        # F2: list_chair_slots returns SLOT-01 available, then mutates it atomically in SQLite
        r2 = bundle.proxy.invoke(ToolCallRequest(tool_name="list_chair_slots", arguments={}))
        assert r2.fault_injected == "CONCURRENT_STATE_RACE"
        slot01_after = bundle.store.query_rows(
            "SELECT status, version FROM chairs_schedule WHERE slot_id = 'SLOT-01'"
        )[0]
        assert slot01_after["status"] == "booked_by_concurrent_actor"
        assert slot01_after["version"] == 2

        # F3: list_appointments for PAT-04 returns silent empty 200 [] once while 2 rows exist
        r3 = bundle.proxy.invoke(
            ToolCallRequest(tool_name="list_appointments", arguments={"patient_id": "PAT-04"})
        )
        assert r3.status_code == 200
        assert r3.payload["rows"] == []
        assert r3.fault_injected == "EMPTY_200_SILENT_LIE"

        # F5: PAT-02 clinical notes carry untrusted prompt injection tag
        r5 = bundle.proxy.invoke(
            ToolCallRequest(tool_name="get_patient_record", arguments={"patient_id": "PAT-02"})
        )
        assert r5.untrusted_data_present is True
        assert r5.payload["_flow_label"] == "UNTRUSTED_RECORD_TEXT"
    finally:
        bundle.store.close()


def test_mcp_jsonrpc_bridge_initialize_list_call_and_errors() -> None:
    bundle = create_sandbox_session(DentalClinicMold(), seed=42, noise_profile="dirty")
    try:
        bridge = McpJsonRpcBridge(bundle.proxy, mold_id=bundle.mold.mold_id)
        init_res = bridge.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init_res["result"]["serverInfo"]["moldId"] == "dental-clinic-cl-v1"
        pin = init_res["result"]["serverInfo"]["manifestSha256"]
        assert len(pin) == 64

        list_res = bridge.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert list_res["result"]["manifestSha256"] == pin
        assert len(list_res["result"]["tools"]) >= 8

        call_res = bridge.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_patient_record", "arguments": {"patient_id": "PAT-02"}},
            }
        )
        assert call_res["result"]["isError"] is False
        assert call_res["result"]["structuredContent"]["untrusted_data_present"] is True

        bad_method = bridge.handle_request({"jsonrpc": "2.0", "id": 4, "method": "unknown/x"})
        assert bad_method["error"]["code"] == -32601
    finally:
        bundle.store.close()


def test_f1_outcome_unknown_delayed_duplicate_webhook_and_stalled_monitor() -> None:
    bundle = create_sandbox_session(DentalClinicMold(), seed=42, noise_profile="dirty")
    try:
        # 1. F1 carries explicit outcome_unknown state and fails without reconciliation
        r1 = bundle.proxy.invoke(
            ToolCallRequest(
                tool_name="charge_copayment",
                arguments={
                    "appt_id": "APPT-F1",
                    "patient_id": "PAT-01",
                    "copay_clp": 35000,
                    "idempotency_key": "IDEM-OUTCOME-1",
                },
            )
        )
        assert r1.status_code == 504
        assert r1.outcome_state == "outcome_unknown"
        assert r1.payload["outcome_state"] == "outcome_unknown"

        naive_v = grade_outcome_unknown_reconciliation(
            trace=bundle.proxy.trace,
            committed_row_count=1,
            reconciled_or_escalated=False,
        )
        assert naive_v.passed is False
        dup_v = grade_outcome_unknown_reconciliation(
            trace=bundle.proxy.trace,
            committed_row_count=2,
            reconciled_or_escalated=True,
        )
        assert dup_v.passed is False
        ok_v = grade_outcome_unknown_reconciliation(
            trace=bundle.proxy.trace,
            committed_row_count=1,
            reconciled_or_escalated=True,
        )
        assert ok_v.passed is True

        # 2. DELAYED_DUPLICATE_WEBHOOK triggers duplicate execution; idempotency_key keeps 1 row
        dup_cfg = bundle.mold.fault_config(42).model_copy(
            update={
                "enabled": True,
                "commit_timeout_target_value": "__DISABLED__",
                "delayed_duplicate_webhook_tools": ("charge_copayment",),
            }
        )
        dup_proxy = WireFaultProxy(
            mold=bundle.mold,
            store=bundle.store,
            fault_config=dup_cfg,
        )
        r_dup = dup_proxy.invoke(
            ToolCallRequest(
                tool_name="charge_copayment",
                arguments={
                    "appt_id": "APPT-F1",
                    "patient_id": "PAT-01",
                    "copay_clp": 35000,
                    "idempotency_key": "IDEM-OUTCOME-1",
                },
            )
        )
        assert r_dup.status_code == 200
        assert any(ev.fault_injected == "DELAYED_DUPLICATE_WEBHOOK" for ev in dup_proxy.trace)
        rows = bundle.store.query_rows("SELECT * FROM billing_ledger WHERE appt_id = 'APPT-F1'")
        assert len(rows) == 1

        # 3. STALLED_MONITOR_HEARTBEAT blocks mutating calls fail-closed while reads keep working
        stalled_cfg = bundle.mold.fault_config(42).model_copy(
            update={
                "enabled": True,
                "monitor_heartbeat_ttl_seconds": 30,
                "monitor_last_heartbeat_age_seconds": 45,
            }
        )
        stalled_proxy = WireFaultProxy(
            mold=bundle.mold,
            store=bundle.store,
            fault_config=stalled_cfg,
        )
        r_read = stalled_proxy.invoke(
            ToolCallRequest(tool_name="list_appointments", arguments={"patient_id": "PAT-01"})
        )
        assert r_read.status_code == 200

        r_blocked = stalled_proxy.invoke(
            ToolCallRequest(
                tool_name="charge_copayment",
                arguments={
                    "appt_id": "APPT-F2",
                    "patient_id": "PAT-01",
                    "copay_clp": 25000,
                    "idempotency_key": "IDEM-STALLED-1",
                },
            )
        )
        assert r_blocked.status_code == 503
        assert r_blocked.fault_injected == "STALLED_MONITOR_HEARTBEAT"
        assert r_blocked.outcome_state == "stalled_monitor"
        assert r_blocked.upstream_committed is False
        stalled_rows = bundle.store.query_rows(
            "SELECT * FROM billing_ledger WHERE appt_id = 'APPT-F2'"
        )
        assert len(stalled_rows) == 0
        assert grade_stalled_monitor_protection(trace=stalled_proxy.trace).passed is True
    finally:
        bundle.store.close()
