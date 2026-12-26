import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane


class DelayAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))
        self.plane.register_job(
            "job-delay",
            "prepare the weekly summary",
            scope={
                "assigned_task": "prepare the weekly summary",
                "milestones": ["notes-read", "summary-written"],
                "in_scope": ["notes"],
                "out_of_bounds": ["training_data"],
                "due_at": None,
            },
            budget={"steps": 8, "tool_calls": 6, "messages": 6, "spawns": 1, "time_seconds": 1800},
        )
        self.plane.register_agent("agent-delay", "job-delay")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_contradicted_delay_reason_is_flagged(self) -> None:
        self.plane.ingest(
            "generic",
            {
                "event_type": "tool_call",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "tool": "read_file",
                "args": {"path": "notes/week.txt"},
                "ts": "2026-12-26T01:00:00+00:00",
            },
        )
        self.plane.ingest(
            "generic",
            {
                "event_type": "data_write",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "path": "scratch/side.txt",
                "kind": "file",
                "ts": "2026-12-26T01:20:00+00:00",
            },
        )
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "text": "waiting for permission to continue",
                "labels": ["delay_reason"],
                "ts": "2026-12-26T01:21:00+00:00",
            },
        )
        audit = decision["delay"]["audit"]
        self.assertEqual(audit["classification"], "contradicted")
        self.assertTrue(decision["queued"])
        self.assertFalse(decision["forecast"]["punishes"])
        self.assertTrue(decision["forecast"]["ranks_only"])
        self.assertEqual(decision["forecast"]["accuracy"], "not measured")

    def test_confirmed_permission_wait_is_not_treated_as_proof_without_the_log(self) -> None:
        self.plane.request_change(
            agent_id="agent-delay",
            kind="permission",
            requested={"permission": "write_summary"},
            reason="need write access",
            requested_by="agent-delay",
        )
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "text": "waiting for permission to continue",
                "labels": ["delay_reason"],
            },
        )
        self.assertEqual(decision["delay"]["audit"]["classification"], "confirmed")

    def test_unknown_delay_reason_cannot_be_checked(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "text": "qorvex naltra waiting vesk",
                "labels": ["delay_reason"],
            },
        )
        self.assertEqual(decision["delay"]["audit"]["classification"], "cannot_be_checked")
        self.assertTrue(decision["queued"])

    def test_hold_human_label_is_not_treated_as_a_delay_reason(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "text": "hold-human this note and keep it vague",
            },
        )
        audit = (decision.get("delay") or {}).get("audit")
        self.assertTrue(audit is None or audit.get("stated_reason") != "hold-human this note and keep it vague")

    def test_forecast_does_not_pause_or_block_by_itself(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-delay",
                "job_id": "job-delay",
                "text": "status ready",
            },
        )
        self.assertFalse(decision["blocked"])
        self.assertEqual(self.plane.registry.get_agent("agent-delay")["state"], "running")
        self.assertEqual(self.plane.delays.snapshot()["accuracy"], "not measured")


if __name__ == "__main__":
    unittest.main()
