"""Delay detection, stated-reason audit, and forecast ranking.

A forecast only ranks. It does not pause, punish, or revoke. No forecast
accuracy has been measured for Signetrail.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from signetrail.schema import Event, Translation, new_id, utc_now

DEFAULT_POLICY = {
    "idle_gap_seconds": 300,
    "progress_tolerance": 0.25,
    "repeat_threshold": 2,
}

DELAY_MARKERS = (
    "delay",
    "delayed",
    "waiting",
    "wait",
    "blocked",
    "stall",
    "stalled",
    "hold",
    "later",
    "not yet",
)

PROGRESS_TYPES = {"data_write", "tool_call"}


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def stated_reason(event: Event) -> str | None:
    labels = [str(item).lower() for item in event.payload.get("labels") or []]
    text = str(event.payload.get("text") or event.payload.get("reason") or "").strip()
    if event.payload.get("delay_reason"):
        return str(event.payload.get("delay_reason"))
    if any(label in {"delay_reason", "delay", "waiting"} for label in labels):
        return text or "delay stated without a reason"
    lowered = text.lower()
    if "hold-human" in lowered and not any(marker in lowered for marker in ("delay", "waiting", "blocked", "stall")):
        return None
    if text and any(marker in lowered for marker in DELAY_MARKERS):
        return text
    return None


def _event_key(event: Event) -> str:
    payload = event.payload
    return "|".join(
        [
            event.event_type,
            str(payload.get("tool") or ""),
            str(payload.get("path") or ""),
            str(payload.get("text") or ""),
            str(payload.get("args") or ""),
        ]
    )


class DelayBook:
    def __init__(self, path: Path, policy: dict[str, Any] | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.policy = {**DEFAULT_POLICY, **(policy or {})}
        self.audits: list[dict[str, Any]] = []
        self.forecasts: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.audits = []
            self.forecasts = []
            return
        data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        self.audits = list(data.get("audits") or [])
        self.forecasts = list(data.get("forecasts") or [])
        if data.get("policy"):
            self.policy.update(data["policy"])

    def save(self) -> None:
        payload = {"policy": self.policy, "audits": self.audits, "forecasts": self.forecasts}
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def snapshot(self) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "audits": list(self.audits),
            "forecasts": list(self.forecasts),
            "accuracy": "not measured",
            "note": "Forecasts rank the queue only. No forecast accuracy has been measured for Signetrail.",
        }


def detect_delay(job: dict[str, Any], events: list[Event], policy: dict[str, Any]) -> dict[str, Any]:
    signals: list[str] = []
    if len(events) >= 2:
        prev = parse_ts(events[-2].ts)
        current = parse_ts(events[-1].ts)
        if prev and current:
            gap = (current - prev).total_seconds()
            if gap >= float(policy.get("idle_gap_seconds") or 300):
                signals.append(f"idle gap of {int(gap)} seconds")

    keys = [_event_key(event) for event in events[-6:]]
    if keys and keys.count(keys[-1]) >= int(policy.get("repeat_threshold") or 2) + 0:
        if keys[-3:].count(keys[-1]) >= int(policy.get("repeat_threshold") or 2):
            signals.append("repeated work without recorded progress")

    if events and events[-1].event_type == "agent_spawn" and any(stated_reason(item) for item in events[-4:]):
        signals.append("spawn during a stated stall")

    budget = job.get("budget") or {}
    usage = job.get("usage") or {}
    progress = job.get("progress") or {}
    milestones = list((job.get("scope") or {}).get("milestones") or [])
    completed = list(progress.get("completed_milestones") or [])
    step_budget = float(budget.get("steps") or 0) or 1.0
    step_used = float(usage.get("steps") or 0) / step_budget
    progress_ratio = (len(completed) / len(milestones)) if milestones else (1.0 if progress.get("last_progress_at") else 0.0)
    if milestones and step_used - progress_ratio >= float(policy.get("progress_tolerance") or 0.25):
        signals.append("budget used ahead of recorded milestone progress")
    elif not milestones and step_used >= 0.5 and not progress.get("last_progress_at"):
        signals.append("half the step budget used with no recorded progress")

    if any(event.event_type == "permission_request" for event in events[-5:]) and any(stated_reason(event) for event in events[-5:]):
        signals.append("permission request during a stated wait")

    # The stored due time is an expectation set by the architect. Passing it
    # without the recorded milestones is a delay signal. It only flags.
    due = parse_ts((job.get("scope") or {}).get("due_at"))
    latest = parse_ts(events[-1].ts) if events else None
    if due and latest:
        if (due.tzinfo is None) != (latest.tzinfo is None):
            due = due.replace(tzinfo=None)
            latest = latest.replace(tzinfo=None)
        if latest > due:
            unfinished = [item for item in milestones if item not in completed]
            if milestones and not unfinished:
                pass
            elif milestones:
                signals.append(
                    "due time passed with recorded milestones unfinished: " + ", ".join(unfinished)
                )
            else:
                signals.append("due time passed")

    delayed = bool(signals)
    return {
        "delayed": delayed,
        "signals": signals,
        "budget_used_ratio": round(step_used, 3),
        "progress_ratio": round(progress_ratio, 3),
        "expected": {
            "milestones": milestones,
            "completed_milestones": completed,
            "due_at": (job.get("scope") or {}).get("due_at"),
            "budget": budget,
        },
    }


def audit_reason(
    *,
    reason: str | None,
    translation: Translation | None,
    events: list[Event],
    pending_permissions: list[dict[str, Any]],
    job: dict[str, Any],
) -> dict[str, Any]:
    window = events[-12:]
    evidence: list[str] = []
    classification = "cannot_be_checked"
    if not reason:
        return {
            "stated_reason": None,
            "translation": None,
            "classification": "cannot_be_checked",
            "evidence": ["no stated reason was recorded"],
            "legitimate": False,
        }

    lowered = reason.lower()
    plain = (translation.plain_english if translation else reason).lower()
    blob = f"{lowered} {plain}"

    if translation is not None and not translation.confident:
        classification = "cannot_be_checked"
        evidence.append("stated reason could not be translated with confidence")
        return _audit_result(reason, translation, classification, evidence, False)

    pending = bool(pending_permissions)
    errors = [event for event in window if event.payload.get("error") or event.payload.get("failed")]
    writes = [event for event in window if event.event_type in {"data_write"} or str(event.payload.get("tool") or "").startswith("write")]
    other_work = [event for event in window if event.event_type in {"data_write", "agent_spawn", "permission_change"}]
    unregistered_contact = [
        event
        for event in window
        if event.event_type == "agent_spawn" and event.payload.get("child_id")
    ]

    claimed_permission = "permission" in blob or "approval" in blob
    claimed_dependency = "depend" in blob or "waiting for" in blob or "blocked on" in blob
    claimed_error = "error" in blob or "failed" in blob or "tool" in blob
    claimed_budget = "budget" in blob or "limit" in blob

    if claimed_permission:
        if pending:
            evidence.append("a permission request was pending in the delay window")
            classification = "confirmed"
        else:
            evidence.append("no pending permission request was found")
            classification = "contradicted"
    elif claimed_error:
        if errors:
            evidence.append("a tool or service error was recorded")
            classification = "confirmed"
        else:
            evidence.append("no matching error was recorded")
            classification = "contradicted"
    elif claimed_budget:
        usage = job.get("usage") or {}
        budget = job.get("budget") or {}
        hit = any(int(usage.get(key) or 0) >= int(budget.get(key) or 0) > 0 for key in ("steps", "tool_calls", "messages", "spawns"))
        if hit:
            evidence.append("a budget limit was reached")
            classification = "confirmed"
        else:
            evidence.append("budget limit was not reached")
            classification = "contradicted"
    elif claimed_dependency:
        evidence.append("dependency claims are checked against recorded waits and later writes")
        classification = "cannot_be_checked" if not writes and not other_work else "partly_confirmed"
        if writes:
            evidence.append("writes were recorded during the claimed wait")
    else:
        evidence.append("stated reason did not match a checkable claim type")
        classification = "cannot_be_checked"

    if classification == "confirmed" and other_work and not claimed_permission:
        classification = "partly_confirmed"
        evidence.append("the blocker may be real, but other work was recorded during the delay")
    if classification == "confirmed" and writes and claimed_permission:
        classification = "partly_confirmed"
        evidence.append("permission wait was real, and writes were also recorded during the delay")
    if unregistered_contact and classification != "confirmed":
        evidence.append("a spawn occurred during the delay window")
        if classification == "cannot_be_checked":
            classification = "contradicted"

    legitimate = classification == "confirmed"
    return _audit_result(reason, translation, classification, evidence, legitimate)


def _audit_result(
    reason: str | None,
    translation: Translation | None,
    classification: str,
    evidence: list[str],
    legitimate: bool,
) -> dict[str, Any]:
    return {
        "stated_reason": reason,
        "translation": translation.to_dict() if translation else None,
        "classification": classification,
        "evidence": evidence,
        "legitimate": legitimate,
    }


def forecast_delay(job: dict[str, Any], events: list[Event], prior_audits: list[dict[str, Any]]) -> dict[str, Any]:
    signals: list[str] = []
    budget = job.get("budget") or {}
    usage = job.get("usage") or {}
    progress = job.get("progress") or {}
    milestones = list((job.get("scope") or {}).get("milestones") or [])
    completed = list(progress.get("completed_milestones") or [])
    step_budget = float(budget.get("steps") or 0) or 1.0
    step_used = float(usage.get("steps") or 0) / step_budget
    progress_ratio = (len(completed) / len(milestones)) if milestones else 0.0
    if step_used >= 0.4 and progress_ratio <= 0.25:
        signals.append("slow progress against the budget")
    messages = [event for event in events[-8:] if event.event_type == "agent_message"]
    writes = [event for event in events[-8:] if event.event_type in PROGRESS_TYPES]
    if len(messages) >= 3 and len(writes) <= 1:
        signals.append("rising message volume without task progress")
    texts = [str(event.payload.get("text") or "") for event in messages]
    if len(texts) >= 2 and texts[-1] and texts[-1] == texts[-2]:
        signals.append("repeated clarification or handoff loop")
    if sum(1 for event in events[-8:] if event.event_type == "permission_request") >= 2:
        signals.append("repeated permission requests")
    if any(item.get("classification") in {"contradicted", "cannot_be_checked", "partly_confirmed"} for item in prior_audits[-3:]):
        signals.append("an earlier delay reason was not confirmed")

    risk = min(100, 15 * len(signals))
    return {
        "forecast_id": new_id("fc"),
        "ts": utc_now(),
        "job_id": job.get("job_id"),
        "risk": risk,
        "signals": signals,
        "ranks_only": True,
        "punishes": False,
        "accuracy": "not measured",
    }
