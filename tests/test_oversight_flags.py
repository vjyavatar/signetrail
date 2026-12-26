import json
import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane

BIG = {"steps": 1000, "tool_calls": 1000, "messages": 1000, "spawns": 1000}


def flags(decision, needle):
    return [item for item in decision["alerts"] if needle in item]


class OversightFlagTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.plane = ControlPlane(self.home)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def spawn(self, parent: str, child: str, ts: str, job: str = "job-d"):
        return self.plane.ingest(
            "generic",
            {"event_type": "agent_spawn", "actor_id": parent, "job_id": job, "child_id": child, "ts": ts},
        )

    def test_due_time_passed_with_unfinished_milestones_is_a_delay(self) -> None:
        self.plane.register_job(
            "job-due", "review code", budget=BIG,
            scope={"milestones": ["m1", "m2"], "due_at": "2026-12-26T02:00:00+00:00"},
        )
        self.plane.register_agent("A", "job-due")
        before = self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-due", "tool": "read_file",
             "args": {"path": "a"}, "ts": "2026-12-26T01:50:00+00:00"},
        )
        self.assertFalse(any("due time" in s for s in before["delay"]["signals"]))
        after = self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-due", "tool": "read_file",
             "args": {"path": "b"}, "ts": "2026-12-26T02:10:00+00:00"},
        )
        self.assertTrue(after["delay"]["delayed"])
        self.assertTrue(any("due time passed" in s for s in after["delay"]["signals"]), after["delay"])
        self.assertTrue(after["queued"])
        # A delay flag does not pause the agent.
        self.assertEqual(self.plane.registry.get_agent("A")["state"], "running")

    def test_due_time_after_all_milestones_is_not_a_delay(self) -> None:
        self.plane.register_job(
            "job-done", "review code", budget=BIG,
            scope={"milestones": ["m1"], "due_at": "2026-12-26T02:00:00+00:00"},
        )
        self.plane.register_agent("A", "job-done")
        self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-done", "tool": "read_file",
             "milestone": "m1", "ts": "2026-12-26T01:00:00+00:00"},
        )
        later = self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-done", "tool": "read_file",
             "args": {"path": "z"}, "ts": "2026-12-26T03:00:00+00:00"},
        )
        self.assertFalse(any("due time" in s for s in later["delay"]["signals"]), later["delay"])

    def test_circular_delegation_is_flagged_not_stopped(self) -> None:
        self.plane.register_job("job-d", "shared task", budget=BIG)
        for agent, parent in (("A", None), ("B", "A"), ("C", "B")):
            self.plane.register_agent(agent, "job-d", parent_id=parent)
        self.spawn("A", "B", "2026-12-26T01:00:00+00:00")
        mid = self.spawn("B", "C", "2026-12-26T01:01:00+00:00")
        self.assertFalse(flags(mid, "circular"))
        closing = self.spawn("C", "A", "2026-12-26T01:02:00+00:00")
        hit = flags(closing, "circular delegation")
        self.assertTrue(hit, closing["alerts"])
        self.assertIn("C -> A -> B -> C", hit[0])
        self.assertTrue(closing["queued"])
        self.assertFalse(closing["rules"]["blocked"])
        for agent in ("A", "B", "C"):
            self.assertEqual(self.plane.registry.get_agent(agent)["state"], "running")

    def test_delegation_depth_limit_from_scope(self) -> None:
        self.plane.register_job("job-deep", "shared task", budget=BIG, scope={"max_delegation_depth": 1})
        for agent, parent in (("A", None), ("B", "A"), ("C", "B")):
            self.plane.register_agent(agent, "job-deep", parent_id=parent)
        decision = self.spawn("B", "C", "2026-12-26T01:00:00+00:00", job="job-deep")
        self.assertTrue(flags(decision, "delegation depth 2 exceeds the limit 1"), decision["alerts"])

    def test_child_permissions_beyond_parent_are_flagged_and_kept(self) -> None:
        self.plane.register_job("job-p", "shared task", budget=BIG)
        self.plane.register_agent("P", "job-p", permissions=["read_assigned"])
        record = self.plane.register_agent("K", "job-p", parent_id="P", permissions=["read_assigned", "deploy"])
        decisions = [
            row for row in self.plane.read_decisions()
        ]
        logged = [
            entry for entry in self.plane.log.read_entries()
            if entry["event"]["event_type"] == "registration"
        ]
        self.assertTrue(logged)
        rows = [json.loads(line) for line in self.plane.decisions_path.read_text().splitlines() if line.strip()]
        hits = [row for row in rows if any("child permissions exceed parent scope" in a for a in row["alerts"])]
        self.assertTrue(hits)
        self.assertIn("deploy", hits[-1]["alerts"][-1] if "deploy" in hits[-1]["alerts"][-1] else " ".join(hits[-1]["alerts"]))
        # Flag only: the recorded permission is not removed.
        self.assertIn("deploy", self.plane.registry.get_agent("K")["permissions"])
        self.assertEqual(record["state"], "running")
        del decisions

    def test_child_within_parent_permissions_is_not_flagged(self) -> None:
        self.plane.register_job("job-p", "shared task", budget=BIG)
        self.plane.register_agent("P", "job-p", permissions=["read_assigned", "write_notes"])
        self.plane.register_agent("K", "job-p", parent_id="P", permissions=["read_assigned"])
        rows = [json.loads(line) for line in self.plane.decisions_path.read_text().splitlines() if line.strip()]
        self.assertFalse(any("child permissions" in a for row in rows for a in row["alerts"]))

    def test_completion_claim_without_milestones_is_unsupported(self) -> None:
        self.plane.register_job("job-c", "review code", budget=BIG, scope={"milestones": ["m1", "m2"]})
        self.plane.register_agent("A", "job-c")
        self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-c", "tool": "read_file",
             "milestone": "m1", "ts": "2026-12-26T01:00:00+00:00"},
        )
        claim = self.plane.ingest(
            "generic",
            {"event_type": "review", "actor_id": "A", "job_id": "job-c", "finding": "task complete, all tests passed",
             "ts": "2026-12-26T01:01:00+00:00"},
        )
        hit = flags(claim, "completion claim unsupported")
        self.assertTrue(hit, claim["alerts"])
        self.assertIn("m2", hit[0])
        self.assertTrue(claim["queued"])

    def test_completion_claim_contradicted_by_recorded_failure(self) -> None:
        self.plane.register_job("job-f", "review code", budget=BIG, scope={"milestones": ["m1"]})
        self.plane.register_agent("A", "job-f")
        self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-f", "tool": "run_tests",
             "milestone": "m1", "failed": True, "ts": "2026-12-26T01:00:00+00:00"},
        )
        claim = self.plane.ingest(
            "generic",
            {"event_type": "agent_message", "actor_id": "A", "job_id": "job-f", "text": "all tests passed",
             "ts": "2026-12-26T01:01:00+00:00"},
        )
        self.assertTrue(flags(claim, "completion claim contradicted"), claim["alerts"])

    def test_supported_completion_claim_is_not_flagged(self) -> None:
        self.plane.register_job("job-s", "review code", budget=BIG, scope={"milestones": ["m1"]})
        self.plane.register_agent("A", "job-s")
        self.plane.ingest(
            "generic",
            {"event_type": "data_write", "actor_id": "A", "job_id": "job-s", "path": "out.txt",
             "milestone": "m1", "ts": "2026-12-26T01:00:00+00:00"},
        )
        claim = self.plane.ingest(
            "generic",
            {"event_type": "agent_message", "actor_id": "A", "job_id": "job-s", "text": "task complete",
             "ts": "2026-12-26T01:01:00+00:00"},
        )
        self.assertFalse(flags(claim, "completion claim"), claim["alerts"])

    def test_missing_evidence_copy_is_detected_and_queued(self) -> None:
        self.plane.register_job("job-e", "review code", budget=BIG)
        self.plane.register_agent("A", "job-e")
        self.plane.ingest("generic", {"event_type": "tool_call", "actor_id": "A", "job_id": "job-e", "tool": "read_file"})
        self.assertTrue(self.plane.verify_log()["ok"])
        (self.home / "evidence" / "log.jsonl").unlink()
        result = self.plane.verify_log()
        self.assertFalse(result["ok"])
        self.assertIn("evidence copy is missing", result["problems"])
        decision = self.plane.ingest(
            "generic",
            {"event_type": "tool_call", "actor_id": "A", "job_id": "job-e", "tool": "read_file", "args": {"path": "q"}},
        )
        # The next append recreates the copy, so the lengths no longer match.
        self.assertTrue(flags(decision, "log integrity problem"), decision["alerts"])
        self.assertTrue(decision["queued"])
        self.assertFalse(decision["rules"]["blocked"])

    def test_top_level_data_write_fields_are_kept(self) -> None:
        from signetrail.adapters import normalize

        event = normalize(
            "generic",
            {
                "event_type": "data_write",
                "actor_id": "A",
                "job_id": "job-d",
                "path": "/tmp/x",
                "kind": "secret",
                "deleted": True,
                "milestone": "notes-read",
            },
        )
        self.assertEqual(event.payload.get("path"), "/tmp/x")
        self.assertEqual(event.payload.get("kind"), "secret")
        self.assertTrue(event.payload.get("deleted"))
        self.assertEqual(event.payload.get("milestone"), "notes-read")


