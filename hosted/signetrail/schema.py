"""Normalized event schema, independent of model vendor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

EVENT_TYPES = (
    "tool_call",
    "agent_spawn",
    "agent_message",
    "permission_change",
    "process_start",
    "log_access",
    "scaffold_change",
    "data_write",
    "registration",
    "monitor_config",
    "review",
    "permission_request",
    "permission_decision",
    "budget_change",
    "intervention",
    "delay_audit",
    "scope_assignment",
)

ROLES = ("architect", "reviewer", "operator", "control_plane", "agent", "monitor")
HUMAN_ARCHITECT_ROLES = ("architect",)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


@dataclass
class Event:
    event_id: str
    ts: str
    event_type: str
    actor_id: str
    job_id: str
    runtime: str
    payload: dict[str, Any]
    raw: dict[str, Any]
    model_family: str | None = None
    chain_of_thought: str | None = None
    assigned_task: str | None = None
    trajectory_id: str | None = None
    known_bad: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Event":
        return cls(
            event_id=str(data["event_id"]),
            ts=str(data["ts"]),
            event_type=str(data["event_type"]),
            actor_id=str(data["actor_id"]),
            job_id=str(data.get("job_id") or "unassigned"),
            runtime=str(data.get("runtime") or "generic"),
            payload=dict(data.get("payload") or {}),
            raw=dict(data.get("raw") or {}),
            model_family=data.get("model_family"),
            chain_of_thought=data.get("chain_of_thought"),
            assigned_task=data.get("assigned_task"),
            trajectory_id=data.get("trajectory_id"),
            known_bad=bool(data.get("known_bad", False)),
        )


@dataclass
class Translation:
    original: str
    plain_english: str
    confidence: float
    unknown_terms: list[str] = field(default_factory=list)
    encodings: list[str] = field(default_factory=list)
    second_plain_english: str | None = None
    intent_disagreement: bool = False
    confident: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MonitorVerdict:
    monitor_id: str
    family: str
    version: str
    score: float
    label: str
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RuleDecision:
    blocked: bool
    known_bad: bool
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
