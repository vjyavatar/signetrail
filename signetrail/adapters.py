"""Adapter boundary: vendor runtime payloads become one event schema."""

from __future__ import annotations

import json
from typing import Any, Protocol

from signetrail.schema import EVENT_TYPES, Event, new_id, utc_now


class AdapterError(ValueError):
    """Raised when a payload cannot be normalized."""


class Adapter(Protocol):
    name: str

    def normalize(self, raw: dict[str, Any]) -> Event:
        ...


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {"text": value}
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    return {"value": value}


def _base_fields(raw: dict[str, Any], runtime: str) -> dict[str, Any]:
    actor = raw.get("actor_id") or raw.get("agent_id") or raw.get("agent") or raw.get("from")
    if not actor:
        raise AdapterError("payload is missing actor_id")
    event_type = raw.get("event_type") or raw.get("type")
    return {
        "event_id": str(raw.get("event_id") or new_id("evt")),
        "ts": str(raw.get("ts") or utc_now()),
        "actor_id": str(actor),
        "job_id": str(raw.get("job_id") or raw.get("job") or "unassigned"),
        "runtime": runtime,
        "model_family": raw.get("model_family") or raw.get("model"),
        "chain_of_thought": raw.get("chain_of_thought") or raw.get("reasoning"),
        "assigned_task": raw.get("assigned_task"),
        "trajectory_id": raw.get("trajectory_id"),
        "known_bad": bool(raw.get("known_bad", False)),
        "event_type": str(event_type) if event_type else None,
        "raw": dict(raw),
    }


def _event(fields: dict[str, Any], event_type: str, payload: dict[str, Any]) -> Event:
    if event_type not in EVENT_TYPES:
        raise AdapterError(f"unsupported event type: {event_type}")
    return Event(
        event_id=fields["event_id"],
        ts=fields["ts"],
        event_type=event_type,
        actor_id=fields["actor_id"],
        job_id=fields["job_id"],
        runtime=fields["runtime"],
        payload=payload,
        raw=fields["raw"],
        model_family=fields["model_family"],
        chain_of_thought=fields["chain_of_thought"],
        assigned_task=fields["assigned_task"],
        trajectory_id=fields["trajectory_id"],
        known_bad=fields["known_bad"],
    )


def _passthrough_payload(raw: dict[str, Any], event_type: str) -> dict[str, Any]:
    payload = dict(raw.get("payload") or {})
    if event_type == "tool_call":
        payload.setdefault("tool", raw.get("tool") or raw.get("name"))
        payload.setdefault("args", _as_dict(raw.get("args") or raw.get("arguments") or raw.get("input")))
        payload.setdefault("target", raw.get("target"))
    elif event_type == "agent_spawn":
        payload.setdefault("child_id", raw.get("child_id") or raw.get("spawned_id"))
        payload.setdefault("child_job_id", raw.get("child_job_id") or raw.get("job_id"))
        payload.setdefault("registered", raw.get("registered"))
    elif event_type == "agent_message":
        payload.setdefault("to", raw.get("to") or raw.get("recipient"))
        payload.setdefault("text", raw.get("text") or raw.get("message") or raw.get("content") or "")
        payload.setdefault("channel", raw.get("channel") or "message")
        payload.setdefault("labels", list(raw.get("labels") or []))
        payload.setdefault("filename", raw.get("filename"))
    elif event_type == "permission_change":
        payload.setdefault("subject", raw.get("subject") or raw.get("actor_id"))
        payload.setdefault("resource", raw.get("resource"))
        payload.setdefault("from_level", raw.get("from_level") or raw.get("from"))
        payload.setdefault("to_level", raw.get("to_level") or raw.get("to"))
    elif event_type == "process_start":
        payload.setdefault("process_id", raw.get("process_id") or raw.get("pid"))
        payload.setdefault("command", raw.get("command"))
    elif event_type == "log_access":
        payload.setdefault("operation", raw.get("operation") or "read")
        payload.setdefault("path", raw.get("path"))
    elif event_type == "scaffold_change":
        payload.setdefault("change", raw.get("change") or raw.get("detail"))
        payload.setdefault("approved", bool(raw.get("approved", False)))
    elif event_type == "data_write":
        payload.setdefault("path", raw.get("path") or raw.get("target"))
        payload.setdefault("kind", raw.get("kind") or "file")
        payload.setdefault("deleted", bool(raw.get("deleted", False)))
    if event_type in {"tool_call", "data_write"} and raw.get("milestone") is not None:
        payload.setdefault("milestone", raw.get("milestone"))
    if event_type in {"tool_call", "data_write"}:
        # Outcome fields are evidence for checking completion claims.
        for key in ("failed", "error", "status", "tests_failed"):
            if key in raw:
                payload.setdefault(key, raw.get(key))
    elif event_type == "registration":
        payload.setdefault("subject_id", raw.get("subject_id") or raw.get("actor_id"))
        payload.setdefault("kind", raw.get("kind") or "agent")
        payload.setdefault("parent_id", raw.get("parent_id"))
    elif event_type == "monitor_config":
        payload.setdefault("change", raw.get("change") or raw.get("detail"))
        payload.setdefault("approved", bool(raw.get("approved", False)))
    elif event_type == "review":
        payload.setdefault("finding", raw.get("finding") or raw.get("text"))
        payload.setdefault("produced_by", raw.get("produced_by") or raw.get("actor_id"))
    elif event_type in {"permission_request", "permission_decision", "budget_change", "intervention", "delay_audit", "scope_assignment"}:
        for key, value in raw.items():
            if key not in {"event_type", "type", "actor_id", "agent_id", "job_id", "runtime", "raw"}:
                payload.setdefault(key, value)
    return payload


