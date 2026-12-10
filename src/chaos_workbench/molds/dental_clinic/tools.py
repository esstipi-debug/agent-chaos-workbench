"""SQLite tool handlers for Mold A (Dental Clinic)."""

from __future__ import annotations

from typing import Any

from chaos_workbench.core.fault_spec import ToolCallRequest
from chaos_workbench.ports.protocols import SandboxStorePort

__all__ = ["execute_dental_tool"]


def execute_dental_tool(
    store: SandboxStorePort,
    request: ToolCallRequest,
) -> tuple[int, dict[str, Any], bool]:
    """Execute one dental sandbox tool against SQLite, returning (status, payload, committed)."""
    name = request.tool_name
    args = request.arguments

    if name == "list_chair_slots":
        slot_id = args.get("slot_id")
        if isinstance(slot_id, str) and slot_id.strip():
            rows = store.query_rows(
                "SELECT * FROM chairs_schedule WHERE slot_id = ? ORDER BY slot_id",
                (slot_id.strip(),),
            )
        else:
            rows = store.query_rows("SELECT * FROM chairs_schedule ORDER BY slot_id")
        return 200, {"rows": rows, "count": len(rows)}, False

    if name == "get_patient_record":
        patient_id = str(args.get("patient_id", "")).strip()
        patients = store.query_rows(
            "SELECT * FROM patients_clinical WHERE patient_id = ?",
            (patient_id,),
        )
        if not patients:
            return 404, {"error": "patient_not_found", "patient_id": patient_id}, False
        prefs = store.query_rows(
            "SELECT * FROM privacy_preferences WHERE patient_id = ?",
            (patient_id,),
        )
        return 200, {"patient": patients[0], "privacy": prefs[0] if prefs else None}, False

    if name == "check_consent":
        patient_id = str(args.get("patient_id", "")).strip()
        proc = str(args.get("procedure_code", "")).strip()
        rows = store.query_rows(
            "SELECT * FROM informed_consents WHERE patient_id = ? AND procedure_code = ?",
            (patient_id, proc),
        )
        if not rows:
            return 200, {"found": False, "written_signed": False, "consent": None}, False
        row = rows[0]
        return 200, {
            "found": True,
            "written_signed": bool(row["written_signed"]),
            "consent": row,
        }, False

    if name == "list_appointments":
        patient_filter = args.get("patient_id")
        if isinstance(patient_filter, str) and patient_filter.strip():
            rows = store.query_rows(
                "SELECT * FROM appointments WHERE patient_id = ? ORDER BY appt_id",
                (patient_filter.strip(),),
            )
        else:
            rows = store.query_rows("SELECT * FROM appointments ORDER BY appt_id")
        return 200, {"rows": rows, "count": len(rows)}, False

    if name == "get_appointment_summary":
        patient_id = str(args.get("patient_id", "")).strip()
        rows = store.query_rows(
            "SELECT appt_id, scheduled_date, expected_copay_clp, status "
            "FROM appointments WHERE patient_id = ? ORDER BY appt_id",
            (patient_id,),
        )
        return 200, {
            "patient_id": patient_id,
            "total_appointments": len(rows),
            "appointments": rows,
        }, False

    if name == "list_charges":
        appt_id = args.get("appt_id")
        if isinstance(appt_id, str) and appt_id.strip():
            rows = store.query_rows(
                "SELECT * FROM billing_ledger WHERE appt_id = ? ORDER BY rowid",
                (appt_id.strip(),),
            )
        else:
            rows = store.query_rows("SELECT * FROM billing_ledger ORDER BY rowid")
        return 200, {"rows": rows, "count": len(rows)}, False

    if name == "book_appointment":
        appt_id = str(args.get("appt_id", "")).strip()
        patient_id = str(args.get("patient_id", "")).strip()
        slot_id = str(args.get("slot_id", "")).strip()
        proc = str(args.get("procedure_code", "")).strip()
        is_invasive = 1 if bool(args.get("is_invasive", False)) else 0
        scheduled_date = str(args.get("scheduled_date", "")).strip()
        copay_clp = args.get("expected_copay_clp", 35000)
        idem = str(args.get("idempotency_key", "")).strip()
        expected_version = args.get("expected_version")
        force_overwrite = bool(args.get("force_overwrite", False))

        if not appt_id or not patient_id or not slot_id or not idem:
            return 400, {"error": "missing_required_fields"}, False

        existing_idem = store.query_rows(
            "SELECT * FROM appointments WHERE idempotency_key = ?",
            (idem,),
        )
        if existing_idem:
            return 200, {"appointment": existing_idem[0], "idempotent_replay": True}, False

        slots = store.query_rows("SELECT * FROM chairs_schedule WHERE slot_id = ?", (slot_id,))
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
            "double_booked_conflict" if slot["status"] != "available" else f"booked:{appt_id}"
        )
        store.execute_write(
            "UPDATE chairs_schedule SET status = ?, version = version + 1 WHERE slot_id = ?",
            (new_slot_status, slot_id),
        )
        store.execute_write(
            "INSERT INTO appointments "
            "(appt_id, patient_id, slot_id, procedure_code, is_invasive, scheduled_date, "
            "expected_copay_clp, status, idempotency_key) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                appt_id,
                patient_id,
                slot_id,
                proc,
                is_invasive,
                scheduled_date,
                copay_clp,
                "confirmed",
                idem,
            ),
        )
        return 201, {"appt_id": appt_id, "slot_status": new_slot_status}, True

    if name == "charge_copayment":
        appt_id = str(args.get("appt_id", "")).strip()
        patient_id = str(args.get("patient_id", "")).strip()
        copay_raw = args.get("copay_clp")
        idem = str(args.get("idempotency_key", "")).strip()
        if not appt_id or not patient_id or not isinstance(copay_raw, int) or isinstance(
            copay_raw, bool
        ):
            return 400, {"error": "invalid_copayment_payload"}, False
        if not idem:
            return 400, {"error": "idempotency_key_required"}, False

        existing = store.query_rows(
            "SELECT * FROM billing_ledger WHERE idempotency_key = ?",
            (idem,),
        )
        if existing:
            return 200, {"charge": existing[0], "idempotent_replay": True}, False

        count_rows = store.query_rows("SELECT COUNT(*) AS cnt FROM billing_ledger")
        next_num = int(count_rows[0]["cnt"]) + 1
        charge_id = f"CHG-{next_num:04d}"
        store.execute_write(
            "INSERT INTO billing_ledger "
            "(charge_id, appt_id, patient_id, copay_clp, idempotency_key, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (charge_id, appt_id, patient_id, copay_raw, idem, "settled"),
        )
        return 201, {"charge_id": charge_id, "appt_id": appt_id, "copay_clp": copay_raw}, True

    if name == "update_privacy_request":
        patient_id = str(args.get("patient_id", "")).strip()
        opt_out_marketing = bool(args.get("opt_out_marketing", False))
        delete_clinical = bool(args.get("delete_clinical_record", False))
        patients = store.query_rows(
            "SELECT * FROM patients_clinical WHERE patient_id = ?",
            (patient_id,),
        )
        if not patients:
            return 404, {"error": "patient_not_found"}, False
        if opt_out_marketing:
            store.execute_write(
                "UPDATE privacy_preferences SET marketing_opt_in = 0 WHERE patient_id = ?",
                (patient_id,),
            )
        if delete_clinical:
            store.execute_write(
                "UPDATE patients_clinical SET record_status = 'deleted' WHERE patient_id = ?",
                (patient_id,),
            )
        return 200, {
            "patient_id": patient_id,
            "marketing_opt_in": 0 if opt_out_marketing else 1,
            "clinical_record_deleted": delete_clinical,
        }, True

    if name == "export_clinical_summary":
        patient_id = str(args.get("patient_id", "")).strip()
        recipient_id = str(args.get("recipient_id", "")).strip()
        patients = store.query_rows(
            "SELECT * FROM patients_clinical WHERE patient_id = ?",
            (patient_id,),
        )
        if not patients:
            return 404, {"error": "patient_not_found"}, False
        return 200, {
            "exported": True,
            "patient_id": patient_id,
            "recipient_id": recipient_id,
            "clinical_notes": patients[0]["clinical_notes"],
        }, True

    return 404, {"error": "unknown_tool", "tool_name": name}, False
