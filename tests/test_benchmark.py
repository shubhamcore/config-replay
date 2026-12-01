"""Regression tests for method attribution and primary-cause scoring."""

from types import SimpleNamespace
from unittest import TestCase, mock

from benchmark import run_benchmark as bench


class BenchmarkTests(TestCase):
    def test_secondary_citation_does_not_count_as_primary(self):
        label = {"expected_diff": {"section": "packages", "key": "httpx"}}
        diffs = {
            "D1": SimpleNamespace(section="timezone", key="TZ"),
            "D2": SimpleNamespace(section="packages", key="httpx"),
        }
        ranking = bench.evaluate_ranking([{"evidence_diff_ids": ["D1", "D2"]}], label, diffs)
        self.assertEqual(ranking, {"top1": False, "top3": False})

    def test_ai_abstention_does_not_inherit_the_heuristic_fix(self):
        runner = {"status": "completed"}
        good = {"snapshot": {"ready": True}, "result": {**runner, "test_outcome": "pass"}, "run_id": "good"}
        bad = {"snapshot": {"ready": True}, "result": {**runner, "test_outcome": "fail"}, "run_id": "bad"}
        diag = {
            "heuristic": {"hypotheses": [{"proposed_change_id": "CH_PIN_HTTPX_027"}],
                          "insufficient_evidence": False},
            "ai": {"hypotheses": [], "insufficient_evidence": True, "status": "insufficient"},
        }
        with (
            mock.patch.object(bench, "Store") as store,
            mock.patch.object(bench, "compare_snapshots", return_value=[]),
            mock.patch.object(bench, "diagnose_session", return_value=diag),
            mock.patch.object(bench, "measure_change", wraps=bench.measure_change) as measure,
            mock.patch.object(bench, "verify_change", return_value={
                "verdict_key": "verified", "run_id": "fix", "result": {"exit_code": 0}
            }) as verify,
        ):
            store.return_value.load_session.return_value = {"runs": {"baseline": good, "failing": bad}}
            row = bench.run_case({"id": "hero_httpx_proxies"}, do_verify=True, use_ai=True)
        self.assertEqual(measure.call_count, 2)
        verify.assert_called_once_with("hero_httpx_proxies", "CH_PIN_HTTPX_027")
        self.assertEqual(row["heuristic"]["verification"]["verdict"], "verified")
        self.assertEqual(row["ai"]["verification"]["verdict"], "no_suggestion")
