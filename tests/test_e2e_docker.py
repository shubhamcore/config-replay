"""Real Docker end-to-end verification for the hero case.

This test actually builds two images, runs the bundled test in each, and then
applies the intended change and the irrelevant change and reruns. It is the
"at least one real end-to-end Docker run" requirement.

Skipped automatically (not failed) when Docker is unavailable, so unit-only
workflows still pass. Expect ~60-90 s on a warm image cache.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from cfgreplay.orchestrator import runner_availability


def docker_ready() -> bool:
    try:
        return bool(runner_availability().get("available"))
    except Exception:
        return False


@unittest.skipUnless(docker_ready(), "Docker daemon unavailable — real-run test skipped")
class HeroDockerEndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cfgreplay.orchestrator import capture_session
        from cfgreplay.store import Store

        data = tempfile.TemporaryDirectory(prefix="cfgreplay-e2e-")
        cls.addClassCleanup(data.cleanup)
        data_override = patch.dict(os.environ, {"CFG_DATA_DIR": data.name})
        data_override.start()
        cls.addClassCleanup(data_override.stop)

        cls.case_id = "hero_httpx_proxies"
        cls.session = capture_session(cls.case_id, force=True)
        cls.store = Store()
        # reset any prior verification history for a clean start
        session = cls.store.load_session(cls.case_id)
        session["verifications"] = []
        session["diagnosis"] = None
        cls.store.save_session(session)

    def test_1_baseline_passes_and_failing_fails(self):
        baseline = self.session["runs"]["baseline"]
        failing = self.session["runs"]["failing"]
        self.assertEqual(baseline["result"]["test_outcome"], "pass", "baseline must PASS")
        self.assertEqual(baseline["result"]["exit_code"], 0)
        self.assertEqual(failing["result"]["test_outcome"], "fail", "failing env must FAIL")
        self.assertNotEqual(failing["result"]["exit_code"], 0)
        self.assertIn("unexpected keyword argument 'proxies'", failing["stdout"])

    def test_2_runs_share_one_app_revision(self):
        self.assertEqual(self.session["runs"]["baseline"]["app_revision"],
                         self.session["runs"]["failing"]["app_revision"])

    def test_3_snapshots_are_real_and_show_exact_version_flip(self):
        baseline = self.session["runs"]["baseline"]["snapshot"]
        failing = self.session["runs"]["failing"]["snapshot"]
        self.assertEqual(baseline["packages"]["httpx"], "0.27.2")
        self.assertEqual(failing["packages"]["httpx"], "0.28.1")
        self.assertEqual(baseline["source"], "docker-run")
        self.assertEqual(failing["source"], "docker-run")

    def test_4_irrelevant_change_still_fails(self):
        from cfgreplay.orchestrator import verify_change

        run = verify_change(self.case_id, "CH_TZ_UTC")
        self.assertEqual(run["verdict_key"], "still_fails")
        self.assertEqual(run["verdict"], "Test still fails")
        self.assertNotEqual(run["result"]["exit_code"], 0)

    def test_5_intended_change_verified(self):
        from cfgreplay.orchestrator import verify_change

        run = verify_change(self.case_id, "CH_PIN_HTTPX_027")
        self.assertEqual(run["verdict_key"], "verified")
        self.assertEqual(run["verdict"], "Verified for this test")
        self.assertEqual(run["result"]["exit_code"], 0)
        changed = {(d["section"], d["key"]): d for d in run["verification_diff"]["diffs"]}
        self.assertEqual(changed[("packages", "httpx")]["after"], "0.27.2")
        # the failing run itself is preserved
        session = self.store.load_session(self.case_id)
        self.assertEqual(session["runs"]["failing"]["result"]["test_outcome"], "fail")
        self.assertEqual(len(session["verifications"]), 2)


if __name__ == "__main__":
    unittest.main()
