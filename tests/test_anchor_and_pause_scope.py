import json
import tempfile
import unittest
from pathlib import Path

from signetrail.authority import AuthorityError
from signetrail.chainlog import ChainLog
from signetrail.control import ControlPlane


def _truncate(path: Path, drop: int) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = lines[:-drop] if drop else lines
    path.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")


class AnchorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.log = ChainLog(self.home / "log.jsonl", self.home / "evidence" / "log.jsonl")
        for i in range(6):
            self.log.append({"event_type": "tool_call", "actor_id": "a1", "n": i})

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_anchor_is_outside_both_copies(self) -> None:
        self.assertTrue(self.log.anchor_path.exists())
        self.assertNotEqual(self.log.anchor_path, self.log.path)
        self.assertNotEqual(self.log.anchor_path.parent, self.log.evidence_path.parent)
        record = json.loads(self.log.anchor_path.read_text(encoding="utf-8"))
        self.assertEqual(record["seq"], 6)

    def test_normal_append_and_verify_ok(self) -> None:
        self.log.append({"event_type": "data_write", "actor_id": "a1"})
        result = self.log.verify()
        self.assertTrue(result["ok"], result["problems"])
        self.assertEqual(result["length"], 7)

    def test_tail_removal_from_both_copies_is_detected(self) -> None:
        _truncate(self.log.path, 2)
        _truncate(self.log.evidence_path, 2)
        result = self.log.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(any("tail removed" in p for p in result["problems"]), result["problems"])

    def test_removing_every_entry_from_both_copies_is_detected(self) -> None:
        _truncate(self.log.path, 6)
        _truncate(self.log.evidence_path, 6)
        self.assertFalse(self.log.verify()["ok"])

    def test_edited_middle_entry_still_detected(self) -> None:
        lines = self.log.path.read_text(encoding="utf-8").splitlines()
        entry = json.loads(lines[2])
        entry["event"]["actor_id"] = "someone-else"
        lines[2] = json.dumps(entry)
        self.log.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = self.log.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(any("hash mismatch" in p for p in result["problems"]), result["problems"])

    def test_deleted_anchor_is_detected(self) -> None:
        self.log.anchor_path.unlink()
        self.assertFalse(self.log.verify()["ok"])

    def test_rewritten_anchor_without_key_is_detected(self) -> None:
        _truncate(self.log.path, 2)
        _truncate(self.log.evidence_path, 2)
        last = self.log.read_entries()[-1]
        self.log.anchor_path.write_text(
            json.dumps({"seq": 4, "hash": last["hash"], "mac": "0" * 64}) + "\n", encoding="utf-8"
        )
        result = self.log.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(any("signature" in p for p in result["problems"]), result["problems"])

    def test_control_plane_reset_clears_anchor(self) -> None:
        plane = ControlPlane(self.home / "plane")
        plane.register_job("j", "t")
        plane.reset_runtime_state()
        self.assertTrue(plane.verify_log()["ok"], plane.verify_log()["problems"])


class ControlPlanePauseScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))
        self.plane.register_job("j", "t")
        self.plane.register_agent("a", "j")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def state(self, agent: str = "a") -> str:
        return self.plane.registry.get_agent(agent)["state"]

    def test_control_plane_pause_for_other_reason_is_refused(self) -> None:
        with self.assertRaises(AuthorityError):
            self.plane.intervene("a", "pause", role="control_plane", actor_id="x", reason="not a budget limit")
        self.assertEqual(self.state(), "running")

    def test_control_plane_cannot_claim_budget_reason_when_budget_not_exceeded(self) -> None:
        self.plane.register_job("jb", "t", budget={"steps": 5})
        self.plane.register_agent("b", "jb")
        with self.assertRaises(AuthorityError):
            self.plane.intervene("b", "pause", role="control_plane", actor_id="x", reason="budget limit reached")
        self.assertEqual(self.state("b"), "running")

    def test_preset_budget_limit_still_pauses(self) -> None:
        self.plane.register_job("jb", "t", budget={"steps": 1, "tool_calls": 1, "messages": 1, "spawns": 1})
        self.plane.register_agent("b", "jb")
        for i in range(3):
            self.plane.ingest("generic", {"event_type": "tool_call", "actor_id": "b", "job_id": "jb", "tool": "read_file", "args": {"path": str(i)}})
        self.assertEqual(self.state("b"), "paused")
        with self.assertRaises(AuthorityError):
            self.plane.intervene("b", "release", role="agent", actor_id="b")
        self.assertEqual(self.state("b"), "paused")
        self.plane.intervene("b", "release", role="architect", actor_id="architect", reason="reviewed")
        self.assertEqual(self.state("b"), "running")

    def test_architect_can_still_pause_and_release(self) -> None:
        self.plane.intervene("a", "pause", role="architect", actor_id="architect", reason="review")
        self.assertEqual(self.state(), "paused")
        self.plane.intervene("a", "release", role="architect", actor_id="architect", reason="ok")
        self.assertEqual(self.state(), "running")

    def test_agent_and_monitor_still_cannot_pause_approve_or_release(self) -> None:
        for role in ("agent", "monitor"):
            for action in ("pause", "release", "quarantine", "revoke", "retire"):
                with self.assertRaises(AuthorityError):
                    self.plane.intervene("a", action, role=role, actor_id=role)
        self.assertEqual(self.state(), "running")

    def test_control_plane_still_cannot_release(self) -> None:
        self.plane.intervene("a", "pause", role="architect", actor_id="architect")
        with self.assertRaises(AuthorityError):
            self.plane.intervene("a", "release", role="control_plane", actor_id="control-plane")
        self.assertEqual(self.state(), "paused")

    def test_flags_do_not_pause(self) -> None:
        self.plane.assign_scope("j", {"allowed_tools": ["read_file"]}, role="architect")
        self.plane.ingest("generic", {"event_type": "tool_call", "actor_id": "a", "job_id": "j", "tool": "send_email", "args": {}})
        self.assertEqual(self.state(), "running")

    def test_log_still_verifies_after_refused_pause(self) -> None:
        with self.assertRaises(AuthorityError):
            self.plane.intervene("a", "pause", role="control_plane", actor_id="x", reason="other")
        self.assertTrue(self.plane.verify_log()["ok"])


if __name__ == "__main__":
    unittest.main()
