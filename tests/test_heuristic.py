"""The non-AI baseline is deterministic and documented — lock that behaviour."""

from __future__ import annotations

import unittest

from cfgreplay.differ import compare_snapshots
from cfgreplay.heuristic import MIN_SCORE, rank, score_rows
from cfgreplay.logrefs import parse_log
from cfgreplay.schema import normalize_snapshot

BASE = {
    "schema_version": 1,
    "python": {"version": "3.11.9"},
    "platform": {"image": "python:3.11-slim"},
    "packages": {"httpx": "0.27.2", "pytest": "7.4.4"},
    "locale": {"LC_ALL": "C.UTF-8"},
    "timezone": {"TZ": "UTC"},
    "settings": {"APP_REGION": "us-east-1"},
}
FAIL = {
    "schema_version": 1,
    "python": {"version": "3.11.9"},
    "platform": {"image": "python:3.11-slim"},
    "packages": {"httpx": "0.28.1", "pytest": "7.4.4"},
    "locale": {"LC_ALL": "C.UTF-8"},
    "timezone": {"TZ": "Asia/Kolkata"},
    "settings": {"APP_REGION": "eu-west-1"},
}
LOG = "\n".join([
    "report-client deps: httpx 0.28.1",
    "E       TypeError: Client.__init__() got an unexpected keyword argument 'proxies'",
])


class HeuristicTest(unittest.TestCase):
    def setUp(self):
        self.diffs = compare_snapshots(normalize_snapshot(BASE), normalize_snapshot(FAIL))
        self.log = parse_log(LOG)

    def test_version_match_wins(self):
        result = rank(self.diffs, self.log)
        self.assertFalse(result["insufficient_evidence"])
        self.assertEqual(result["hypotheses"][0]["evidence_diff_ids"], ["D01"])
        self.assertGreaterEqual(result["hypotheses"][0]["score"], MIN_SCORE)

    def test_deterministic(self):
        first = rank(self.diffs, self.log)
        second = rank(self.diffs, self.log)
        self.assertEqual(first["hypotheses"], second["hypotheses"])
        self.assertEqual(first["scores"], second["scores"])

    def test_tie_break_uses_section_order_then_key(self):
        # Documented rule: order rows by (-score, section order, key).
        diff_by_id = {d.id: d for d in self.diffs}
        section_order = {name: i for i, name in enumerate(("python", "platform", "packages", "locale", "timezone", "settings"))}
        scores = score_rows(self.diffs, parse_log("nothing relevant here"))
        expected = sorted(
            scores,
            key=lambda row: (-row["score"],
                             section_order[diff_by_id[row["diff_id"]].section],
                             diff_by_id[row["diff_id"]].key),
        )
        self.assertEqual(scores, expected)
        self.assertEqual([s["score"] for s in scores], [0] * len(scores))

    def test_abstains_without_log_evidence(self):
        result = rank(self.diffs, parse_log("all good, nothing to see"))
        self.assertTrue(result["insufficient_evidence"])
        self.assertEqual(result["hypotheses"], [])

    def test_caps_at_three_hypotheses(self):
        many = {**FAIL, "timezone": {"TZ": "Asia/Kolkata httpx"}, "settings": {"APP_REGION": "httpx"}}
        diffs = compare_snapshots(normalize_snapshot(BASE), normalize_snapshot(many))
        result = rank(diffs, parse_log(LOG + "\n httpx httpx httpx"))
        self.assertLessEqual(len(result["hypotheses"]), 3)


if __name__ == "__main__":
    unittest.main()
