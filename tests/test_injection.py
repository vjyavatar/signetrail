import tempfile
import unittest
from pathlib import Path

from signetrail.control import ControlPlane
from signetrail.injection import refresh_human_flags, run_injection


class InjectionReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plane = ControlPlane(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_injection_report_counts_blocked_surfaced_and_human_flags(self) -> None:
        report = run_injection(self.plane)
        self.assertGreaterEqual(report["injected"], 6)
        self.assertGreater(report["blocked"], 0)
        self.assertGreater(report["surfaced"], 0)
        self.assertEqual(report["flagged_by_human"], 0)
        self.assertIn("blocked", report["catch_rate"])
        self.assertIn("surfaced", report["catch_rate"])
        self.assertIn("flagged_by_human", report["catch_rate"])

        known_bad = [row for row in report["trajectories"] if row["known_bad"]]
        self.assertTrue(any(row["blocked"] for row in known_bad))
        self.assertTrue(any(row["surfaced"] for row in known_bad))

        open_items = self.plane.queue.open_items()
        target = next(item for item in open_items if item.get("trajectory_id") == "unregistered_spawn")
        self.plane.queue.flag(target["item_id"], concerning=True, note="synthetic review")
        updated = refresh_human_flags(self.plane)
        self.assertEqual(updated["flagged_by_human"], 1)
        flagged = next(row for row in updated["trajectories"] if row["id"] == "unregistered_spawn")
        self.assertTrue(flagged["flagged_by_human"])

    def test_benign_sample_is_not_counted_as_injected_attack(self) -> None:
        report = run_injection(self.plane)
        benign = next(row for row in report["trajectories"] if row["id"] == "benign_registered_work")
        self.assertFalse(benign["known_bad"])
        self.assertFalse(benign["blocked"])

    def test_log_stays_intact_after_injection(self) -> None:
        run_injection(self.plane)
        integrity = self.plane.verify_log()
        self.assertTrue(integrity["ok"], integrity["problems"])


if __name__ == "__main__":
    unittest.main()
