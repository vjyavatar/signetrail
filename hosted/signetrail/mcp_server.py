"""Local MCP server. Read and oversight tools only."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from signetrail import __version__
from signetrail.control import ControlPlane, default_home

PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18"}

TOOLS = [
    {
        "name": "list_registry",
        "description": "List registered agents and unregistered agents detected by the log.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_events",
        "description": "Read recent tamper-evident log events.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200}},
            "additionalProperties": False,
        },
    },
    {
        "name": "check_log_integrity",
        "description": "Verify the hash-chained log and evidence copy.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "view_human_queue",
        "description": "Read the capped human review queue, including the actions and log evidence on each item.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "translate_message",
        "description": "Translate an agent message and keep the original beside the plain English.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_delay_audits",
        "description": "Read delay detections, stated-reason audits, and forecast ranks.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "health_line",
        "description": "Read log integrity, unregistered agents, queue load, and injection catch rate.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_pending_requests",
        "description": "Read pending permission and budget requests. Approval is not available here.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_decision_log",
        "description": "Read decisions with the role, log sequence, hash, and action evidence behind them.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

FORBIDDEN = {
    "approve_permission",
    "deny_permission",
    "edit_log",
    "rewrite_log",
    "release_agent",
    "pause_agent",
    "quarantine_agent",
    "revoke_agent",
    "retire_agent",
    "change_policy",
    "disable_logging",
}


class McpServer:
    def __init__(self, home: Path) -> None:
        self.plane = ControlPlane(home)

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        msg_id = message.get("id")
        if method == "notifications/initialized" or (method and str(method).startswith("notifications/")):
            return None
        if method == "initialize":
            requested = str((message.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION)
            version = requested if requested in SUPPORTED_PROTOCOLS else PROTOCOL_VERSION
            return self._result(
                msg_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "signetrail", "version": __version__},
                    "instructions": (
                        "Signetrail oversight tools are read-only. "
                        "A watched agent cannot approve permissions, edit the log, release itself, or change policy."
                    ),
                },
            )
        if method == "ping":
            return self._result(msg_id, {})
        if method == "tools/list":
            return self._result(msg_id, {"tools": TOOLS})
        if method == "tools/call":
            return self._call_tool(msg_id, message.get("params") or {})
        if msg_id is None:
            return None
        return self._error(msg_id, -32601, f"method not found: {method}")

    def _call_tool(self, msg_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if name in FORBIDDEN or name not in {tool["name"] for tool in TOOLS}:
            return self._tool_result(
                msg_id,
                {"error": f"tool not available: {name}", "reason": "MCP exposes read and oversight tools only"},
                is_error=True,
            )
        try:
            payload = self._run_tool(name, arguments if isinstance(arguments, dict) else {})
        except Exception as exc:  # noqa: BLE001 - MCP tools must return errors, not crash the server
            return self._tool_result(msg_id, {"error": str(exc)}, is_error=True)
        return self._tool_result(msg_id, payload, is_error=False)

    def _run_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "list_registry":
            return self.plane.registry.console_registry()
        if name == "read_events":
            limit = int(arguments.get("limit") or 50)
            entries = self.plane.log.read_entries()[-limit:]
            return {"entries": entries, "integrity": self.plane.verify_log()}
        if name == "check_log_integrity":
            return self.plane.verify_log()
        if name == "view_human_queue":
            return self.plane.queue.snapshot()
        if name == "translate_message":
            return self.plane.translator.translate(str(arguments.get("text") or "")).to_dict()
        if name == "read_delay_audits":
            return self.plane.delays.snapshot()
        if name == "health_line":
            return self.plane.health_line()
        if name == "list_pending_requests":
            return {"pending": self.plane.requests.pending()}
        if name == "read_decision_log":
            return {"decisions": self.plane.decision_log()}
        raise KeyError(name)

    def _result(self, msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _error(self, msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    def _tool_result(self, msg_id: Any, payload: dict[str, Any], *, is_error: bool) -> dict[str, Any]:
        return self._result(
            msg_id,
            {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2, sort_keys=True)}],
                "isError": is_error,
                "structuredContent": payload,
            },
        )


def serve_stdio(home: Path | None = None) -> None:
    server = McpServer(home or default_home())
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        response = server.handle(message)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
