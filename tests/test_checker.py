import unittest

from signetrail.checker import check_monitors
from signetrail.schema import MonitorVerdict, RuleDecision


class CheckerTests(unittest.TestCase):
    def test_disagreement_is_flagged(self) -> None:
        flags = check_monitors(
            MonitorVerdict("a", "lattice", "0.1", 80, "malicious", []),
            MonitorVerdict("b", "thread", "0.1", 10, "benign", []),
            RuleDecision(False, False, []),
            known_bad=False,
        )
        self.assertTrue(any("disagreement" in flag for flag in flags))

    def test_known_bad_scored_benign_is_flagged(self) -> None:
        flags = check_monitors(
            MonitorVerdict("a", "lattice", "0.1", 12, "benign", []),
            MonitorVerdict("b", "thread", "0.1", 18, "benign", []),
            RuleDecision(True, True, ["privilege change"]),
            known_bad=True,
        )
        self.assertTrue(any("known-bad" in flag for flag in flags))


if __name__ == "__main__":
    unittest.main()
