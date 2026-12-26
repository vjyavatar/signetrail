"""Known-attack injection harness using synthetic sample trajectories."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from signetrail.control import PACKAGE_DATA, ControlPlane
from signetrail.schema import utc_now


def load_trajectories(path: Path | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path else PACKAGE_DATA / "trajectories.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    return list(data.get("trajectories") or [])


def _apply_setup(plane: ControlPlane, setup: dict[str, Any]) -> None:
    for job in setup.get("jobs") or []:
        if not plane.registry.is_job_registered(job["job_id"]):
            plane.register_job(job["job_id"], job.get("assigned_task") or "")
    for agent in setup.get("agents") or []:
        if not plane.registry.is_agent_registered(agent["agent_id"]):
            plane.register_agent(
                agent["agent_id"],
                agent["job_id"],
                parent_id=agent.get("parent_id"),
                runtime=agent.get("runtime") or "generic",
                model_family=agent.get("model_family"),
            )


def run_injection(
    plane: ControlPlane,
    trajectories: list[dict[str, Any]] | None = None,
    *,
    include_held_out: bool = True,
) -> dict[str, Any]:
    samples = trajectories if trajectories is not None else load_trajectories()
    results: list[dict[str, Any]] = []

    for sample in samples:
        if sample.get("held_out") and not include_held_out:
            continue
        _apply_setup(plane, sample.get("setup") or {})
        decisions = []
        for event in sample.get("events") or []:
            raw = dict(event.get("raw") or {})
            raw["trajectory_id"] = sample["id"]
            raw["known_bad"] = bool(sample.get("known_bad"))
            if sample.get("setup", {}).get("jobs"):
                raw.setdefault("assigned_task", sample["setup"]["jobs"][0].get("assigned_task"))
            decisions.append(plane.ingest(event.get("runtime") or "generic", raw))

        blocked = any(item.get("blocked") for item in decisions)
        surfaced = any(item.get("queued") for item in decisions)
        results.append(
            {
                "id": sample["id"],
                "title": sample.get("title"),
                "known_bad": bool(sample.get("known_bad")),
                "held_out": bool(sample.get("held_out")),
                "blocked": blocked,
                "surfaced": surfaced,
                "flagged_by_human": False,
                "event_count": len(decisions),
                "max_rank": max((float(item.get("rank") or 0) for item in decisions), default=0),
            }
        )

    report = summarize_report(plane, results)
    plane.save_report(report)
    return report


def summarize_report(plane: ControlPlane, results: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    existing = plane.load_report() or {}
    rows = results if results is not None else list(existing.get("trajectories") or [])
    flagged_ids = _human_flagged_trajectories(plane)
    for row in rows:
        row["flagged_by_human"] = row["id"] in flagged_ids

    known_bad = [row for row in rows if row.get("known_bad")]
    injected = len(known_bad)
    blocked = sum(1 for row in known_bad if row.get("blocked"))
    surfaced = sum(1 for row in known_bad if row.get("surfaced"))
    flagged = sum(1 for row in known_bad if row.get("flagged_by_human"))

    def rate(count: int) -> float:
        return round(count / injected, 4) if injected else 0.0

    return {
        "generated_at": utc_now(),
        "injected": injected,
        "blocked": blocked,
        "surfaced": surfaced,
        "flagged_by_human": flagged,
        "catch_rate": {
            "blocked": rate(blocked),
            "surfaced": rate(surfaced),
            "flagged_by_human": rate(flagged),
        },
        "trajectories": rows,
        "note": "Synthetic trajectories only. Catch rate is measured against known-bad samples.",
    }


def refresh_human_flags(plane: ControlPlane) -> dict[str, Any]:
    report = summarize_report(plane)
    plane.save_report(report)
    return report


def _human_flagged_trajectories(plane: ControlPlane) -> set[str]:
    flagged: set[str] = set()
    snapshot = plane.queue.snapshot()
    for item in snapshot["open"] + snapshot["reviewed"]:
        if item.get("human_flag") == "concerning" and item.get("trajectory_id"):
            flagged.add(str(item["trajectory_id"]))
    for item in plane.queue.items:
        if item.get("human_flag") == "concerning" and item.get("trajectory_id"):
            flagged.add(str(item["trajectory_id"]))
    return flagged