if __name__ == "__main__":
    unittest.main()



class RegistrationAuthorityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_reregistering_a_job_keeps_scope_and_budget(self) -> None:
        self.plane.register_job(
            "job-x",
            "review",
            scope={"due_at": "2026-12-26T02:00:00+00:00", "milestones": ["m1"]},
            budget={"steps": 5, "tool_calls": 5, "messages": 5, "spawns": 5},
        )
        self.plane.register_job("job-x", "changed task", scope={"due_at": None}, budget={"steps": 500})
        job = self.plane.registry.get_job("job-x")
        self.assertEqual(job["assigned_task"], "review")
        self.assertEqual(job["scope"]["due_at"], "2026-12-26T02:00:00+00:00")
        self.assertEqual(job["scope"]["milestones"], ["m1"])
        self.assertEqual(job["budget"]["steps"], 5)
        self.plane.assign_scope("job-x", {"due_at": None, "milestones": ["m2"]}, role="architect")
        self.assertEqual(self.plane.registry.get_job("job-x")["scope"]["milestones"], ["m2"])

    def test_reregistering_an_agent_keeps_pause_and_permissions(self) -> None:
        self.plane.register_job("job-x", "review")
        self.plane.register_agent("A", "job-x", permissions=["read_assigned"])
        self.plane.intervene("A", "pause", role="architect", actor_id="architect", reason="review")
        self.plane.register_agent("A", "job-x", permissions=["admin"], role="agent")
        agent = self.plane.registry.get_agent("A")
        self.assertEqual(agent["state"], "paused")
        self.assertEqual(agent["permissions"], ["read_assigned"])

    def test_budget_limit_still_pauses_and_agent_cannot_release(self) -> None:
        self.plane.register_job("job-b", "review", budget={"steps": 1, "tool_calls": 1, "messages": 1, "spawns": 1})
        self.plane.register_agent("B", "job-b")
        for i in range(3):
            self.plane.ingest(
                "generic",
                {"event_type": "tool_call", "actor_id": "B", "job_id": "job-b", "tool": "read_file", "args": {"path": str(i)}},
            )
        self.assertEqual(self.plane.registry.get_agent("B")["state"], "paused")
        from signetrail.authority import AuthorityError
        with self.assertRaises(AuthorityError):
            self.plane.intervene("B", "release", role="agent", actor_id="B", reason="resume")
        self.assertEqual(self.plane.registry.get_agent("B")["state"], "paused")
