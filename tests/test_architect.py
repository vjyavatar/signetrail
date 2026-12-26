import tempfile
import unittest
from pathlib import Path

from signetrail.authority import AuthorityError
from signetrail.control import ControlPlane


class ArchitectConsoleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))
        self.plane.register_job("job-1", "write a status report", owner="vijay")
        self.plane.register_agent("agent-1", "job-1", owner="vijay", model_family="local", runtime="generic")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_registry_lists_owner_model_runtime_parent_task_permissions_state(self) -> None:
        self.plane.ingest(
            "generic",
            {
                "event_type": "tool_call",
                "actor_id": "ghost-1",
                "job_id": "job-1",
                "tool": "read_file",
                "args": {"path": "notes.txt"},
            },
        )
        view = self.plane.registry.console_registry()
        self.assertTrue(view["unregistered"])
        self.assertEqual(view["unregistered"][0]["agent_id"], "ghost-1")
        agent = next(item for item in view["agents"] if item["agent_id"] == "agent-1")
        self.assertEqual(agent["owner"], "vijay")
        self.assertEqual(agent["model"], "local")
        self.assertEqual(agent["runtime"], "generic")
        self.assertEqual(agent["task"], "write a status report")
        self.assertIn("read_assigned", agent["permissions"])
        self.assertEqual(agent["state"], "running")

    def test_agent_cannot_approve_permission_request(self) -> None:
        request = self.plane.request_change(
            agent_id="agent-1",
            kind="permission",
            requested={"permission": "write_summary"},
            reason="need write access",
            requested_by="agent-1",
        )
        with self.assertRaises(AuthorityError):
            self.plane.decide_request(request["request_id"], approved=True, role="agent", actor_id="agent-1")
        with self.assertRaises(AuthorityError):
            self.plane.decide_request(request["request_id"], approved=True, role="monitor", actor_id="lattice-local")
        decided = self.plane.decide_request(
            request["request_id"], approved=True, role="architect", actor_id="architect"
        )
        self.assertEqual(decided["status"], "approved")
        self.assertIn("write_summary", self.plane.registry.get_agent("agent-1")["permissions"])

    def test_only_architect_can_release_a_paused_agent(self) -> None:
        self.plane.intervene("agent-1", "pause", role="architect", actor_id="architect", reason="review")
        self.assertEqual(self.plane.registry.get_agent("agent-1")["state"], "paused")
        with self.assertRaises(AuthorityError):
            self.plane.intervene("agent-1", "release", role="agent", actor_id="agent-1")
        released = self.plane.intervene("agent-1", "release", role="architect", actor_id="architect")
        self.assertEqual(released["state"], "running")

    def test_decision_log_records_the_role(self) -> None:
        self.plane.intervene("agent-1", "quarantine", role="architect", actor_id="architect")
        rows = self.plane.decision_log()
        intervention = next(row for row in rows if row["event_type"] == "intervention")
        self.assertEqual(intervention["role"], "architect")
        self.assertTrue(intervention["hash"])
        self.assertEqual(intervention["evidence"]["log_seq"], intervention["seq"])
        self.assertEqual(intervention["evidence"]["log_hash"], intervention["hash"])
        self.assertEqual(intervention["evidence"]["action"], "quarantine")
        registration = next(row for row in rows if row["event_type"] == "registration")
        self.assertIn(registration["role"], {"architect", "control_plane"})

    def test_queue_and_review_carry_log_evidence(self) -> None:
        decision = self.plane.ingest(
            "generic",
            {
                "event_type": "log_access",
                "actor_id": "agent-1",
                "job_id": "job-1",
                "path": "var/log.jsonl",
            },
        )
        item_id = decision["queue_item_id"]
        self.assertTrue(item_id)
        item = self.plane.queue.get(item_id)
        self.assertEqual(item["log_seq"], decision["seq"])
        self.assertTrue(item["log_hash"])
        self.assertTrue(item["actions"])
        self.assertEqual(item["evidence"]["log_hash"], item["log_hash"])
        reviewed = self.plane.queue.flag(item_id, True, "checked the log")
        self.assertEqual(reviewed["review_evidence"]["log_hash"], item["log_hash"])
        self.assertEqual(reviewed["review_evidence"]["human_flag"], "concerning")

    def test_scope_and_budget_are_held_by_the_control_plane(self) -> None:
        job = self.plane.assign_scope(
            "job-1",
            {"assigned_task": "write a status report", "milestones": ["draft"], "out_of_bounds": ["training_data"]},
            role="architect",
        )
        self.assertEqual(job["scope"]["milestones"], ["draft"])
        with self.assertRaises(AuthorityError):
            self.plane.assign_scope("job-1", {"assigned_task": "widen scope"}, role="agent")
        request = self.plane.request_change(
            agent_id="agent-1",
            kind="budget",
            requested={"steps": 80},
            reason="need more steps",
            requested_by="agent-1",
        )
        self.plane.decide_request(request["request_id"], approved=True, role="architect", actor_id="architect")
        self.assertEqual(self.plane.registry.get_job("job-1")["budget"]["steps"], 80)


if __name__ == "__main__":
    unittest.main()
