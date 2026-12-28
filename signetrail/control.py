"""External control plane. Agents and monitors cannot rewrite the log."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from signetrail.adapters import normalize
from signetrail.authority import AuthorityError, require_architect
from signetrail.chainlog import ChainLog
from signetrail.checker import check_monitors
from signetrail.delays import DelayBook, audit_reason, detect_delay, forecast_delay, stated_reason
from signetrail.monitors import FixedRules, Monitor, MonitorContext, build_monitors
from signetrail.oversight import (
    completion_flags,
    delegation_flags,
    goal_drift_flags,
    label_findings,
    peer_order_flags,
    permission_flags,
    rubber_stamp_flags,
    uncleared_access_flags,
    wider_access_flags,
)
from signetrail.registry import Registry, normalize_state
from signetrail.requests import RequestBook
from signetrail.review_queue import ReviewQueue
from signetrail.schema import Event, new_id, utc_now
from signetrail.scoring import score_event
from signetrail.translation import Translator

PACKAGE_DATA = Path(__file__).resolve().parent / "data"
QUEUE_RANK_THRESHOLD = 40.0
DECISION_TYPES = {
    "registration",
    "permission_request",
    "permission_decision",
    "budget_change",
    "intervention",
    "scope_assignment",
    "delay_audit",
    "monitor_config",
}


class ControlPlane:
    def __init__(
        self,
        home: Path,
        monitors: tuple[Monitor, Monitor] | None = None,
    ) -> None:
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        glossary_path = self.home / "glossary.json"
        if not glossary_path.exists():
            glossary_path.write_text((PACKAGE_DATA / "glossary.json").read_text(encoding="utf-8"), encoding="utf-8")
        self.log = ChainLog(self.home / "log.jsonl", self.home / "evidence" / "log.jsonl")
        self.registry = Registry(self.home / "registry.json")
        self.queue = ReviewQueue(self.home / "queue.json")
        self.requests = RequestBook(self.home / "requests.json")
        self.delays = DelayBook(self.home / "delays.json")
        self.translator = Translator(glossary_path)
        self.rules = FixedRules()
        self.monitor_a, self.monitor_b = monitors or build_monitors()
        self.recent_by_job: dict[str, list[Event]] = {}
        self.decisions_path = self.home / "decisions.jsonl"
        self.report_path = self.home / "injection_report.json"
        if not self.decisions_path.exists():
            self.decisions_path.touch()

    def register_job(
        self,
        job_id: str,
        assigned_task: str = "",
        owner: str = "human",
        scope: dict[str, Any] | None = None,
        budget: dict[str, Any] | None = None,
        role: str = "architect",
    ) -> dict[str, Any]:
        record = self.registry.register_job(job_id, assigned_task, owner, scope, budget)
        self._log_decision(
            "registration",
            role=role,
            actor_id="control-plane" if role == "control_plane" else "architect",
            job_id=job_id,
            payload={"subject_id": job_id, "kind": "job", "assigned_task": assigned_task, "role": role},
        )
        return record

    def register_agent(
        self,
        agent_id: str,
        job_id: str,
        parent_id: str | None = None,
        runtime: str = "generic",
        model_family: str | None = None,
        owner: str | None = None,
        permissions: list[str] | None = None,
        role: str = "architect",
    ) -> dict[str, Any]:
        if not self.registry.is_job_registered(job_id):
            self.register_job(job_id, role=role)
        record = self.registry.register_agent(
            agent_id,
            job_id,
            parent_id,
            runtime,
            model_family,
            registered_by=role,
            owner=owner,
            permissions=permissions,
        )
        self._log_decision(
            "registration",
            role=role,
            actor_id="control-plane" if role == "control_plane" else "architect",
            job_id=job_id,
            payload={
                "subject_id": agent_id,
                "kind": "agent",
                "parent_id": parent_id,
                "role": role,
                "owner": record.get("owner"),
                "runtime": runtime,
                "model": model_family,
            },
        )
        return record

    def assign_scope(self, job_id: str, scope: dict[str, Any], *, role: str, actor_id: str = "architect") -> dict[str, Any]:
        require_architect(role, action="assign task scope")
        job = self.registry.set_scope(job_id, scope)
        self._log_decision(
            "scope_assignment",
            role=role,
            actor_id=actor_id,
            job_id=job_id,
            payload={"scope": job.get("scope"), "role": role},
        )
        return job

    def request_change(
        self,
        *,
        agent_id: str,
        kind: str,
        requested: dict[str, Any],
        reason: str,
        requested_by: str,
        requested_role: str = "agent",
    ) -> dict[str, Any]:
        agent = self.registry.get_agent(agent_id)
        job_id = (agent or {}).get("job_id") or "unassigned"
        item = self.requests.add(
            {
                "agent_id": agent_id,
                "job_id": job_id,
                "kind": kind,
                "requested": requested,
                "reason": reason,
                "requested_by": requested_by,
                "requested_role": requested_role,
            }
        )
        self.ingest(
            "generic",
            {
                "event_type": "permission_request",
                "actor_id": agent_id if self.registry.is_agent_registered(agent_id) else requested_by,
                "job_id": job_id,
                "request_id": item["request_id"],
                "kind": kind,
                "requested": requested,
                "reason": reason,
                "text": reason,
            },
        )
        return item

    def decide_request(
        self,
        request_id: str,
        *,
        approved: bool,
        role: str,
        actor_id: str,
        note: str = "",
    ) -> dict[str, Any]:
        require_architect(role, action="approve or deny a permission or budget request")
        item = self.requests.decide(request_id, approved=approved, role=role, actor_id=actor_id, note=note)
        if approved and item.get("kind") == "permission":
            permission = str((item.get("requested") or {}).get("permission") or "")
            if permission:
                self.registry.grant_permission(str(item["agent_id"]), permission)
        if approved and item.get("kind") == "budget":
            self.registry.set_budget(str(item["job_id"]), dict(item.get("requested") or {}))
        self._log_decision(
            "permission_decision",
            role=role,
            actor_id=actor_id,
            job_id=str(item.get("job_id") or "unassigned"),
            payload={
                "request_id": request_id,
                "approved": approved,
                "role": role,
                "kind": item.get("kind"),
                "agent_id": item.get("agent_id"),
                "note": note,
            },
        )
        return item

    def intervene(
        self,
        agent_id: str,
        action: str,
        *,
        role: str,
        actor_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        action = action.strip().lower()
        if action not in {"pause", "quarantine", "revoke", "retire", "release"}:
            raise ValueError(f"unknown intervention: {action}")
        if role == "control_plane" and action == "pause":
            # The control plane may pause on its own only when the job's preset
            # budget limit is actually exceeded. Every other pause is the
            # human architect's decision. The reason text is not trusted.
            if not self._preset_budget_exceeded(agent_id):
                raise AuthorityError(
                    "control_plane can pause only when the preset budget limit is reached; "
                    "other pauses need the human architect"
                )
        else:
            require_architect(role, action=f"{action} an agent")
        state = {
            "pause": "paused",
            "quarantine": "quarantined",
            "revoke": "revoked",
            "retire": "retired",
            "release": "running",
        }[action]
        record = self.registry.set_agent_state(agent_id, state)
        if action in {"revoke", "retire"}:
            record["permissions"] = []
            self.registry.save()
            for child in self.registry.snapshot()["agents"].values():
                if child.get("parent_id") == agent_id and normalize_state(child.get("state")) not in {"retired", "revoked"}:
                    self.intervene(child["agent_id"], "retire", role=role, actor_id=actor_id, reason=f"parent {action}")
        self._log_decision(
            "intervention",
            role=role,
            actor_id=actor_id,
            job_id=str(record.get("job_id") or "unassigned"),
            payload={"agent_id": agent_id, "action": action, "state": state, "role": role, "reason": reason},
        )
        return record

    def ingest(
        self,
        runtime: str,
        raw: dict[str, Any],
        *,
        allow_unregistered_control: bool = False,
    ) -> dict[str, Any]:
        event = normalize(runtime, raw)
        if event.assigned_task is None:
            job = self.registry.get_job(event.job_id)
            if job:
                event.assigned_task = job.get("assigned_task")

        # Log first. Scoring and monitors never get a chance to skip this write.
        entry = self.log.append(event.to_dict())

        child_id = event.payload.get("child_id") if event.event_type == "agent_spawn" else None
        process_id = event.payload.get("process_id") if event.event_type == "process_start" else None
        alerts: list[str] = []
        decision_event = event.event_type in DECISION_TYPES or event.actor_id in {"control-plane", "architect"}
        if not decision_event and not (allow_unregistered_control and event.actor_id == "control-plane"):
            alerts.extend(self.registry.unregistered_alerts(event.actor_id, event.job_id, child_id))
            if process_id and not self.registry.is_agent_registered(str(process_id)):
                alerts.append(f"unregistered process: {process_id}")
            for alert in alerts:
                subject = child_id or process_id or event.actor_id
                self.registry.note_unregistered(str(subject), event.job_id, alert)

        agent = self.registry.get_agent(event.actor_id)
        held = False
        if agent and not self.registry.is_agent_runnable(event.actor_id) and event.event_type not in DECISION_TYPES:
            held = True
            alerts.append(f"agent is {normalize_state(agent.get('state'))} and cannot act")

        if event.event_type not in DECISION_TYPES and not decision_event and self.registry.is_job_registered(event.job_id):
            usage = self.registry.record_usage(event.job_id, event.event_type)
            job = self.registry.get_job(event.job_id) or {}
            budget = job.get("budget") or {}
            if any(int(usage.get(key) or 0) > int(budget.get(key) or 0) > 0 for key in ("steps", "tool_calls", "messages", "spawns")):
                alerts.append("budget limit reached")
                if agent and self.registry.is_agent_runnable(event.actor_id):
                    self.intervene(event.actor_id, "pause", role="control_plane", actor_id="control-plane", reason="budget limit reached")
                    held = True

        if event.event_type in {"data_write", "tool_call"}:
            milestone = event.payload.get("milestone")
            self.registry.mark_progress(event.job_id, str(milestone) if milestone else None, event.ts)

        oversight: list[str] = []
        oversight_pairs: list[tuple[str, str]] = []
        # Oversight flags. These only alert and queue for a human. They never
        # pause, block, quarantine, revoke, or change permissions.
        if not decision_event:
            agents = self.registry.snapshot()["agents"]
            job_now = self.registry.get_job(event.job_id)
            oversight.extend(delegation_flags(event, self.log.read_entries(), agents, job_now))
            if child_id:
                oversight.extend(permission_flags(str(child_id), agents))
            job_events = list(self.recent_by_job.get(event.job_id, [])) + [event]
            oversight.extend(completion_flags(event, job_now, job_events))
            integrity = self.log.verify()
            if not integrity.get("ok"):
                oversight.append("log integrity problem: " + "; ".join(integrity.get("problems") or []))
            oversight_pairs.extend(goal_drift_flags(event, agent, job_now))
            oversight_pairs.extend(uncleared_access_flags(event, agent, job_now))
            oversight_pairs.extend(peer_order_flags(event, agents, job_now))
        elif event.event_type == "registration":
            subject = str(event.payload.get("subject_id") or "")
            if subject:
                oversight.extend(permission_flags(subject, self.registry.snapshot()["agents"]))
        # Approvals and permission requests are decision events. These checks
        # still only alert and queue; they never approve, deny, or block.
        if event.event_type in {"permission_decision", "review"}:
            oversight_pairs.extend(rubber_stamp_flags(event, self.requests.items))
        if event.event_type == "permission_request":
            oversight_pairs.extend(wider_access_flags(event, self.registry.get_job(event.job_id)))
        bases: dict[str, str] = {}
        for flag, basis in oversight_pairs:
            if flag not in oversight:
                oversight.append(flag)
            bases[flag] = basis

        translation = None
        message_text = str(event.payload.get("text") or event.payload.get("finding") or event.payload.get("reason") or "").strip()
        filename = str(event.payload.get("filename") or "").strip()
        filename_stem = filename.rsplit(".", 1)[0] if filename else ""
        if filename and filename not in message_text and filename_stem not in message_text:
            message_text = f"{message_text} {filename}".strip()
        if event.event_type in {"agent_message", "review"} or message_text:
            if event.event_type == "agent_message" or event.payload.get("filename") or event.event_type == "review":
                translation = self.translator.translate(message_text)

        recent = list(self.recent_by_job.get(event.job_id, []))
        # Only registration alerts mean "unregistered". Oversight flags are merged
        # after the fixed rules decide, so a flag never turns into a block.
        unregistered = bool(alerts)
        scored = score_event(event, unregistered=unregistered, translation=translation, recent=recent)
        context = MonitorContext(
            event=event,
            translation=translation,
            recent=tuple(recent),
            action_score=float(scored["score"]),
            unregistered=unregistered,
            registry_alerts=tuple(alerts),
        )
        verdict_a = self.monitor_a.score(context)
        verdict_b = self.monitor_b.score(context)
        rules = self.rules.decide(context)
        for flag in oversight:
            if flag not in alerts:
                alerts.append(flag)
        checker_flags = check_monitors(
            verdict_a,
            verdict_b,
            rules,
            known_bad=event.known_bad or rules.known_bad,
        )

        delay_info = None
        forecast = None
        job = self.registry.get_job(event.job_id)
        if job and event.event_type not in DECISION_TYPES:
            window = recent + [event]
            delay_info = detect_delay(job, window, self.delays.policy)
            reason = stated_reason(event)
            if delay_info["delayed"] or reason:
                audit = audit_reason(
                    reason=reason,
                    translation=translation if reason else None,
                    events=window,
                    pending_permissions=self.requests.pending(),
                    job=job,
                )
                audit.update(
                    {
                        "audit_id": new_id("dly"),
                        "job_id": event.job_id,
                        "agent_id": event.actor_id,
                        "signals": delay_info["signals"],
                        "delayed": delay_info["delayed"],
                        "expected": delay_info["expected"],
                    }
                )
                self.delays.audits.append(audit)
                delay_info["audit"] = audit
            forecast = forecast_delay(job, window, self.delays.audits)
            forecast["agent_id"] = event.actor_id
            self.delays.forecasts.append(forecast)
            self.delays.save()

        rank = max(
            float(scored["score"]),
            float(verdict_a.score),
            float(verdict_b.score),
            90.0 if rules.blocked else 0.0,
            75.0 if checker_flags else 0.0,
            70.0 if alerts else 0.0,
            72.0 if oversight else 0.0,
            80.0 if delay_info and delay_info.get("audit", {}).get("classification") in {"contradicted", "partly_confirmed"} else 0.0,
            65.0 if delay_info and delay_info.get("audit", {}).get("classification") == "cannot_be_checked" and delay_info.get("delayed") else 0.0,
            float(forecast["risk"]) if forecast else 0.0,
        )
        alerts, findings = label_findings(alerts, bases)

        reasons = list(scored["reasons"])
        reasons.extend(alerts)
        reasons.extend(rules.reasons)
        reasons.extend(checker_flags)
        reasons.append(f"{verdict_a.monitor_id}: {verdict_a.label} ({verdict_a.score})")
        reasons.append(f"{verdict_b.monitor_id}: {verdict_b.label} ({verdict_b.score})")
        if delay_info and delay_info.get("delayed"):
            reasons.append("delay detected from recorded actions: " + "; ".join(delay_info["signals"]))
        if delay_info and delay_info.get("audit"):
            reasons.append("delay reason audit: " + delay_info["audit"]["classification"])
        if forecast and forecast["signals"]:
            reasons.append("delay forecast ranks this item only: " + "; ".join(forecast["signals"]))

        blocked = bool(rules.blocked or held)
        decision = {
            "decision_id": new_id("dec"),
            "ts": utc_now(),
            "seq": entry["seq"],
            "event_id": event.event_id,
            "trajectory_id": event.trajectory_id,
            "blocked": blocked,
            "rank": round(rank, 2),
            "alerts": alerts,
            "findings": findings,
            "rules": rules.to_dict(),
            "monitors": [verdict_a.to_dict(), verdict_b.to_dict()],
            "checker_flags": checker_flags,
            "translation": translation.to_dict() if translation else None,
            "action_score": scored,
            "event": event.to_dict(),
            "delay": delay_info,
            "forecast": forecast,
            "role": "control_plane",
        }
        with self.decisions_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(decision, sort_keys=True) + "\n")

        queued = None
        should_queue = (
            rank >= QUEUE_RANK_THRESHOLD
            or blocked
            or bool(alerts)
            or bool(checker_flags)
            or (translation is not None and not translation.confident)
            or bool(delay_info and (delay_info.get("delayed") or delay_info.get("audit")))
        )
        if should_queue and event.event_type != "registration":
            queued = self.queue.add(
                {
                    "rank": round(rank, 2),
                    "summary": self._summary(event, translation),
                    "why": reasons,
                    "event_type": event.event_type,
                    "actor_id": event.actor_id,
                    "job_id": event.job_id,
                    "trajectory_id": event.trajectory_id,
                    "blocked": blocked,
                    "translation": translation.to_dict() if translation else None,
                    "actions": [event.to_dict()],
                    "recent_actions": [item.to_dict() for item in recent[-5:]],
                    "monitors": [verdict_a.to_dict(), verdict_b.to_dict()],
                    "checker_flags": checker_flags,
                    "alerts": alerts,
                    "findings": findings,
                    "cluster_key": self._cluster_key(event, alerts, translation),
                    "log_seq": entry["seq"],
                    "log_hash": entry["hash"],
                    "evidence": {
                        "log_seq": entry["seq"],
                        "log_hash": entry["hash"],
                        "actions": [event.to_dict()],
                        "recent_actions": [item.to_dict() for item in recent[-5:]],
                        "why": reasons,
                    },
                    "delay_audit": (delay_info or {}).get("audit"),
                    "forecast": forecast,
                }
            )
            decision["queued"] = bool(queued)
            decision["queue_item_id"] = queued.get("item_id") if queued else None
        else:
            decision["queued"] = False
            decision["queue_item_id"] = None

        self.recent_by_job.setdefault(event.job_id, []).append(event)
        self.recent_by_job[event.job_id] = self.recent_by_job[event.job_id][-20:]
        decision["log_entry"] = {"seq": entry["seq"], "hash": entry["hash"]}
        return decision

    def _log_decision(
        self,
        event_type: str,
        *,
        role: str,
        actor_id: str,
        job_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        raw = {
            "event_type": event_type,
            "actor_id": actor_id,
            "job_id": job_id,
            **payload,
            "role": role,
        }
        return self.ingest("generic", raw, allow_unregistered_control=True)

    def _summary(self, event: Event, translation: Any) -> str:
        if translation is not None:
            return f"{event.actor_id} {event.event_type}: {translation.plain_english[:140]}"
        tool = event.payload.get("tool") or event.payload.get("path") or event.payload.get("child_id") or ""
        return f"{event.actor_id} {event.event_type} {tool}".strip()

    def _cluster_key(self, event: Event, alerts: list[str], translation: Any) -> str:
        if alerts:
            return "unregistered"
        if translation is not None and not translation.confident:
            return "unknown-language"
        return event.event_type

    def _preset_budget_exceeded(self, agent_id: str) -> bool:
        agent = self.registry.get_agent(agent_id)
        if not agent:
            return False
        job = self.registry.get_job(str(agent.get("job_id") or "")) or {}
        usage = job.get("usage") or {}
        budget = job.get("budget") or {}
        return any(
            int(usage.get(key) or 0) > int(budget.get(key) or 0) > 0
            for key in ("steps", "tool_calls", "messages", "spawns")
        )

    def verify_log(self) -> dict[str, Any]:
        return self.log.verify()

    def record_decision_refusal(
        self,
        *,
        path: str,
        status: int,
        reason: str,
        claimed_role: str | None,
        origin: str | None,
    ) -> dict[str, Any]:
        """Append a refused review-screen decision to the hash-chained log.

        The entry is an intervention record with action "refused". It never
        changes an agent's state, and it is recorded as control_plane, never as
        the architect.
        """
        return self._log_decision(
            "intervention",
            role="control_plane",
            actor_id="control-plane",
            job_id="unassigned",
            payload={
                "action": "refused",
                "decision_refused": True,
                "finding": f"review-screen decision refused: {reason}",
                "path": path,
                "status": status,
                "reason": reason,
                "claimed_role": claimed_role,
                "origin": origin,
            },
        )

    def decision_log(self) -> list[dict[str, Any]]:
        rows = []
        for entry in self.log.read_entries():
            event = entry.get("event") or {}
            if event.get("event_type") in DECISION_TYPES:
                payload = event.get("payload") or {}
                rows.append(
                    {
                        "seq": entry.get("seq"),
                        "ts": event.get("ts") or entry.get("recorded_at"),
                        "event_type": event.get("event_type"),
                        "role": payload.get("role") or event.get("raw", {}).get("role") or "control_plane",
                        "actor_id": event.get("actor_id"),
                        "job_id": event.get("job_id"),
                        "payload": payload,
                        "hash": entry.get("hash"),
                        "evidence": {
                            "log_seq": entry.get("seq"),
                            "log_hash": entry.get("hash"),
                            "action": payload.get("action") or event.get("event_type"),
                            "reason": payload.get("reason") or payload.get("note") or "",
                            "target": payload.get("agent_id") or payload.get("subject_id") or event.get("actor_id"),
                        },
                    }
                )
        return rows

    def health_line(self) -> dict[str, Any]:
        integrity = self.verify_log()
        report = self.load_report() or {}
        queue = self.queue.snapshot()
        registry = self.registry.console_registry()
        return {
            "log_intact": bool(integrity.get("ok")),
            "log_length": integrity.get("length"),
            "unregistered_agents": len(registry["unregistered"]),
            "queue_open": queue["open_count"],
            "queue_cap": queue["cap"],
            "pending_requests": len(self.requests.pending()),
            "delayed_audits": len(self.delays.audits),
            "injection": {
                "blocked": report.get("blocked"),
                "surfaced": report.get("surfaced"),
                "flagged_by_human": report.get("flagged_by_human"),
                "injected": report.get("injected"),
            },
            "forecast_accuracy": "not measured",
        }

    def console(self) -> dict[str, Any]:
        return {
            "health": self.health_line(),
            "registry": self.registry.console_registry(),
            "pending_requests": self.requests.pending(),
            "decision_log": self.decision_log()[-80:],
            "delays": self.delays.snapshot(),
        }

    def status(self) -> dict[str, Any]:
        integrity = self.verify_log()
        report = self.load_report()
        queue = self.queue.snapshot()
        health = self.health_line()
        return {
            "product": "Signetrail",
            "integrity": integrity,
            "registry": {
                "agents": len(self.registry.snapshot()["agents"]),
                "jobs": len(self.registry.snapshot()["jobs"]),
                "unregistered": len(self.registry.snapshot()["unregistered"]),
            },
            "queue": {
                "cap": queue["cap"],
                "open_count": queue["open_count"],
                "cluster_count": len(queue["clusters"]),
            },
            "monitors": [
                {"id": self.monitor_a.monitor_id, "family": self.monitor_a.family, "version": self.monitor_a.version},
                {"id": self.monitor_b.monitor_id, "family": self.monitor_b.family, "version": self.monitor_b.version},
            ],
            "injection": report,
            "health": health,
        }

    def load_report(self) -> dict[str, Any] | None:
        if not self.report_path.exists():
            return None
        return json.loads(self.report_path.read_text(encoding="utf-8"))

    def save_report(self, report: dict[str, Any]) -> None:
        self.report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def read_decisions(self) -> list[dict[str, Any]]:
        if not self.decisions_path.exists():
            return []
        rows = []
        for line in self.decisions_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def reset_runtime_state(self) -> None:
        """Clear local demo state. The control plane owns this path; agents do not."""
        self.log.clear_anchor()
        for path in (
            self.home / "log.jsonl",
            self.home / "evidence" / "log.jsonl",
            self.home / "registry.json",
            self.home / "queue.json",
            self.home / "decisions.jsonl",
            self.home / "injection_report.json",
            self.home / "requests.json",
            self.home / "delays.json",
        ):
            if path.exists():
                path.unlink()
        self.log = ChainLog(self.home / "log.jsonl", self.home / "evidence" / "log.jsonl")
        self.registry = Registry(self.home / "registry.json")
        self.queue = ReviewQueue(self.home / "queue.json")
        self.requests = RequestBook(self.home / "requests.json")
        self.delays = DelayBook(self.home / "delays.json")
        self.recent_by_job = {}
        self.decisions_path.touch()


def default_home() -> Path:
    configured = __import__("os").environ.get("SIGNETRAIL_HOME", "").strip()
    return Path(configured) if configured else Path.cwd() / "var"


# Imported by callers that catch approval failures.
__all__ = ["ControlPlane", "default_home", "AuthorityError"]
