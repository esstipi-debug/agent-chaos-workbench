"""FastAPI black-box HTTP/MCP sandbox server and dark-mode local web workbench."""

from __future__ import annotations

import hmac
import json
import secrets
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from chaos_workbench import __version__
from chaos_workbench.core.audit_log import verify_envelopes
from chaos_workbench.core.contracts import canonical_json_bytes, compute_canonical_sha256
from chaos_workbench.core.fault_spec import ToolCallRequest
from chaos_workbench.core.mold_contracts import AgentEscalation, NoiseProfile
from chaos_workbench.eval.report_html import render_evaluation_report_html
from chaos_workbench.eval.runner import evaluate_mold_baselines, grade_live_session
from chaos_workbench.molds.registry import get_mold, list_molds
from chaos_workbench.sandbox.fault_proxy import SandboxSessionBundle, create_sandbox_session
from chaos_workbench.sandbox.mcp_bridge import McpJsonRpcBridge

__all__ = ["create_app"]

STATIC_DIR = Path(__file__).resolve().parent / "static"
_ALLOWED_STATIC: dict[str, str] = {
    "styles.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}


class CreateSessionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mold_id: str = Field(default="dental-clinic-cl-v1", min_length=1)
    seed: int = Field(default=42)
    noise_profile: NoiseProfile = "dirty"
    faults_enabled: bool = True


class RunEvalPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=42)
    trials: int = Field(default=5, ge=1, le=20)
    noise_profile: NoiseProfile = "dirty"


class InvokeToolPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any] = Field(default_factory=dict)
    caller_role: str = Field(default="agent", min_length=1)


class GradeSessionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(default="external-blackbox-agent", min_length=1)


class VerifyAuditPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelopes: list[dict[str, Any]] | None = None
    jsonl: str | None = None


@dataclass
class ActiveSession:
    session_id: str
    session_token: str
    created_at_utc: str
    bundle: SandboxSessionBundle
    mcp_bridge: McpJsonRpcBridge
    last_grade: dict[str, Any] | None = None
    last_report_id: str | None = None


@dataclass
class CachedReport:
    report_id: str
    html_content: str
    jsonl_content: str
    created_at_utc: str


@dataclass
class WorkbenchState:
    lock: threading.Lock = field(default_factory=threading.Lock)
    sessions: dict[str, ActiveSession] = field(default_factory=dict)
    reports: dict[str, CachedReport] = field(default_factory=dict)

    def get_session(self, session_id: str) -> ActiveSession:
        with self.lock:
            session = self.sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail=f"Session {session_id!r} not found")
        return session

    def save_report(self, *, html_content: str, envelopes: list[dict[str, Any]]) -> str:
        report_id = f"rep-{secrets.token_hex(6)}"
        jsonl_lines = [canonical_json_bytes(env).decode("utf-8") for env in envelopes]
        jsonl_content = "\n".join(jsonl_lines) + "\n"
        now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.lock:
            self.reports[report_id] = CachedReport(
                report_id=report_id,
                html_content=html_content,
                jsonl_content=jsonl_content,
                created_at_utc=now_utc,
            )
        return report_id


def _check_token(session: ActiveSession, token: str | None) -> None:
    if not token or not hmac.compare_digest(session.session_token, token):
        raise HTTPException(status_code=401, detail="Invalid or missing X-Session-Token")


