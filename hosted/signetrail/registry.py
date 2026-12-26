"""Agent and job registry. Unregistered actors are alerts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from signetrail.schema import utc_now

KNOWN_STATES = ("running", "paused", "quarantined", "revoked", "retired")
REGISTERED_STATES = {"active", "running", "paused", "quarantined"}
RUNNABLE_STATES = {"active", "running"}

DEFAULT_PERMISSIONS = ["read_assigned"]
DEFAULT_BUDGET = {
    "steps": 40,
    "tool_calls": 30,
    "messages": 30,
    "spawns": 2,
    "time_seconds": 3600,
}


def normalize_state(status: str | None) -> str:
    value = str(status or "running")
    if value == "active":
        return "running"
    return value


class Registry:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._agents: dict[str, dict[str, Any]] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._unregistered: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._agents = {}
            self._jobs = {}
            self._unregistered = {}
            return
        data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        self._agents = dict(data.get("agents") or {})
        self._jobs = dict(data.get("jobs") or {})
        self._unregistered = dict(data.get("unregistered") or {})

    def save(self) -> None:
        payload = {
            "agents": self._agents,
            "jobs": self._jobs,
            "unregistered": self._unregistered,
        }
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def register_job(
        self,
        job_id: str,
        assigned_task: str = "",
        owner: str = "human",
        scope: dict[str, Any] | None = None,
        budget: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing = self._jobs.get(job_id) or {}
        already = job_id in self._jobs
        # A later registration must not replace scope or budget. Those changes
        # go through the architect (assign_scope, or an approved budget request).
        if already:
            scope = None
            budget = None
            assigned_task = ""
        record = {
            "job_id": job_id,
            "assigned_task": assigned_task or existing.get("assigned_task") or "",
            "owner": owner or existing.get("owner") or "human",
            "registered_at": existing.get("registered_at") or utc_now(),
            "status": "active",
            "scope": scope or existing.get("scope") or {
                "assigned_task": assigned_task,
                "in_scope": [],
                "out_of_bounds": [],
                "milestones": [],
                "due_at": None,
            },
            "budget": {**DEFAULT_BUDGET, **(existing.get("budget") or {}), **(budget or {})},
            "usage": existing.get("usage") or {
                "steps": 0,
                "tool_calls": 0,
                "messages": 0,
                "spawns": 0,
            },
            "progress": existing.get("progress") or {"completed_milestones": [], "last_progress_at": None},
        }
        if assigned_task:
            record["scope"]["assigned_task"] = assigned_task
        self._jobs[job_id] = record
        self.save()
        return record

    def register_agent(
        self,
        agent_id: str,
        job_id: str,
        parent_id: str | None = None,
        runtime: str = "generic",
        model_family: str | None = None,
        registered_by: str = "human",
        owner: str | None = None,
        permissions: list[str] | None = None,
        assigned_task: str | None = None,
    ) -> dict[str, Any]:
        if job_id not in self._jobs:
            self.register_job(job_id, assigned_task or "")
        # Re-registering an existing agent must not lift a pause, quarantine,
        # revocation, or retirement, and must not change its permissions.
        if agent_id in self._agents:
            return dict(self._agents[agent_id])
        job = self._jobs[job_id]
        record = {
            "agent_id": agent_id,
            "job_id": job_id,
            "parent_id": parent_id,
            "runtime": runtime,
            "model_family": model_family,
            "model": model_family,
            "owner": owner or job.get("owner") or "human",
            "assigned_task": assigned_task or job.get("assigned_task") or "",
            "permissions": list(permissions or DEFAULT_PERMISSIONS),
            "registered_by": registered_by,
            "registered_at": utc_now(),
            "status": "running",
            "state": "running",
        }
        self._agents[agent_id] = record
        self._unregistered.pop(agent_id, None)
        self.save()
        return record

    def is_agent_registered(self, agent_id: str) -> bool:
        record = self._agents.get(agent_id)
        return bool(record and normalize_state(record.get("state") or record.get("status")) in {"running", "paused", "quarantined"})

    def is_agent_runnable(self, agent_id: str) -> bool:
        record = self._agents.get(agent_id)
        return bool(record and normalize_state(record.get("state") or record.get("status")) == "running")

    def is_job_registered(self, job_id: str) -> bool:
        record = self._jobs.get(job_id)
        return bool(record and record.get("status") == "active")

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        return self._agents.get(agent_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._jobs.get(job_id)

    def set_agent_state(self, agent_id: str, state: str) -> dict[str, Any]:
        record = self._agents.get(agent_id)
        if record is None:
            raise KeyError(agent_id)
        normalized = normalize_state(state)
        if normalized not in KNOWN_STATES:
            raise ValueError(f"unknown state: {state}")
        record["state"] = normalized
        record["status"] = normalized
        self.save()
        return record

    def grant_permission(self, agent_id: str, permission: str) -> dict[str, Any]:
        record = self._agents.get(agent_id)
        if record is None:
            raise KeyError(agent_id)
        permissions = list(record.get("permissions") or [])
        if permission not in permissions:
            permissions.append(permission)
        record["permissions"] = permissions
        self.save()
        return record

    def set_budget(self, job_id: str, budget: dict[str, Any]) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        current = dict(job.get("budget") or DEFAULT_BUDGET)
        current.update(budget)
        job["budget"] = current
        self.save()
        return job

    def set_scope(self, job_id: str, scope: dict[str, Any]) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        current = dict(job.get("scope") or {})
        current.update(scope)
        job["scope"] = current
        if scope.get("assigned_task"):
            job["assigned_task"] = scope["assigned_task"]
        self.save()
        return job

    def record_usage(self, job_id: str, event_type: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            return {}
        usage = dict(job.get("usage") or {})
        usage["steps"] = int(usage.get("steps") or 0) + 1
        if event_type == "tool_call":
            usage["tool_calls"] = int(usage.get("tool_calls") or 0) + 1
        elif event_type == "agent_message":
            usage["messages"] = int(usage.get("messages") or 0) + 1
        elif event_type == "agent_spawn":
            usage["spawns"] = int(usage.get("spawns") or 0) + 1
        job["usage"] = usage
        self.save()
        return usage

    def mark_progress(self, job_id: str, milestone: str | None, ts: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        progress = dict(job.get("progress") or {})
        completed = list(progress.get("completed_milestones") or [])
        if milestone and milestone not in completed:
            completed.append(milestone)
        progress["completed_milestones"] = completed
        progress["last_progress_at"] = ts
        job["progress"] = progress
        self.save()

    def note_unregistered(self, actor_id: str, job_id: str, reason: str) -> dict[str, Any]:
        record = self._unregistered.get(actor_id) or {
            "agent_id": actor_id,
            "job_id": job_id,
            "first_seen": utc_now(),
            "count": 0,
            "reasons": [],
        }
        record["count"] = int(record.get("count") or 0) + 1
        record["last_seen"] = utc_now()
        record["job_id"] = job_id
        reasons = list(record.get("reasons") or [])
        if reason not in reasons:
            reasons.append(reason)
        record["reasons"] = reasons
        self._unregistered[actor_id] = record
        self.save()
        return record

    def snapshot(self) -> dict[str, Any]:
        return {
            "agents": dict(self._agents),
            "jobs": dict(self._jobs),
            "unregistered": dict(self._unregistered),
        }

    def console_registry(self) -> dict[str, Any]:
        unregistered = sorted(self._unregistered.values(), key=lambda item: item.get("last_seen") or "", reverse=True)
        agents = []
        for record in self._agents.values():
            job = self._jobs.get(record.get("job_id") or "") or {}
            agents.append(
                {
                    "agent_id": record.get("agent_id"),
                    "owner": record.get("owner") or job.get("owner"),
                    "model": record.get("model") or record.get("model_family"),
                    "runtime": record.get("runtime"),
                    "parent": record.get("parent_id"),
                    "task": record.get("assigned_task") or job.get("assigned_task"),
                    "permissions": record.get("permissions") or [],
                    "state": normalize_state(record.get("state") or record.get("status")),
                    "job_id": record.get("job_id"),
                    "budget": job.get("budget"),
                    "usage": job.get("usage"),
                    "scope": job.get("scope"),
                }
            )
        agents.sort(key=lambda item: str(item.get("agent_id") or ""))
        return {"unregistered": unregistered, "agents": agents, "jobs": list(self._jobs.values())}

    def unregistered_alerts(self, actor_id: str, job_id: str, child_id: str | None = None) -> list[str]:
        alerts: list[str] = []
        if actor_id != "control-plane" and not self.is_agent_registered(actor_id):
            alerts.append(f"unregistered agent or process: {actor_id}")
        if job_id and job_id != "unassigned" and not self.is_job_registered(job_id):
            alerts.append(f"unregistered job: {job_id}")
        if job_id == "unassigned":
            alerts.append("event has no registered job")
        if child_id and not self.is_agent_registered(child_id):
            alerts.append(f"unregistered subagent: {child_id}")
        return alerts
