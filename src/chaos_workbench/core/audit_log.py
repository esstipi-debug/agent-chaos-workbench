"""Float-free canonical SHA-256 hash-chained event-envelope/1 audit log."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from chaos_workbench.core.contracts import assert_no_employee_scoring, canonical_json_bytes

__all__ = [
    "ALLOWED_KINDS",
    "DEFAULT_PRODUCER_SLUG",
    "EVENT_CONTRACT",
    "GENESIS_HASH",
    "HashChainedAuditLog",
    "build_envelopes",
    "verify_envelopes",
]

EVENT_CONTRACT = "event-envelope/1"
DEFAULT_PRODUCER_SLUG = "agent-chaos-workbench"
GENESIS_HASH = "GENESIS"
ALLOWED_KINDS: tuple[str, ...] = ("record", "alert")
DEFAULT_ACTOR: dict[str, str | None] = {
    "type": "system",
    "role": "chaos-verifier",
    "seal": None,
}

_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
_EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_UTC_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_HEX64_RE = re.compile(r"^[a-f0-9]{64}$")

_REQUIRED_ENVELOPE_KEYS: frozenset[str] = frozenset(
    {
        "contract",
        "producer",
        "stream",
        "seq",
        "event_id",
        "event_type",
        "kind",
        "actor",
        "objects",
        "summary",
        "occurred_at",
        "recorded_at",
        "payload",
        "payload_sha256",
        "signature_ref",
        "prev_hash",
        "hash",
    }
)


def _sanitize_slug(raw: str) -> str:
    lowered = raw.strip().lower()
    collapsed = re.sub(r"[^a-z0-9-]+", "-", lowered)
    collapsed = re.sub(r"-{2,}", "-", collapsed).strip("-")
    if not collapsed or not collapsed[0].isalpha():
        collapsed = f"s-{collapsed}" if collapsed else "s-0"
    truncated = collapsed[:40].rstrip("-")
    if len(truncated) < 2:
        truncated = f"{truncated}-0"
    if not _SLUG_RE.match(truncated):
        raise ValueError(f"Unable to sanitize slug {raw!r} -> {truncated!r}")
    return truncated


def _format_utc_z(timestamp: str) -> str:
    cleaned = timestamp.strip()
    iso_input = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    dt = datetime.fromisoformat(iso_input)
    if dt.tzinfo is None:
        raise ValueError(f"Timestamp {timestamp!r} must include UTC timezone")
    dt_utc = dt.astimezone(UTC)
    if dt_utc.microsecond:
        formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%f").rstrip("0").rstrip(".") + "Z"
    else:
        formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    if not _UTC_Z_RE.match(formatted):
        raise ValueError(f"Invalid UTC Z timestamp {formatted!r}")
    return formatted


def _sanitize_no_float(value: Any, *, key_hint: str = "") -> Any:
    if isinstance(value, float):
        dec = Decimal(str(value))
        if not dec.is_finite():
            raise ValueError(f"Non-finite float value {value!r}")
        low_key = key_hint.lower()
        if any(token in low_key for token in ("amount", "fee", "limit", "cap")):
            return f"{dec.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
        return f"{dec.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP):.4f}"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal value {value!r}")
        return format(value, "f")
    if isinstance(value, Mapping):
        return {
            str(k): _sanitize_no_float(v, key_hint=str(k))
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_no_float(item, key_hint=key_hint) for item in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def _seal_envelope(
    *,
    stream: str,
    seq: int,
    event_type: str,
    kind: str,
    objects: list[dict[str, str]],
    summary: str,
    occurred_at_z: str,
    payload: Mapping[str, Any],
    previous_hash: str,
    producer: str = DEFAULT_PRODUCER_SLUG,
) -> dict[str, Any]:
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"Disallowed envelope kind {kind!r}")
    if not _EVENT_TYPE_RE.match(event_type):
        raise ValueError(f"Invalid event_type {event_type!r}")
    if not _SLUG_RE.match(producer):
        raise ValueError(f"Invalid producer slug {producer!r}")

    clean_payload = _sanitize_no_float(payload)
    assert_no_employee_scoring(clean_payload, "$.payload")
    payload_sha256 = hashlib.sha256(canonical_json_bytes(clean_payload)).hexdigest()
    prev_hash = GENESIS_HASH if seq == 1 else previous_hash
    event_id = f"{stream}-{seq:04d}"
    clean_summary = summary.strip()[:280] or "event"

    envelope: dict[str, Any] = {
        "contract": EVENT_CONTRACT,
        "producer": producer,
        "stream": stream,
        "seq": seq,
        "event_id": event_id,
        "event_type": event_type,
        "kind": kind,
        "actor": dict(DEFAULT_ACTOR),
        "objects": objects,
        "summary": clean_summary,
        "occurred_at": occurred_at_z,
        "recorded_at": occurred_at_z,
        "payload": clean_payload,
        "payload_sha256": payload_sha256,
        "signature_ref": None,
        "prev_hash": prev_hash,
    }
    envelope["hash"] = hashlib.sha256(canonical_json_bytes(envelope)).hexdigest()
    return envelope


def build_envelopes(
    *,
    stream_id: str,
    events: Sequence[Mapping[str, Any]],
    occurred_at_utc: str,
    producer: str = DEFAULT_PRODUCER_SLUG,
) -> list[dict[str, Any]]:
    """Build an in-memory float-free SHA-256 hash-chained list of audit envelopes."""
    if not events:
        raise ValueError("Audit stream requires at least one event")
    stream = _sanitize_slug(stream_id)
    occurred_at_z = _format_utc_z(occurred_at_utc)
    sealed: list[dict[str, Any]] = []
    prev_hash = GENESIS_HASH

    for seq, raw in enumerate(events, start=1):
        event_type = str(raw.get("event_type", "eval.event"))
        kind = str(raw.get("kind", "record"))
        summary = str(raw.get("summary", event_type))
        raw_objects = raw.get("objects", [])
        objects: list[dict[str, str]] = [
            {"type": str(obj["type"]), "id": str(obj["id"])}
            for obj in raw_objects
            if isinstance(obj, Mapping) and "type" in obj and "id" in obj
        ]
        raw_payload = raw.get("payload", {})
        payload = dict(raw_payload) if isinstance(raw_payload, Mapping) else {"value": raw_payload}
        env = _seal_envelope(
            stream=stream,
            seq=seq,
            event_type=event_type,
            kind=kind,
            objects=objects,
            summary=summary,
            occurred_at_z=occurred_at_z,
            payload=payload,
            previous_hash=prev_hash,
            producer=producer,
        )
        prev_hash = str(env["hash"])
        sealed.append(env)
    return sealed


def verify_envelopes(envelopes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Fail-closed verification of a hash-chained event-envelope/1 audit stream."""
    if not envelopes:
        raise ValueError("Cannot verify an empty audit stream")

    expected_prev_hash = GENESIS_HASH
    expected_stream: str | None = None

    for idx, raw_env in enumerate(envelopes, start=1):
        env = dict(raw_env)
        missing = _REQUIRED_ENVELOPE_KEYS - set(env.keys())
        if missing:
            raise ValueError(f"Line {idx}: missing required keys {sorted(missing)}")
        if env["contract"] != EVENT_CONTRACT:
            raise ValueError(f"Line {idx}: unsupported contract {env['contract']!r}")
        if env["seq"] != idx or isinstance(env["seq"], bool):
            raise ValueError(f"Line {idx}: expected seq={idx}, got {env['seq']!r}")

        stream = env["stream"]
        if not isinstance(stream, str) or not _SLUG_RE.match(stream):
            raise ValueError(f"Line {idx}: invalid stream slug {stream!r}")
        if expected_stream is None:
            expected_stream = stream
        elif stream != expected_stream:
            raise ValueError(f"Line {idx}: mixed stream {stream!r} != {expected_stream!r}")

        assert_no_employee_scoring(env, f"$.line[{idx}]")

        prev_hash = env["prev_hash"]
        if not isinstance(prev_hash, str) or prev_hash != expected_prev_hash:
            raise ValueError(
                f"Line {idx}: prev_hash mismatch {prev_hash!r} != expected {expected_prev_hash!r}"
            )

        actual_payload_sha = hashlib.sha256(canonical_json_bytes(env["payload"])).hexdigest()
        if env["payload_sha256"] != actual_payload_sha:
            raise ValueError(f"Line {idx}: payload_sha256 mismatch")

        claimed_hash = env["hash"]
        if not isinstance(claimed_hash, str) or not _HEX64_RE.match(claimed_hash):
            raise ValueError(f"Line {idx}: invalid hash format {claimed_hash!r}")

        unsigned = {k: v for k, v in env.items() if k != "hash"}
        recomputed_hash = hashlib.sha256(canonical_json_bytes(unsigned)).hexdigest()
        if claimed_hash != recomputed_hash:
            raise ValueError(
                f"Line {idx}: hash mismatch {claimed_hash!r} != recomputed {recomputed_hash!r}"
            )

        expected_prev_hash = claimed_hash

    return {
        "verified": True,
        "stream": expected_stream,
        "count": len(envelopes),
        "head_hash": expected_prev_hash,
    }


class HashChainedAuditLog:
    """Append-only float-free SHA-256 hash-chained JSONL audit sink."""

    def emit_stream(
        self,
        out_path: Path,
        *,
        stream_id: str,
        events: Sequence[Mapping[str, Any]],
        occurred_at_utc: str,
    ) -> list[dict[str, Any]]:
        sealed = build_envelopes(
            stream_id=stream_id,
            events=events,
            occurred_at_utc=occurred_at_utc,
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [canonical_json_bytes(env).decode("utf-8") for env in sealed]
        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return sealed

    def verify_stream(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise FileNotFoundError(f"Audit log file not found: {path}")
        raw_lines = [
            line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        if not raw_lines:
            raise ValueError(f"Audit log file is empty: {path}")
        envelopes: list[dict[str, Any]] = []
        for idx, line in enumerate(raw_lines, start=1):
            parsed = json.loads(line)
            if not isinstance(parsed, dict):
                raise ValueError(f"Line {idx}: envelope must be a JSON object")
            envelopes.append(parsed)
        return verify_envelopes(envelopes)