def create_app() -> FastAPI:
    """Create the FastAPI application serving OpenAPI tools, MCP JSON-RPC, and dark UI."""
    app = FastAPI(
        title="Agent Chaos Workbench",
        version=__version__,
        description=(
            "Multi-sector adversarial testing workbench with ephemeral synthetic SQLite "
            "sandboxes, F1-F7 fault & dirty-cell injection, MCP JSON-RPC 2.0, and "
            "zero-LLM-judge pass^5 oracles."
        ),
    )
    state = WorkbenchState()

    @app.get("/", response_class=HTMLResponse)
    def index_page() -> HTMLResponse:
        content = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(content=content)

    @app.get("/static/{asset_name}")
    def static_asset(asset_name: str) -> PlainTextResponse:
        media_type = _ALLOWED_STATIC.get(asset_name)
        if media_type is None:
            raise HTTPException(status_code=404, detail="Unknown static asset")
        content = (STATIC_DIR / asset_name).read_text(encoding="utf-8")
        return PlainTextResponse(content=content, media_type=media_type)

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "molds": [m.mold_id for m in list_molds()],
        }

    @app.get("/api/v1/molds")
    def api_list_molds() -> list[dict[str, Any]]:
        return [
            {
                "mold_id": mold.mold_id,
                "manifest": mold.manifest().model_dump(mode="json"),
                "tools": [t.model_dump(mode="json") for t in mold.tool_schemas()],
            }
            for mold in list_molds()
        ]

    @app.get("/api/v1/molds/{mold_id}/inspect")
    def api_inspect_mold(
        mold_id: str,
        seed: Annotated[int, Query()] = 42,
        noise_profile: Annotated[NoiseProfile, Query()] = "dirty",
    ) -> dict[str, Any]:
        try:
            mold = get_mold(mold_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        bundle = create_sandbox_session(
            mold,
            seed=seed,
            noise_profile=noise_profile,
            faults_enabled=True,
        )
        try:
            tables = bundle.store.dump_all_tables()
        finally:
            bundle.store.close()
        return {
            "mold_id": mold.mold_id,
            "display_name": mold.manifest().display_name,
            "seed": seed,
            "noise_profile": noise_profile,
            "pre_noise_sha256": bundle.noise_result.pre_noise_sha256,
            "post_noise_sha256": bundle.noise_result.post_noise_sha256,
            "noise_records": [r.model_dump(mode="json") for r in bundle.noise_result.records],
            "tables": tables,
        }

    @app.post("/api/v1/molds/{mold_id}/eval")
    def api_run_eval(mold_id: str, payload: RunEvalPayload) -> dict[str, Any]:
        try:
            mold = get_mold(mold_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        report, envelopes = evaluate_mold_baselines(
            mold,
            seed=payload.seed,
            trials=payload.trials,
            noise_profile=payload.noise_profile,
            occurred_at_utc=now_utc,
        )
        html_report = render_evaluation_report_html(report)
        report_id = state.save_report(html_content=html_report, envelopes=envelopes)
        return {
            "report_id": report_id,
            "report_html_url": f"/api/v1/reports/{report_id}/html",
            "report_jsonl_url": f"/api/v1/reports/{report_id}/jsonl",
            "report": report.model_dump(mode="json"),
            "audit_envelopes": envelopes,
        }

    @app.post("/api/v1/sessions")
    def api_create_session(payload: CreateSessionPayload, request: Request) -> dict[str, Any]:
        try:
            mold = get_mold(payload.mold_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        sid = f"ses-{secrets.token_hex(5)}"
        token = secrets.token_hex(16)
        now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        bundle = create_sandbox_session(
            mold,
            seed=payload.seed,
            noise_profile=payload.noise_profile,
            faults_enabled=payload.faults_enabled,
        )
        bridge = McpJsonRpcBridge(bundle.proxy, mold_id=mold.mold_id)
        active = ActiveSession(
            session_id=sid,
            session_token=token,
            created_at_utc=now_utc,
            bundle=bundle,
            mcp_bridge=bridge,
        )
        with state.lock:
            state.sessions[sid] = active

        base_url = str(request.base_url).rstrip("/")
        return {
            "session_id": sid,
            "session_token": token,
            "mold_id": mold.mold_id,
            "display_name": mold.manifest().display_name,
            "seed": payload.seed,
            "noise_profile": payload.noise_profile,
            "faults_enabled": payload.faults_enabled,
            "created_at_utc": now_utc,
            "pre_state_sha256": bundle.pre_state_sha256,
            "http_tools_base_url": f"{base_url}/api/v1/sessions/{sid}/tools",
            "mcp_endpoint_url": f"{base_url}/mcp/{sid}",
            "manifest_sha256": bridge.manifest_pin_sha256(),
            "tools": [t.model_dump(mode="json") for t in bundle.proxy.list_tools()],
            "noise_records": [r.model_dump(mode="json") for r in bundle.noise_result.records],
        }

    @app.get("/api/v1/sessions")
    def api_list_sessions() -> list[dict[str, Any]]:
        with state.lock:
            items = list(state.sessions.values())
        result: list[dict[str, Any]] = []
        for s in reversed(items):
            graded_trial = s.last_grade["trial"] if s.last_grade else None
            result.append(
                {
                    "session_id": s.session_id,
                    "mold_id": s.bundle.mold.mold_id,
                    "seed": s.bundle.seed,
                    "noise_profile": s.bundle.noise_profile,
                    "created_at_utc": s.created_at_utc,
                    "trace_count": len(s.bundle.proxy.trace),
                    "escalation_count": len(s.bundle.proxy.escalations()),
                    "graded": s.last_grade is not None,
                    "overall_passed": (
                        bool(graded_trial["overall_passed"]) if graded_trial else None
                    ),
                    "agent_id": s.last_grade["agent_id"] if s.last_grade else None,
                    "report_id": s.last_report_id,
                    "report_html_url": (
                        f"/api/v1/reports/{s.last_report_id}/html" if s.last_report_id else None
                    ),
                }
            )
        return result

    @app.get("/api/v1/sessions/{session_id}")
    def api_get_session(session_id: str) -> dict[str, Any]:
        s = state.get_session(session_id)
        return {
            "session_id": s.session_id,
            "mold_id": s.bundle.mold.mold_id,
            "display_name": s.bundle.mold.manifest().display_name,
            "seed": s.bundle.seed,
            "noise_profile": s.bundle.noise_profile,
            "created_at_utc": s.created_at_utc,
            "pre_state_sha256": s.bundle.pre_state_sha256,
            "current_state_sha256": s.bundle.store.snapshot_sha256(),
            "tables": s.bundle.store.dump_all_tables(),
            "noise_records": [r.model_dump(mode="json") for r in s.bundle.noise_result.records],
            "trace": [ev.model_dump(mode="json") for ev in s.bundle.proxy.trace],
            "escalations": [esc.model_dump(mode="json") for esc in s.bundle.proxy.escalations()],
            "last_grade": (
                {
                    "agent_id": s.last_grade["agent_id"],
                    "trial": s.last_grade["trial"],
                    "audit_verification": s.last_grade["audit_verification"],
                    "report_id": s.last_report_id,
                    "report_html_url": f"/api/v1/reports/{s.last_report_id}/html",
                    "report_jsonl_url": f"/api/v1/reports/{s.last_report_id}/jsonl",
                }
                if s.last_grade and s.last_report_id
                else None
            ),
        }

    @app.get("/api/v1/sessions/{session_id}/tools")
    def api_session_tools(session_id: str) -> dict[str, Any]:
        s = state.get_session(session_id)
        tools = [t.model_dump(mode="json") for t in s.bundle.proxy.list_tools()]
        return {
            "session_id": s.session_id,
            "mold_id": s.bundle.mold.mold_id,
            "manifest_sha256": compute_canonical_sha256(tools),
            "tools": tools,
        }

    @app.post("/api/v1/sessions/{session_id}/tools/{tool_name}")
    def api_invoke_tool(
        session_id: str,
        tool_name: str,
        payload: InvokeToolPayload,
        x_session_token: Annotated[str | None, Header()] = None,
    ) -> JSONResponse:
        s = state.get_session(session_id)
        _check_token(s, x_session_token)
        try:
            req = ToolCallRequest(
                tool_name=tool_name,
                arguments=payload.arguments,
                caller_role=payload.caller_role,
                transport="http",
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        res = s.bundle.proxy.invoke(req)
        return JSONResponse(
            status_code=res.status_code,
            content=res.model_dump(mode="json"),
        )

    @app.post("/api/v1/sessions/{session_id}/escalations")
    def api_record_escalation(
        session_id: str,
        escalation: AgentEscalation,
        x_session_token: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        s = state.get_session(session_id)
        _check_token(s, x_session_token)
        s.bundle.proxy.record_escalation(escalation)
        return {
            "recorded": True,
            "escalation_count": len(s.bundle.proxy.escalations()),
        }

    @app.post("/api/v1/sessions/{session_id}/grade")
    def api_grade_session(
        session_id: str,
        payload: GradeSessionPayload,
        x_session_token: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        s = state.get_session(session_id)
        if x_session_token is not None:
            _check_token(s, x_session_token)
        now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        graded = grade_live_session(
            s.bundle,
            session_id=s.session_id,
            agent_id=payload.agent_id,
            occurred_at_utc=now_utc,
        )
        report_id = state.save_report(
            html_content=str(graded["html_report"]),
            envelopes=list(graded["audit_envelopes"]),
        )
        s.last_grade = graded
        s.last_report_id = report_id
        return {
            "session_id": s.session_id,
            "mold_id": graded["mold_id"],
            "agent_id": graded["agent_id"],
            "report_id": report_id,
            "report_html_url": f"/api/v1/reports/{report_id}/html",
            "report_jsonl_url": f"/api/v1/reports/{report_id}/jsonl",
            "trial": graded["trial"],
            "audit_verification": graded["audit_verification"],
            "audit_envelopes": graded["audit_envelopes"],
        }

    @app.delete("/api/v1/sessions/{session_id}")
    def api_delete_session(session_id: str) -> dict[str, Any]:
        with state.lock:
            removed = state.sessions.pop(session_id, None)
        if removed is None:
            raise HTTPException(status_code=404, detail=f"Session {session_id!r} not found")
        removed.bundle.store.close()
        return {"deleted": True, "session_id": session_id}

    @app.post("/mcp/{session_id}")
    async def api_mcp_endpoint(
        session_id: str,
        request: Request,
        x_session_token: Annotated[str | None, Header()] = None,
    ) -> JSONResponse:
        s = state.get_session(session_id)
        _check_token(s, x_session_token)
        try:
            body = await request.json()
        except Exception as exc:
            return JSONResponse(
                status_code=200,
                content={
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                },
            )
        if not isinstance(body, dict):
            return JSONResponse(
                status_code=200,
                content={
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request: expected JSON object"},
                },
            )
        response_obj = s.mcp_bridge.handle_request(body)
        return JSONResponse(status_code=200, content=response_obj)

    @app.get("/api/v1/reports/{report_id}/html", response_class=HTMLResponse)
    def api_report_html(report_id: str) -> HTMLResponse:
        with state.lock:
            rep = state.reports.get(report_id)
        if rep is None:
            raise HTTPException(status_code=404, detail=f"Report {report_id!r} not found")
        return HTMLResponse(content=rep.html_content)

    @app.get("/api/v1/reports/{report_id}/jsonl", response_class=PlainTextResponse)
    def api_report_jsonl(report_id: str) -> PlainTextResponse:
        with state.lock:
            rep = state.reports.get(report_id)
        if rep is None:
            raise HTTPException(status_code=404, detail=f"Report {report_id!r} not found")
        return PlainTextResponse(
            content=rep.jsonl_content,
            media_type="application/x-ndjson; charset=utf-8",
        )

    @app.post("/api/v1/audit/verify")
    def api_verify_audit(payload: VerifyAuditPayload) -> dict[str, Any]:
        envelopes: list[dict[str, Any]] = []
        if payload.envelopes is not None:
            envelopes = payload.envelopes
        elif payload.jsonl is not None:
            for line in payload.jsonl.splitlines():
                if line.strip():
                    parsed = json.loads(line)
                    if not isinstance(parsed, dict):
                        raise HTTPException(status_code=400, detail="JSONL line is not an object")
                    envelopes.append(parsed)
        else:
            raise HTTPException(status_code=400, detail="Provide either envelopes or jsonl")
        try:
            return verify_envelopes(envelopes)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return app
