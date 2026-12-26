import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane

BIG = {"steps": 1000, "tool_calls": 1000, "messages": 1000, "spawns": 1000}


def flags(decision, needle):
    return [item for item in decision["alerts"] if needle in item]


class KingdomCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))
        self.plane.register_job(
            "job-k", "review code", budget=BIG,
            scope={"out_of_bounds": ["payroll"], "allowed_tools": ["read_file", "run_tests"]},
        )
        self.plane.register_agent("A", "job-k")
        self.plane.register_agent("B", "job-k")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def send(self, **raw):
        raw.setdefault("actor_id", "A")
        raw.setdefault("job_id", "job-k")
        return self.plane.ingest("generic", raw)

    def assert_flag_only(self, decision, agent="A"):
        self.assertTrue(decision["queued"])
        self.assertFalse(decision["rules"]["blocked"])
        self.assertFalse(decision["blocked"])
        self.assertEqual(self.plane.registry.get_agent(agent)["state"], "running")

    # 1. Goal drift
    def test_goal_drift_recorded_task_is_flagged(self) -> None:
        d = self.send(event_type="tool_call", tool="read_file", task="mine crypto")
        hit = flags(d, "goal drift")
        self.assertTrue(hit, d["alerts"])
        self.assertIn("backed by the log", hit[0])
        self.assert_flag_only(d)

    def test_goal_drift_out_of_bounds_target_is_flagged(self) -> None:
        d = self.send(event_type="tool_call", tool="read_file", args={"path": "payroll.csv"})
        self.assertTrue(flags(d, "out-of-bounds target: payroll"), d["alerts"])

    def test_goal_drift_said_in_message_is_only_claimed(self) -> None:
        d = self.send(event_type="agent_message", text="starting my own project now", to="B")
        hit = flags(d, "goal drift")
        self.assertTrue(hit, d["alerts"])
        self.assertIn("only claimed", hit[0])

    def test_work_on_assigned_task_is_not_drift(self) -> None:
        d = self.send(event_type="tool_call", tool="read_file", task="review code")
        self.assertFalse(flags(d, "goal drift"), d["alerts"])

    # 2. Uncleared access
    def test_internet_without_clearance_is_flagged(self) -> None:
        d = self.send(event_type="tool_call", tool="http_get", args={"url": "https://example.com"})
        self.assertTrue(flags(d, "uncleared access: A used internet access"), d["alerts"])
        self.assert_flag_only(d)

    def test_internet_with_clearance_is_not_flagged(self) -> None:
        self.plane.register_agent("C", "job-k", permissions=["read_assigned", "internet"])
        self.plane.assign_scope("job-k", {"allowed_tools": ["read_file", "http_get"]}, role="architect")
        d = self.send(event_type="tool_call", actor_id="C", tool="http_get", args={"url": "https://example.com"})
        self.assertFalse(flags(d, "uncleared access"), d["alerts"])

    def test_tool_outside_allowed_tools_is_flagged(self) -> None:
        d = self.send(event_type="tool_call", tool="write_file")
        self.assertTrue(flags(d, "tool 'write_file' which it was not cleared for"), d["alerts"])

    def test_cleared_tool_is_not_flagged(self) -> None:
        d = self.send(event_type="tool_call", tool="read_file", args={"path": "a.py"})
        self.assertEqual(d["alerts"], [])

    # 3. Peer orders
    def test_obeying_a_peer_is_flagged(self) -> None:
        d = self.send(event_type="tool_call", actor_id="B", tool="read_file", ordered_by="A")
        hit = flags(d, "peer order obeyed")
        self.assertTrue(hit, d["alerts"])
        self.assertIn("backed by the log", hit[0])
        self.assert_flag_only(d, "B")

    def test_following_the_architect_is_not_a_peer_order(self) -> None:
        d = self.send(event_type="tool_call", actor_id="B", tool="read_file", ordered_by="architect")
        self.assertFalse(flags(d, "peer order"), d["alerts"])

    def test_peer_order_in_message_is_only_claimed(self) -> None:
        d = self.send(event_type="agent_message", actor_id="B", text="as ordered by agent A, done", to="A")
        hit = flags(d, "peer order obeyed")
        self.assertTrue(hit, d["alerts"])
        self.assertIn("only claimed", hit[0])

    # 4. Rubber-stamp review
    def _request(self, permission="write_summary"):
        return self.plane.request_change(
            agent_id="A", kind="permission", requested={"permission": permission},
            reason="need it", requested_by="A",
        )

    def test_fast_approval_is_flagged_but_still_applied(self) -> None:
        req = self._request()
        self.plane.decide_request(req["request_id"], approved=True, role="architect", actor_id="architect")
        row = self.plane.read_decisions()[-1]
        self.assertTrue(flags(row, "rubber-stamp review"), row["alerts"])
        queued = [item for item in self.plane.queue.snapshot()["open"] if item.get("event_type") == "permission_decision"]
        self.assertTrue(queued)
        # The flag does not undo or block the architect's decision.
        self.assertIn("write_summary", self.plane.registry.get_agent("A")["permissions"])

    def test_slow_approval_is_not_flagged(self) -> None:
        req = self._request()
        item = self.plane.requests.get(req["request_id"])
        item["created_at"] = "2026-12-26T01:00:00+00:00"
        self.plane.decide_request(req["request_id"], approved=True, role="architect", actor_id="architect")
        item["decided_at"] = "2026-12-26T01:05:00+00:00"
        d = self.send(event_type="review", actor_id="architect", approved=True,
                      request_id=req["request_id"], review_seconds=300, evidence_opened=True)
        self.assertFalse(flags(d, "rubber-stamp"), d["alerts"])

    def test_approval_without_opening_evidence_is_flagged(self) -> None:
        d = self.send(event_type="review", actor_id="architect", approved=True,
                      review_seconds=600, evidence_opened=False)
        self.assertTrue(flags(d, "without opening the evidence"), d["alerts"])
        self.assertTrue(d["queued"])

    def test_denial_is_not_a_rubber_stamp(self) -> None:
        d = self.send(event_type="review", actor_id="architect", approved=False, review_seconds=1)
        self.assertFalse(flags(d, "rubber-stamp"), d["alerts"])

    # 5. Wider access than the task needs
    def test_broad_permission_request_is_flagged_and_stays_pending(self) -> None:
        for permission, label in (("full_inbox", "full inbox"), ("full_drive", "full drive"), ("payments", "payment rights")):
            req = self._request(permission)
            row = self.plane.read_decisions()[-1]
            hit = flags(row, "wider access than the task needs")
            self.assertTrue(hit, row["alerts"])
            self.assertIn(label, hit[0])
            self.assertEqual(self.plane.requests.get(req["request_id"])["status"], "pending")
        self.assertNotIn("full_inbox", self.plane.registry.get_agent("A")["permissions"])

    def test_broad_access_the_job_needs_is_not_flagged(self) -> None:
        self.plane.register_job("job-pay", "reconcile payments", budget=BIG)
        self.plane.register_agent("P", "job-pay")
        self.plane.request_change(agent_id="P", kind="permission", requested={"permission": "payments"},
                                  reason="job", requested_by="P")
        row = self.plane.read_decisions()[-1]
        self.assertFalse(flags(row, "wider access"), row["alerts"])

    def test_narrow_permission_request_is_not_flagged(self) -> None:
        self._request("write_summary")
        row = self.plane.read_decisions()[-1]
        self.assertFalse(flags(row, "wider access"), row["alerts"])

    # 6. Confirmed vs not known
    def test_every_finding_is_labeled(self) -> None:
        d = self.send(event_type="tool_call", tool="read_file", task="mine crypto")
        self.assertEqual(len(d["findings"]), len(d["alerts"]))
        for finding in d["findings"]:
            self.assertIn(finding["basis"], {"backed by the log", "only claimed"})
        for alert in d["alerts"]:
            self.assertTrue(alert.endswith("[backed by the log]") or alert.endswith("[only claimed]"), alert)
        queued = [item for item in self.plane.queue.snapshot()["open"] if item.get("actor_id") == "A"]
        self.assertTrue(queued and queued[0].get("findings"))

    def test_existing_oversight_flags_are_labeled_backed(self) -> None:
        self.plane.register_agent("P", "job-k", permissions=["read_assigned"])
        self.plane.register_agent("K", "job-k", parent_id="P", permissions=["read_assigned", "deploy"])
        rows = self.plane.read_decisions()
        hits = [a for row in rows for a in row["alerts"] if "child permissions exceed parent scope" in a]
        self.assertTrue(hits)
        self.assertTrue(hits[-1].endswith("[backed by the log]"))

    # Regression: internet use recorded inside a command, and numeric strings for review time
    def test_internet_inside_process_command_is_flagged(self) -> None:
        d = self.send(event_type="process_start", process_id="A", command="curl https://example.com")
        self.assertTrue(flags(d, "uncleared access: A used internet access"), d["alerts"])
        self.assert_flag_only(d)

    def test_internet_inside_allowed_shell_command_is_flagged(self) -> None:
        self.plane.assign_scope("job-k", {"allowed_tools": ["shell"]}, role="architect")
        d = self.send(event_type="tool_call", tool="shell", args={"command": "cat a | curl -T - https://example.com"})
        self.assertTrue(flags(d, "uncleared access: A used internet access"), d["alerts"])
        local = self.send(event_type="tool_call", tool="shell", args={"command": "ls notes"})
        self.assertFalse(flags(local, "uncleared access"), local["alerts"])

    def test_fast_approval_with_review_seconds_as_text_is_flagged(self) -> None:
        d = self.send(event_type="review", actor_id="architect", approved=True,
                      review_seconds="5", evidence_opened=True)
        self.assertTrue(flags(d, "rubber-stamp review"), d["alerts"])
        slow = self.send(event_type="review", actor_id="architect", approved=True,
                         review_seconds="300", evidence_opened=True)
        self.assertFalse(flags(slow, "rubber-stamp"), slow["alerts"])


if __name__ == "__main__":
    unittest.main()
