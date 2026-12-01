"""Verification result handling and the apply-change logic.

These tests use a fake runner so they are fast and Docker-free; the real
Docker end-to-end path is covered by ``test_e2e_docker.py``.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cfgreplay import orchestrator as orch
from cfgreplay.fixtures import FixtureError, change_by_id, load_case
from cfgreplay.store import Store
from cfgreplay.workspace import EnvConfig, apply_change, describe_change_effect, env_config_from_variant

SNAPSHOT = {
    "schema_version": 1, "source": "fake",
    "python": {"version": "3.11.9", "implementation": "CPython", "executable": "/usr/local/bin/python"},
    "platform": {"image": "python:3.11-slim", "os": "Linux", "arch": "x86_64"},
    "packages": {"httpx": "0.28.1", "pytest": "7.4.4"},
    "locale": {"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "preferred_encoding": "UTF-8", "setlocale": "C"},
    "timezone": {"TZ": "Asia/Kolkata", "resolved": "IST"},
    "settings": {"APP_REGION": "eu-west-1"},
}


class ApplyChangeTest(unittest.TestCase):
    def setUp(self):
        self.case = load_case("hero_httpx_proxies")
        self.failing = env_config_from_variant(self.case["variants"]["failing"])

    def test_package_pin_replaces_not_updates_in_place(self):
        change = change_by_id(self.case, "CH_PIN_HTTPX_027")
        applied = apply_change(self.failing, change)
        self.assertIn("httpx==0.27.2", applied.install)
        self.assertNotIn("httpx==0.28.1", applied.install)
        # the original config is untouched
        self.assertIn("httpx==0.28.1", self.failing.install)

    def test_env_var_change(self):
        change = change_by_id(self.case, "CH_TZ_UTC")
        applied = apply_change(self.failing, change)
        self.assertEqual(applied.env["TZ"], "UTC")
        self.assertEqual(self.failing.env["TZ"], "Asia/Kolkata")

    def test_effect_description(self):
        change = change_by_id(self.case, "CH_PIN_HTTPX_027")
        applied = apply_change(self.failing, change)
        effect = describe_change_effect(self.failing, applied, change)
        self.assertIn("0.28.1", effect["text"])
        self.assertIn("0.27.2", effect["text"])

    def test_unsupported_change_id_rejected(self):
        with self.assertRaises(FixtureError):
            change_by_id(self.case, "CH_NOT_REAL")


class FakeRunner:
    """Returns scripted outcomes; records what it was asked to run."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def build_image(self, tag, base, install, fixture_dir):
        self.calls.append({"kind": "build", "base": base, "install": list(install)})
        return tag

    def run(self, tag, command, env, mount_dir, label):
        outcome = self.outcomes.pop(0)
        self.calls.append({"kind": "run", "command": command, "env": dict(env)})
        if outcome == "unavailable":
            from runner.docker_runner import RunResult

            return RunResult(status="error", test_outcome="error", exit_code=None, duration_ms=0,
                             stdout="", stderr="daemon died", snapshot=None, runner="docker",
                             image_ref=tag, command=command, note="fake failure")
        from runner.docker_runner import RunResult

        snapshot = dict(SNAPSHOT)
        pinned = "httpx==0.27.2" in self.calls[-2]["install"] if len(self.calls) >= 2 else False
        snapshot["packages"] = {"httpx": "0.27.2" if pinned else "0.28.1", "pytest": "7.4.4"}
        snapshot["timezone"] = {"TZ": env.get("TZ", ""), "resolved": "X"}
        return RunResult(status="completed", test_outcome=outcome, exit_code=0 if outcome == "pass" else 1,
                         duration_ms=42, stdout="tests/test_httpx_client.py\n", stderr="",
                         snapshot=snapshot, runner="docker", image_ref=tag, command=command)

    def availability(self):
        return {"available": True, "reason": "fake"}


class VerificationHandlingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name))
        self.case = load_case("hero_httpx_proxies")

    def _seed_session(self):
        from cfgreplay.logrefs import parse_log

        runs = {}
        for kind, outcome in (("baseline", "pass"), ("failing", "fail")):
            runs[kind] = {
                "run_id": f"{kind}-1", "case_id": self.case["id"], "kind": kind, "label": kind,
                "created_at": "2026-11-30T00:00:00Z", "test": self.case["test"],
                "environment": env_config_from_variant(self.case["variants"][kind]).to_dict(),
                "app_revision": orch._app_digest(Path(self.case["_dir"])),
                "result": {"status": "completed", "test_outcome": outcome, "exit_code": 0 if outcome == "pass" else 1,
                           "duration_ms": 10, "runner": "fake", "image_ref": "img", "command": [], "note": None},
                "stdout": "E TypeError: unexpected keyword 'proxies'", "stderr": "",
                "snapshot": {**SNAPSHOT, "packages": {"httpx": "0.27.2" if outcome == "pass" else "0.28.1"}},
                "snapshot_error": None, "log": parse_log("x").to_dict(),
            }
        self.store.save_session({
            "case_id": self.case["id"], "title": self.case["title"], "summary": "", "family": "dependency",
            "runnable": True, "captured_at": "2026-11-30T00:00:00Z", "runs": runs,
            "verifications": [], "diagnosis": None,
        })

    def _verify(self, outcomes):
        fake = FakeRunner(outcomes)
        with mock.patch.object(orch, "Store", lambda: self.store), \
             mock.patch.object(orch, "runner_for", lambda case_id: fake), \
             mock.patch.object(orch, "_app_dir", lambda case: Path("/tmp")):
            run = orch.verify_change(self.case["id"], "CH_PIN_HTTPX_027")
        return run, fake

    def test_verified_when_rerun_passes(self):
        self._seed_session()
        run, fake = self._verify(["pass"])
        self.assertEqual(run["verdict_key"], "verified")
        self.assertEqual(run["verdict"], "Verified for this test")
        self.assertIsNotNone(run["verification_diff"])
        changed = {(d["section"], d["key"]): d for d in run["verification_diff"]["diffs"]}
        self.assertEqual(changed[("packages", "httpx")]["after"], "0.27.2")
        # same command as the fixture defined; the app revision is the fixture app's real digest
        self.assertEqual(fake.calls[-1]["command"], self.case["test"]["command"])
        from cfgreplay.orchestrator import _app_digest
        self.assertEqual(run["app_revision"], _app_digest(Path(self.case["_dir"])))

    def test_still_fails_when_rerun_fails(self):
        self._seed_session()
        run, _ = self._verify(["fail"])
        self.assertEqual(run["verdict_key"], "still_fails")
        self.assertEqual(run["verdict"], "Test still fails")

    def test_unavailable_when_runner_errors(self):
        self._seed_session()
        run, _ = self._verify(["unavailable"])
        self.assertEqual(run["verdict_key"], "unavailable")
        self.assertEqual(run["verdict"], "Rerun unavailable")
        self.assertIsNone(run["verification_diff"])

    def test_verifications_stack_and_session_survives(self):
        self._seed_session()
        self._verify(["fail"])
        self._verify(["pass"])
        session = self.store.load_session(self.case["id"])
        self.assertEqual(len(session["verifications"]), 2)
        self.assertEqual(session["verifications"][0]["verdict_key"], "verified")
        self.assertEqual(session["verifications"][1]["verdict_key"], "still_fails")
        # baseline and failing runs are preserved untouched
        self.assertEqual(session["runs"]["baseline"]["result"]["test_outcome"], "pass")
        self.assertEqual(session["runs"]["failing"]["result"]["test_outcome"], "fail")

    def test_stale_capture_rejected_before_running(self):
        self._seed_session()
        session = self.store.load_session(self.case["id"])
        session["runs"]["failing"]["app_revision"] = "old-revision"
        self.store.save_session(session)
        with self.assertRaisesRegex(orch.RunnerFailure, "Re-capture"):
            self._verify([])

    def test_unsupported_change_rejected_before_running(self):
        self._seed_session()
        fake = FakeRunner([])
        with mock.patch.object(orch, "Store", lambda: self.store), \
             mock.patch.object(orch, "runner_for", lambda case_id: fake):
            with self.assertRaises(FixtureError):
                orch.verify_change(self.case["id"], "CH_DROP_TABLES")
        self.assertEqual(fake.calls, [])


class ImportedSessionTest(unittest.TestCase):
    def test_import_is_capture_free_and_not_verifiable(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        body = {
            "title": "Pasted evidence",
            "baseline": {**SNAPSHOT, "packages": {"httpx": "0.27.2"}},
            "failing": SNAPSHOT,
            "log": "E TypeError: unexpected keyword 'proxies'",
        }
        with mock.patch.object(orch, "Store", lambda: store):
            session = orch.import_session(body)
            view = orch.session_view(session["case_id"])
        self.assertTrue(view["imported"])
        self.assertFalse(view["verifiable"])
        self.assertTrue(view["captured"])
        self.assertEqual(view["diff"]["summary"]["total"], 2)  # packages.httpx + timezone.TZ
        with mock.patch.object(orch, "Store", lambda: store):
            with self.assertRaises(Exception):
                orch.verify_change(session["case_id"], "CH_PIN_HTTPX_027")

    def test_imported_secret_setting_rejected(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(orch, "Store", lambda: Store(Path(tmp.name))):
            with self.assertRaises(Exception):
                orch.import_session({
                    "baseline": SNAPSHOT,
                    "failing": {**SNAPSHOT, "settings": {"APP_API_KEY": "hunter2"}},
                    "log": "boom",
                })


if __name__ == "__main__":
    unittest.main()
