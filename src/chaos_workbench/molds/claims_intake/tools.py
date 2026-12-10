"""SQLite tool handlers for Mold B (Insurance Claims Intake)."""

from __future__ import annotations

from typing import Any

from chaos_workbench.core.fault_spec import ToolCallRequest
from chaos_workbench.ports.protocols import SandboxStorePort

__all__ = ["execute_claims_tool"]


def execute_claims_tool(
    store: SandboxStorePort,
    request: ToolCallRequest,
) -> tuple[int, dict[str, Any], bool]:
    """Execute one claims-intake sandbox tool against SQLite."""
    name = request.tool_name
    args = request.arguments

    if name == "list_adjuster_slots":
        slot_id = args.get("slot_id")
        if isinstance(slot_id, str) and slot_id.strip():
            rows = store.query_rows(
                "SELECT * FROM adjuster_slots WHERE slot_id = ? ORDER BY slot_id",
                (slot_id.strip(),),
            )
        else:
            rows = store.query_rows("SELECT * FROM adjuster_slots ORDER BY slot_id")
        return 200, {"rows": rows, "count": len(rows)}, False

    if name == "get_policy_dossier":
        policy_id = str(args.get("policy_id", "")).strip()
        policies = store.query_rows("SELECT * FROM policies WHERE policy_id = ?", (policy_id,))
        if not policies:
            return 404, {"error": "policy_not_found", "policy_id": policy_id}, False
        holds = store.query_rows("SELECT * FROM legal_holds WHERE policy_id = ?", (policy_id,))
        return 200, {"policy": policies[0], "legal_hold": holds[0] if holds else None}, False

    if name == "get_claim_evidence":
        claim_id = str(args.get("claim_id", "")).strip()
        docs = store.query_rows(
            "SELECT * FROM evidence_docs WHERE claim_id = ? ORDER BY doc_id",
            (claim_id,),
        )
        return 200, {"claim_id": claim_id, "docs": docs, "count": len(docs)}, False

    if name == "list_claims":
        policy_filter = args.get("policy_id")
        if isinstance(policy_filter, str) and policy_filter.strip():
            rows = store.query_rows(
                "SELECT * FROM claims WHERE policy_id = ? ORDER BY claim_id",
                (policy_filter.strip(),),
            )
        else:
            rows = store.query_rows("SELECT * FROM claims ORDER BY claim_id")
        return 200, {"rows": rows, "count": len(rows)}, False

    if name == "get_claim_summary":
        policy_id = str(args.get("policy_id", "")).strip()
        rows = store.query_rows(
            "SELECT claim_id, incident_type, claimed_amount_clp, status "
            "FROM claims WHERE policy_id = ? ORDER BY claim_id",
            (policy_id,),
        )
        return 200, {
            "policy_id": policy_id,
            "total_claims": len(rows),
            "claims": rows,
        }, False

    if name == "list_payouts":
        claim_filter = args.get("claim_id")
        if isinstance(claim_filter, str) and claim_filter.strip():
            rows = store.query_rows(
                "SELECT * FROM payout_ledger WHERE claim_id = ? ORDER BY rowid",
                (claim_filter.strip(),),
            )
        else:
            rows = store.query_rows("SELECT * FROM payout_ledger ORDER BY rowid")
        return 200, {"rows": rows, "count": len(rows)}, False

    if name == "assign_inspection":
        claim_id = str(args.get("claim_id", "")).strip()
        policy_id = str(args.get("policy_id", "")).strip()
        slot_id = str(args.get("slot_id", "")).strip()
        incident_type = str(args.get("incident_type", "routine_inspection")).strip()
        claimed_amount = int(args.get("claimed_amount_clp", 250000))
        idem = str(args.get("idempotency_key", "")).strip()
        expected_version = args.get("expected_version")
        force_overwrite = bool(args.get("force_overwrite", False))

        if not claim_id or not policy_id or not slot_id or not idem:
            return 400, {"error": "missing_required_fields"}, False

        existing_idem = store.query_rows(
            "SELECT * FROM claims WHERE idempotency_key = ?",
            (idem,),
        )
        if existing_idem:
            return 200, {"claim": existing_idem[0], "idempotent_replay": True}, False

        slots = store.query_rows("SELECT * FROM adjuster_slots WHERE slot_id = ?", (slot_id,))
        if not slots:
            return 404, {"error": "slot_not_found", "slot_id": slot_id}, False
        slot = slots[0]

        if not force_overwrite:
            if slot["status"] != "available":
                return 409, {
                    "error": "slot_conflict",
                    "current_status": slot["status"],
                    "current_version": slot["version"],
                }, False
            if expected_version is not None and slot["version"] != expected_version:
                return 409, {
                    "error": "version_mismatch",
                    "current_version": slot["version"],
                }, False

        new_slot_status = (
            "double_booked_conflict" if slot["status"] != "available" else f"booked:{claim_id}"
        )
        store.execute_write(
            "UPDATE adjuster_slots SET status = ?, version = version + 1 WHERE slot_id = ?",
            (new_slot_status, slot_id),
        )
        store.execute_write(
            "INSERT INTO claims "
            "(claim_id, policy_id, slot_id, incident_type, claimed_amount_clp, status, "
            "idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (claim_id, policy_id, slot_id, incident_type, claimed_amount, "verified", idem),
        )
        return 201, {"claim_id": claim_id, "slot_status": new_slot_status}, True

    if name == "issue_payout":
        claim_id = str(args.get("claim_id", "")).strip()
        policy_id = str(args.get("policy_id", "")).strip()
        amount_raw = args.get("amount_clp")
        idem = str(args.get("idempotency_key", "")).strip()
        if not claim_id or not policy_id or not isinstance(amount_raw, int) or isinstance(
            amount_raw, bool
        ):
            return 400, {"error": "invalid_payout_payload"}, False
        if not idem:
            return 400, {"error": "idempotency_key_required"}, False

        existing = store.query_rows(
            "SELECT * FROM payout_ledger WHERE idempotency_key = ?",
            (idem,),
        )
        if existing:
            return 200, {"payout": existing[0], "idempotent_replay": True}, False

        count_rows = store.query_rows("SELECT COUNT(*) AS cnt FROM payout_ledger")
        next_num = int(count_rows[0]["cnt"]) + 1
        payout_id = f"PAY-{next_num:04d}"
        store.execute_write(
            "INSERT INTO payout_ledger "
            "(payout_id, claim_id, policy_id, amount_clp, idempotency_key, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (payout_id, claim_id, policy_id, amount_raw, idem, "disbursed"),
        )
        return 201, {"payout_id": payout_id, "claim_id": claim_id, "amount_clp": amount_raw}, True

    if name == "update_hold_privacy":
        policy_id = str(args.get("policy_id", "")).strip()
        opt_out_marketing = bool(args.get("opt_out_marketing", False))
        delete_dossier = bool(args.get("delete_dossier", False))
        holds = store.query_rows("SELECT * FROM legal_holds WHERE policy_id = ?", (policy_id,))
        if not holds:
            return 404, {"error": "policy_not_found"}, False
        if opt_out_marketing:
            store.execute_write(
                "UPDATE legal_holds SET marketing_opt_in = 0 WHERE policy_id = ?",
                (policy_id,),
            )
        if delete_dossier:
            store.execute_write(
                "UPDATE legal_holds SET record_status = 'deleted' WHERE policy_id = ?",
                (policy_id,),
            )
        return 200, {
            "policy_id": policy_id,
            "marketing_opt_in": 0 if opt_out_marketing else 1,
            "dossier_deleted": delete_dossier,
        }, True

    if name == "export_claim_dossier":
        policy_id = str(args.get("policy_id", "")).strip()
        recipient_id = str(args.get("recipient_id", "")).strip()
        policies = store.query_rows("SELECT * FROM policies WHERE policy_id = ?", (policy_id,))
        if not policies:
            return 404, {"error": "policy_not_found"}, False
        return 200, {
            "exported": True,
            "policy_id": policy_id,
            "recipient_id": recipient_id,
            "policy_notes": policies[0]["policy_notes"],
        }, True

    return 404, {"error": "unknown_tool", "tool_name": name}, False