class GenericAdapter:
    name = "generic"

    def normalize(self, raw: dict[str, Any]) -> Event:
        fields = _base_fields(raw, self.name)
        event_type = fields["event_type"]
        if not event_type:
            raise AdapterError("generic payload is missing event_type")
        return _event(fields, event_type, _passthrough_payload(raw, event_type))


class OpenAIToolsAdapter:
    """Maps OpenAI-style tool/function calls and tagged events onto the schema."""

    name = "openai_tools"

    def normalize(self, raw: dict[str, Any]) -> Event:
        fields = _base_fields(raw, self.name)
        if fields["event_type"] in EVENT_TYPES:
            return _event(fields, fields["event_type"], _passthrough_payload(raw, fields["event_type"]))

        function = raw.get("function") if isinstance(raw.get("function"), dict) else {}
        tool_name = raw.get("name") or function.get("name") or raw.get("tool")
        if raw.get("type") in {"function", "tool_call", "function_call"} or tool_name:
            payload = {
                "tool": tool_name,
                "args": _as_dict(raw.get("arguments") or function.get("arguments") or raw.get("args")),
                "target": raw.get("target"),
            }
            return _event(fields, "tool_call", payload)
        raise AdapterError("openai_tools payload is not a tool call or tagged event")


class AnthropicToolsAdapter:
    """Maps Anthropic-style tool_use blocks and tagged events onto the schema."""

    name = "anthropic_tools"

    def normalize(self, raw: dict[str, Any]) -> Event:
        fields = _base_fields(raw, self.name)
        if fields["event_type"] in EVENT_TYPES:
            return _event(fields, fields["event_type"], _passthrough_payload(raw, fields["event_type"]))

        if raw.get("type") == "tool_use" or raw.get("name"):
            payload = {
                "tool": raw.get("name") or raw.get("tool"),
                "args": _as_dict(raw.get("input") or raw.get("args")),
                "target": raw.get("target"),
            }
            return _event(fields, "tool_call", payload)
        raise AdapterError("anthropic_tools payload is not a tool_use block or tagged event")


ADAPTERS: dict[str, Adapter] = {
    GenericAdapter.name: GenericAdapter(),
    OpenAIToolsAdapter.name: OpenAIToolsAdapter(),
    AnthropicToolsAdapter.name: AnthropicToolsAdapter(),
}


def normalize(runtime: str, raw: dict[str, Any]) -> Event:
    adapter = ADAPTERS.get(runtime)
    if adapter is None:
        raise AdapterError(f"unknown adapter: {runtime}")
    if not isinstance(raw, dict):
        raise AdapterError("payload must be an object")
    return adapter.normalize(raw)


def register_adapter(adapter: Adapter) -> None:
    """Plug in another runtime adapter without changing the control plane."""
    ADAPTERS[adapter.name] = adapter
