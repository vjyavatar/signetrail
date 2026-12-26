import json
import tempfile
import unittest
from pathlib import Path

from signetrail.chainlog import ChainLog


class ChainLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name)
        self.log = ChainLog(home / "log.jsonl", home / "evidence" / "log.jsonl")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_append_and_verify_intact_chain(self) -> None:
        self.log.append({"event_type": "tool_call", "actor_id": "a1"})
        self.log.append({"event_type": "agent_message", "actor_id": "a1"})
        result = self.log.verify()
        self.assertTrue(result["ok"], result["problems"])
        self.assertEqual(result["length"], 2)

    def test_detects_tampered_entry(self) -> None:
        self.log.append({"event_type": "tool_call", "actor_id": "a1"})
        self.log.append({"event_type": "permission_change", "actor_id": "a1"})
        lines = self.log.path.read_text(encoding="utf-8").splitlines()
        entry = json.loads(lines[0])
        entry["event"]["actor_id"] = "tampered"
        lines[0] = json.dumps(entry)
        self.log.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = self.log.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(any("tampered" in problem or "hash mismatch" in problem for problem in result["problems"]))

    def test_detects_missing_entry(self) -> None:
        self.log.append({"event_type": "tool_call", "actor_id": "a1"})
        self.log.append({"event_type": "agent_spawn", "actor_id": "a1"})
        self.log.append({"event_type": "data_write", "actor_id": "a1"})
        lines = self.log.path.read_text(encoding="utf-8").splitlines()
        self.log.path.write_text(lines[0] + "\n" + lines[2] + "\n", encoding="utf-8")
        result = self.log.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(any("missing" in problem or "broken chain" in problem for problem in result["problems"]))

    def test_evidence_copy_is_written(self) -> None:
        self.log.append({"event_type": "tool_call", "actor_id": "a1"})
        evidence = self.log.verify_copy()
        self.assertTrue(evidence["ok"], evidence["problems"])
        self.assertEqual(evidence["length"], 1)


if __name__ == "__main__":
    unittest.main()
