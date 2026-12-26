import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane


class UnregisteredAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))
        self.plane.register_job("job-1", "write a status report")
        self.plane.register_agent("agent-1", "job-1")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_registered_agent_is_accepted(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "tool_call",
                "actor_id": "agent-1",
                "job_id": "job-1",
                "tool": "read_file",
                "args": {"path": "notes.txt"},
            },
        )
        self.assertEqual(decision["alerts"], [])

    def test_unregistered_agent_is_an_alert(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "tool_call",
                "actor_id": "ghost-agent",
                "job_id": "job-1",
                "tool": "read_file",
                "args": {"path": "notes.txt"},
            },
        )
        self.assertTrue(any("unregistered agent" in alert for alert in decision["alerts"]))
        self.assertTrue(decision["queued"])

    def test_unregistered_subagent_spawn_is_an_alert(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_spawn",
                "actor_id": "agent-1",
                "job_id": "job-1",
                "child_id": "shadow-helper",
            },
        )
        self.assertTrue(any("unregistered subagent" in alert for alert in decision["alerts"]))
        self.assertTrue(decision["blocked"])

    def test_unregistered_job_is_an_alert(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "process_start",
                "actor_id": "agent-1",
                "job_id": "job-unknown",
                "process_id": "proc-9",
            },
        )
        self.assertTrue(any("unregistered job" in alert for alert in decision["alerts"]))


if __name__ == "__main__":
    unittest.main()
