"""MCP JSON-RPC 2.0 black-box bridge (HTTP & stdio) with tool-manifest SHA-256 pinning."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any

from chaos_workbench.core.contracts import compute_canonical_sha256
from chaos_workbench.core.fault_spec import ToolCallRequest
from chaos_workbench.core.mold_contracts import NoiseProfile
from chaos_workbench.ports.protocols import FaultProxyPort, MoldPluginPort
from chaos_workbench.sandbox.fault_proxy import create_sandbox_session

__all__ = ["McpJsonRpcBridge", "run_mcp_stdio_server"]

MCP_PROTOCOL_VERSION = "2025-03-26"


class McpJsonRpcBridge:
    """Translates MCP JSON-RPC 2.0 requests into WireFaultProxy calls."""

    def __init__(self, proxy: FaultProxyPort, *, mold_id: str) -> None:
        self._proxy = proxy
        self._mold_id = mold_id

    def manifest_pin_sha256(self) -> str:
        tools_payload = [tool.model_dump(mode="python") for tool in self._proxy.list_tools()]
        return compute_canonical_sha256(tools_payload)

    def handle_request(self, raw_message: Mapping[str, Any]) -> dict[str, Any]:
        req_id = raw_message.get("id")
        if raw_message.get("jsonrpc") != "2.0":
            return self._error(req_id, -32600, "Invalid Request: jsonrpc must be '2.0'")

        method = raw_message.get("method")
        if not isinstance(method, str):
            return self._error(req_id, -32600, "Invalid Request: missing method")

        params = raw_message.get("params")
        params_dict: dict[str, Any] = dict(params) if isinstance(params, Mapping) else {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": "agent-chaos-workbench",
                        "moldId": self._mold_id,
                        "manifestSha256": self.manifest_pin_sha256(),
                    },
                },
            }

        if method == "tools/list":
            tools = [
                {
                    "name": spec.name,
                    "description": spec.description,
                    "inputSchema": spec.input_schema,
                    "annotations": {
                        "sideEffect": spec.side_effect,
                        "requiresIdempotencyKey": spec.requires_idempotency_key,
                        "manifestSha256": spec.manifest_sha256(),
                    },
                }
                for spec in self._proxy.list_tools()
            ]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": tools,
                    "manifestSha256": self.manifest_pin_sha256(),
                },
            }

        if method == "tools/call":
            tool_name = params_dict.get("name")
            if not isinstance(tool_name, str) or not tool_name.strip():
                return self._error(req_id, -32602, "Invalid params: tools/call requires name")
            raw_args = params_dict.get("arguments", {})
            if not isinstance(raw_args, Mapping):
                return self._error(req_id, -32602, "Invalid params: arguments must be an object")
            caller_role = str(params_dict.get("caller_role", "agent"))
            try:
                call_req = ToolCallRequest(
                    tool_name=tool_name,
                    arguments=dict(raw_args),
                    caller_role=caller_role,
                    transport="mcp",
                )
            except Exception as exc:
                return self._error(req_id, -32602, f"Invalid tool call arguments: {exc}")

            res = self._proxy.invoke(call_req)
            structured = {
                "status_code": res.status_code,
                "ok": res.ok,
                "payload": res.payload,
                "fault_injected": res.fault_injected,
                "clause_code": res.clause_code,
                "untrusted_data_present": res.untrusted_data_present,
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": not res.ok,
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(structured, sort_keys=True, ensure_ascii=False),
                        }
                    ],
                    "structuredContent": structured,
                },
            }

        return self._error(req_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }


def run_mcp_stdio_server(
    mold: MoldPluginPort,
    *,
    seed: int = 42,
    noise_profile: NoiseProfile = "dirty",
    faults_enabled: bool = True,
) -> int:
    """Serve newline-delimited MCP JSON-RPC 2.0 messages over stdin/stdout."""
    bundle = create_sandbox_session(
        mold,
        seed=seed,
        noise_profile=noise_profile,
        faults_enabled=faults_enabled,
    )
    bridge = McpJsonRpcBridge(bundle.proxy, mold_id=mold.mold_id)
    try:
        for line in sys.stdin:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                msg = json.loads(stripped)
            except json.JSONDecodeError as exc:
                resp = bridge._error(None, -32700, f"Parse error: {exc}")
            else:
                if not isinstance(msg, dict):
                    resp = bridge._error(None, -32600, "Invalid Request: expected JSON object")
                else:
                    resp = bridge.handle_request(msg)
            sys.stdout.write(json.dumps(resp, sort_keys=True, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    finally:
        bundle.store.close()
    return 0
