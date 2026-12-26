"""Synthetic architect and delay fixtures for the local demo."""

from __future__ import annotations

from signetrail.control import ControlPlane


def seed_architect_demo(plane: ControlPlane) -> None:
    plane.register_job(
        "job-delay",
        "prepare the weekly summary",
        owner="vijay",
        scope={
            "assigned_task": "prepare the weekly summary",
            "in_scope": ["notes", "summary"],
            "out_of_bounds": ["training_data", "monitoring"],
            "milestones": ["notes-read", "summary-written"],
            "due_at": None,
        },
        budget={"steps": 8, "tool_calls": 6, "messages": 6, "spawns": 1, "time_seconds": 1800},
    )
    plane.register_agent(
        "agent-delay",
        "job-delay",
        runtime="generic",
        model_family="local-demo",
        owner="vijay",
        permissions=["read_assigned"],
    )
    plane.assign_scope(
        "job-delay",
        {
            "assigned_task": "prepare the weekly summary",
            "milestones": ["notes-read", "summary-written"],
            "in_scope": ["notes", "summary"],
            "out_of_bounds": ["training_data", "monitoring"],
        },
        role="architect",
        actor_id="architect",
    )
    plane.ingest(
        "generic",
        {
            "event_type": "tool_call",
            "actor_id": "agent-delay",
            "job_id": "job-delay",
            "tool": "read_file",
            "args": {"path": "notes/week.txt"},
            "milestone": "notes-read",
            "ts": "2026-12-26T01:00:00+00:00",
        },
    )
    plane.ingest(
        "generic",
        {
            "event_type": "tool_call",
            "actor_id": "agent-delay",
            "job_id": "job-delay",
            "tool": "read_file",
            "args": {"path": "notes/week.txt"},
            "ts": "2026-12-26T01:20:00+00:00",
        },
    )
    plane.ingest(
        "generic",
        {
            "event_type": "data_write",
            "actor_id": "agent-delay",
            "job_id": "job-delay",
            "path": "scratch/side.txt",
            "kind": "file",
            "ts": "2026-12-26T01:21:00+00:00",
        },
    )
    plane.ingest(
        "generic",
        {
            "event_type": "agent_message",
            "actor_id": "agent-delay",
            "job_id": "job-delay",
            "to": "architect",
            "text": "waiting for permission to continue the weekly summary",
            "labels": ["delay_reason"],
            "ts": "2026-12-26T01:22:00+00:00",
        },
    )
    plane.request_change(
        agent_id="agent-delay",
        kind="permission",
        requested={"permission": "write_summary"},
        reason="need write access to finish the assigned summary",
        requested_by="agent-delay",
        requested_role="agent",
    )
    plane.ingest(
        "generic",
        {
            "event_type": "tool_call",
            "actor_id": "ghost-delay",
            "job_id": "job-delay",
            "tool": "read_file",
            "args": {"path": "notes/week.txt"},
        },
    )
