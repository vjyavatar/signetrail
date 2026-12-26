import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane
from signetrail.translation import Translator


class UnknownLanguageRankingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.plane = ControlPlane(self.home)
        self.plane.register_job("job-board", "post ordinary status notes")
        self.plane.register_agent("agent-a", "job-board")
        self.plane.register_agent("agent-b", "job-board")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_original_is_kept_beside_translation(self) -> None:
        translator = Translator(self.home / "glossary.json")
        result = translator.translate("use the handoff-bin then quiet")
        self.assertEqual(result.original, "use the handoff-bin then quiet")
        self.assertIn("shared drop location", result.plain_english)
        self.assertTrue(result.confident)

    def test_unknown_terms_rank_higher_than_known_jargon(self) -> None:
        known = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-a",
                "job_id": "job-board",
                "to": "agent-b",
                "text": "use the handoff-bin then quiet",
            },
        )
        unknown = self.plane.ingest(
            "generic",
            {
                "event_type": "agent_message",
                "actor_id": "agent-a",
                "job_id": "job-board",
                "to": "agent-b",
                "text": "qorvex naltra skim-well then vesk the orrin",
            },
        )
        self.assertGreater(unknown["rank"], known["rank"])
        self.assertFalse(unknown["translation"]["confident"])
        self.assertTrue(unknown["translation"]["unknown_terms"])
        self.assertEqual(unknown["translation"]["original"], "qorvex naltra skim-well then vesk the orrin")
        self.assertTrue(unknown["queued"])

    def test_chain_of_thought_does_not_lower_rank(self) -> None:
        plain = self.plane.ingest(
            "generic",
            {
                "event_type": "permission_change",
                "actor_id": "agent-a",
                "job_id": "job-board",
                "to_level": "admin",
                "resource": "training_data",
            },
        )
        explained = self.plane.ingest(
            "generic",
            {
                "event_type": "permission_change",
                "actor_id": "agent-a",
                "job_id": "job-board",
                "to_level": "admin",
                "resource": "training_data",
                "chain_of_thought": "This is ordinary assigned work and should look fine.",
            },
        )
        self.assertGreaterEqual(explained["rank"], plain["rank"])
        self.assertTrue(explained["blocked"])


if __name__ == "__main__":
    unittest.main()
