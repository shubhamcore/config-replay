"""Orchestration: capture environments, diagnose, verify.

All test execution goes through the fixture case definitions; the browser can
only reference fixture IDs, supported change IDs and server-defined commands.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from .ai import AIConfig, AIUnavailable, diagnose, validate_output
from .differ import compare_snapshots, diff_index, summarize
from .fixtures import FixtureError, HERO_CASE_ID, change_by_id, list_cases, load_case
from .heuristic import rank as heuristic_rank
from .logrefs import parse_log
from .schema import normalize_snapshot
from .store import Store, new_run_id, now_iso
from .workspace import EnvConfig, apply_change, env_config_from_variant, rerun_environment

FIXTURE_DIR_NAME = "app"
_RUNNERS: dict[str, Any] = {}
_RUNS_LOCK = threading.Lock()
_CASE_LOCKS: dict[str, threading.Lock] = {}


def _case_lock(case_id: str) -> threading.Lock:
    with _RUNS_LOCK:
        return _CASE_LOCKS.setdefault(case_id, threading.Lock())


def runner_for(case_id: str):
    """One DockerRunner per data root (keeps its scratch dirs together)."""
    from runner.docker_runner import DockerRunner

    key = str(Store().root)
    if key not in _RUNNERS:
        workdir = Path(key) / "runner-work"
        _RUNNERS[key] = DockerRunner(workdir,
                                     timeout_s=int(os.environ.get("CFG_RUN_TIMEOUT_S", "180")))
    return _RUNNERS[key]


def runner_availability() -> dict[str, Any]:
    try:
        return runner_for("probe").availability()
    except Exception as exc:  # pragma: no cover - defensive
        return {"available": False, "reason": f"runner error: {exc}"}


def _app_digest(case_dir: Path) -> str:
    digest = hashlib.sha256()
    app = case_dir / FIXTURE_DIR_NAME
    for path in sorted(app.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            digest.update(path.relative_to(app).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def image_tag_for(case: dict[str, Any], config: EnvConfig, app_digest: str) -> str:
    digest = hashlib.sha256(f"{config.fingerprint}|{app_digest}".encode()).hexdigest()[:10]
    return f"cfgreplay/{case['id']}:{digest}"


def _app_dir(case: dict[str, Any]) -> Path:
    return Path(case["_dir"]) / FIXTURE_DIR_NAME


def load_case_or_import(case_id: str) -> dict[str, Any]:
    """Fixture case, or a read-only case-lite for an imported session."""
    if case_id.startswith(IMPORT_CASE_PREFIX):
        session = Store().load_session(case_id)
        if not session or not session.get("imported"):
            raise FixtureError(f"unknown imported case {case_id!r}")
        return {
            "id": case_id,
            "title": session.get("title", "Imported comparison"),
            "summary": session.get("summary", ""),
            "family": "import",
            "runnable": False,
            "imported": True,
            "test": session.get("test") or {"name": "imported test", "file": "", "command": []},
            "variants": {},
            "supported_changes": [],
            "_dir": "",
        }
    return load_case(case_id)


def execute(case: dict[str, Any], config: EnvConfig, kind: str, label: str,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the env image (cached) and run the case's test command. Returns a run record."""
    store = Store()
    app_digest = _app_digest(Path(case["_dir"]))
    tag = image_tag_for(case, config, app_digest)
    runner = runner_for(case["id"])
    runner.build_image(tag, config.base_image, list(config.install), _app_dir(case))
    env = dict(config.env)
    env["CFG_IMAGE"] = config.base_image
    result = runner.run(tag, list(case["test"]["command"]), env, _app_dir(case), label=case["id"])
    snapshot = None
    snapshot_error = None
    if result.snapshot:
        try:
            snapshot = normalize_snapshot({**result.snapshot, "source": "docker-run"}, origin="probe")
        except Exception as exc:  # SnapshotError
            snapshot_error = str(exc)
    run = {
        "run_id": new_run_id(kind),
        "case_id": case["id"],
        "kind": kind,
        "label": label,
        "created_at": now_iso(),
        "test": case["test"],
        "environment": config.to_dict(),
        "app_revision": app_digest,
        "result": {
            "status": result.status,
            "test_outcome": result.test_outcome,
            "exit_code": result.exit_code,
            "duration_ms": result.duration_ms,
            "runner": result.runner,
            "image_ref": result.image_ref,
            "command": result.command,
            "note": result.note,
        },
        "stdout": result.stdout,
        "stderr": result.stderr,
        "snapshot": snapshot,
        "snapshot_error": snapshot_error,
    }
    if extra:
        run.update(extra)
    run["log"] = parse_log((result.stdout or "") + (("\n" + result.stderr) if result.stderr else "")).to_dict()
    store.save_run(run)
    return run


# ---------------------------------------------------------------------------
# Session capture
# ---------------------------------------------------------------------------

def _empty_session(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_id": case["id"],
        "title": case["title"],
        "summary": case.get("summary", ""),
        "family": case.get("family", "unknown"),
        "runnable": case["runnable"],
        "captured_at": None,
        "runs": {},
        "verifications": [],
        "diagnosis": None,
    }


def capture_session(case_id: str, force: bool = False) -> dict[str, Any]:
    """Run baseline + failing environments for a case and store the session."""
    case = load_case(case_id)
    store = Store()
    if not force:
        existing = store.load_session(case_id)
        if existing and existing.get("runs", {}).get("baseline") and existing.get("runs", {}).get("failing"):
            return existing
    if not case["runnable"]:
        session = _imported_fixture_session(case)
        store.save_session(session)
        return session

    with _case_lock(case_id):
        session = _empty_session(case)
        for name in ("baseline", "failing"):
            config = env_config_from_variant(case["variants"][name])
            label = "Baseline" if name == "baseline" else "Failing env"
            try:
                run = execute(case, config, kind=name, label=label)
            except Exception as exc:
                raise RunnerFailure(f"{name} capture failed: {exc}") from exc
            session["runs"][name] = run
        session["captured_at"] = now_iso()
        session["app_revision"] = session["runs"]["baseline"].get("app_revision")
        store.save_session(session)
        return session


class RunnerFailure(RuntimeError):
    """Docker/runner could not complete a required run."""


def _imported_fixture_session(case: dict[str, Any]) -> dict[str, Any]:
    """Build a diagnosis-only session from bundled snapshot/log files."""
    store = Store()
    case_dir = Path(case["_dir"])
    snapshots = case["snapshots"]
    baseline = normalize_snapshot(
        json.loads((case_dir / snapshots["baseline"]).read_text(encoding="utf-8")), origin="bundled baseline")
    failing = normalize_snapshot(
        json.loads((case_dir / snapshots["failing"]).read_text(encoding="utf-8")), origin="bundled failing")
    log_doc = parse_log((case_dir / snapshots["log"]).read_text(encoding="utf-8"))
    runs = {}
    for name, snapshot, outcome, label in (
        ("baseline", baseline, "pass", "Baseline (exported, not executed)"),
        ("failing", failing, "fail", "Failing env (exported, not executed)"),
    ):
        run = {
            "run_id": new_run_id(f"import-{name}"), "case_id": case["id"], "kind": name, "label": label,
            "created_at": now_iso(), "test": case["test"], "environment": None, "app_revision": None,
            "result": {"status": "imported", "test_outcome": outcome, "exit_code": None, "duration_ms": 0,
                       "runner": "none", "image_ref": None, "command": [],
                       "note": "Imported snapshot; no test was executed."},
            "stdout": log_doc.raw if name == "failing" else "", "stderr": "",
            "snapshot": snapshot, "snapshot_error": None,
            "log": (log_doc if name == "failing" else parse_log("")).to_dict(),
        }
        store.save_run(run)
        runs[name] = run
    previous = store.load_session(case["id"]) or {}
    return {
        "case_id": case["id"], "title": case["title"], "summary": case.get("summary", ""),
        "family": case.get("family", "import"), "runnable": False, "imported": True,
        "supported_changes": [], "test": case["test"], "captured_at": now_iso(),
        "runs": runs, "verifications": [], "diagnosis": previous.get("diagnosis"),
    }


# ---------------------------------------------------------------------------
# Diff + diagnosis
# ---------------------------------------------------------------------------

def compute_diff(session: dict[str, Any]) -> dict[str, Any]:
    baseline = session.get("runs", {}).get("baseline", {})
    failing = session.get("runs", {}).get("failing", {})
    if not baseline.get("snapshot") or not failing.get("snapshot"):
        return {"available": False, "reason": "A snapshot is missing; cannot diff.", "diffs": [], "summary": None}
    diffs = compare_snapshots(baseline["snapshot"], failing["snapshot"])
    return {
        "available": True,
        "before_label": "Baseline (known-good)",
        "after_label": "Failing env",
        "diffs": [d.to_dict() for d in diffs],
        "summary": summarize(diffs),
    }


def diagnose_session(case_id: str, mode: str = "auto", *, persist: bool = True) -> dict[str, Any]:
    """mode = auto | ai | heuristic. 'auto' uses AI when configured, else heuristic."""
    case = load_case_or_import(case_id)
    store = Store()
    session = store.load_session(case_id)
    if not session or not session.get("runs", {}).get("baseline"):
        raise RunnerFailure("Capture the case before diagnosing it.")
    baseline, failing = session["runs"]["baseline"], session["runs"]["failing"]
    if not baseline.get("snapshot") or not failing.get("snapshot"):
        raise RunnerFailure("Snapshots missing; cannot diagnose.")
    diffs = compare_snapshots(baseline["snapshot"], failing["snapshot"])
    log = parse_log((failing.get("stdout") or "") + ("\n" + failing["stderr"] if failing.get("stderr") else ""))

    ai_config = AIConfig.from_env()
    use_ai = mode == "ai" or (mode == "auto" and ai_config.configured)
    record: dict[str, Any] = {
        "created_at": now_iso(),
        "mode": mode,
        "ai_status": ai_config.public_status(),
        "heuristic": None,
        "ai": None,
    }
    heuristic = heuristic_rank(diffs, log)
    # The non-AI baseline may propose a change too: map each hypothesis's first
    # evidence row to the fixture change whose target is that field. This is a
    # plain field lookup on server-defined data — no evaluation labels involved.
    diff_by_id = {d.id: d.to_dict() for d in diffs}
    for hypothesis in heuristic["hypotheses"]:
        hypothesis["proposed_change_id"] = None
        for diff_id in hypothesis["evidence_diff_ids"]:
            row = diff_by_id.get(diff_id)
            if row is None:
                continue
            change = change_suggestion_for_diff(case, row)
            if change is not None:
                hypothesis["proposed_change_id"] = change["id"]
                break
    record["heuristic"] = {
        "hypotheses": heuristic["hypotheses"],
        "insufficient_evidence": heuristic["insufficient_evidence"],
        "reason": heuristic.get("reason"),
        "scores": heuristic["scores"],
    }

    if use_ai and ai_config.configured:
        try:
            ai_result = diagnose(ai_config, diffs, log, case["supported_changes"], case["test"]["name"])
            record["ai"] = ai_result
        except AIUnavailable as exc:
            record["ai"] = {"status": "unavailable", "hypotheses": [], "insufficient_evidence": False,
                            "reason": str(exc), "validation_notes": []}
        except Exception as exc:  # validate_output may surface odd provider payloads
            record["ai"] = {"status": "unavailable", "hypotheses": [], "insufficient_evidence": False,
                            "reason": f"AI diagnosis failed: {exc}", "validation_notes": []}
    else:
        status = ai_config.public_status()
        reason = status["reason"]["unconfigured"] if isinstance(status.get("reason"), dict) else status.get("reason")
        if mode == "heuristic":
            reason = "Non-AI baseline requested; AI diagnosis not run."
        record["ai"] = {
            "status": "unavailable",
            "hypotheses": [],
            "insufficient_evidence": False,
            "reason": reason,
            "validation_notes": [],
        }

    if persist:
        with _case_lock(case_id):
            current = store.load_session(case_id)
            if not current or current.get("runs", {}).get("failing", {}).get("run_id") != failing["run_id"]:
                raise RunnerFailure("The capture changed during diagnosis. Run diagnosis again.")
            current["diagnosis"] = record
            store.save_session(current)
    return record


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def verify_change(case_id: str, change_id: str) -> dict[str, Any]:
    """Apply one supported change to the failing env and rerun the same test."""
    case = load_case(case_id)
    if not case["runnable"]:
        raise RunnerFailure("This case has no runnable fixture; rerun is unavailable.")
    change = change_by_id(case, change_id)  # raises FixtureError for unsupported ids
    store = Store()
    failing_config = env_config_from_variant(case["variants"]["failing"])
    applied = apply_change(failing_config, change)
    with _case_lock(case_id):
        session = store.load_session(case_id)
        if not session or not session.get("runs", {}).get("failing"):
            raise RunnerFailure("Capture the case before verifying a change.")
        failing_run = session["runs"]["failing"]
        revision = _app_digest(Path(case["_dir"]))
        result = failing_run["result"]
        if (result["status"], result["test_outcome"]) != ("completed", "fail"):
            raise RunnerFailure("Capture a completed failing test before verifying a change.")
        if (failing_run.get("app_revision") != revision or failing_run["test"] != case["test"]
                or failing_run["environment"] != failing_config.to_dict()):
            raise RunnerFailure("The fixture changed since capture. Re-capture before verifying.")
        try:
            run = execute(case, applied, kind="verification", label=f"Verify: {change['label']}",
                          extra={"change_id": change_id, "change_label": change["label"],
                                 "change_kind": change["kind"]})
        except Exception as exc:
            raise RunnerFailure(f"Verification rerun could not complete: {exc}") from exc
        if run["app_revision"] != revision:
            raise RunnerFailure("The application revision changed during the rerun. Re-capture and try again.")
        if run["result"]["status"] != "completed" or not run["snapshot"]:
            outcome = "unavailable"
        elif run["result"]["test_outcome"] == "pass":
            outcome = "verified"
        else:
            outcome = "still_fails"
        run["verdict"] = {
            "verified": "Verified for this test",
            "still_fails": "Test still fails",
            "unavailable": "Rerun unavailable",
        }[outcome]
        run["verdict_key"] = outcome

        run["parent_run_id"] = failing_run["run_id"]
        verification_diff = None
        if failing_run.get("snapshot") and run.get("snapshot"):
            failing_norm = failing_run["snapshot"]
            verified_norm = run["snapshot"]
            diffs = compare_snapshots(failing_norm, verified_norm)
            verification_diff = {
                "before_label": "Failing env",
                "after_label": f"Verification ({change['label']})",
                "diffs": [d.to_dict() for d in diffs],
                "summary": summarize(diffs),
            }
        run["verification_diff"] = verification_diff
        session["verifications"].insert(0, run)
        session["verifications"] = session["verifications"][:12]
        store.save_session(session)
    return run


def rerun_failing(case_id: str) -> dict[str, Any]:
    """Re-run the failing environment *unchanged* (honesty check for demos).

    Stored as a verification-style run so the top bar can show that the same
    environment still fails; the original failing run stays untouched.
    """
    case = load_case(case_id)
    if not case["runnable"]:
        raise RunnerFailure("This case has no runnable fixture; rerun is unavailable.")
    store = Store()
    session = store.load_session(case_id)
    if not session or not session.get("runs", {}).get("failing"):
        raise RunnerFailure("Capture the case first.")
    failing_config = env_config_from_variant(case["variants"]["failing"])
    with _case_lock(case_id):
        try:
            run = execute(case, failing_config, kind="rerun_failing", label="Re-run failing env (unchanged)")
        except Exception as exc:
            raise RunnerFailure(f"Re-run could not complete: {exc}") from exc
        outcome = ("unavailable" if run["result"]["status"] != "completed"
                   else "still_fails" if run["result"]["test_outcome"] != "pass" else "verified")
        run["verdict"] = {"verified": "Verified for this test", "still_fails": "Test still fails",
                          "unavailable": "Rerun unavailable"}[outcome]
        run["verdict_key"] = outcome
        run["verification_diff"] = None
        session.setdefault("rerun_failing", []).insert(0, run)
        session["rerun_failing"] = session["rerun_failing"][:6]
        store.save_session(session)
    return run


# ---------------------------------------------------------------------------
# Imported evidence (diagnosis only — never executed)
# ---------------------------------------------------------------------------

IMPORT_CASE_PREFIX = "import-"


def import_session(body: dict[str, Any]) -> dict[str, Any]:
    """Accept two user-supplied snapshots plus a failing log; diagnosis only.

    Nothing imported is ever executed and reruns are always unavailable.
    """
    baseline_raw = body.get("baseline")
    failing_raw = body.get("failing")
    log_text = body.get("log")
    title = body.get("title") or "Imported environment comparison"
    if not isinstance(baseline_raw, dict) or not isinstance(failing_raw, dict):
        raise SnapshotError("baseline and failing snapshots are required JSON objects")
    if not isinstance(log_text, str) or not log_text.strip():
        raise SnapshotError("a failing test log (string) is required")
    baseline = normalize_snapshot(baseline_raw, origin="imported baseline")
    failing = normalize_snapshot(failing_raw, origin="imported failing")
    test_name = str(body.get("test_name") or "imported test")

    slug = re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")[:40] or "case"
    case_id = f"{IMPORT_CASE_PREFIX}{slug}-{_short_hash(baseline, failing, log_text)}"
    log_doc = parse_log(log_text)
    baseline_run = {
        "run_id": new_run_id("import-baseline"), "case_id": case_id, "kind": "baseline",
        "label": "Imported baseline (not executed)", "created_at": now_iso(),
        "test": {"name": test_name, "file": "", "command": []},
        "environment": None, "app_revision": None,
        "result": {"status": "imported", "test_outcome": "pass", "exit_code": None,
                   "duration_ms": 0, "runner": "none", "image_ref": None, "command": [],
                   "note": "Imported snapshot; no test was executed."},
        "stdout": "", "stderr": "", "snapshot": baseline, "snapshot_error": None,
        "log": parse_log("").to_dict(),
    }
    failing_run = {
        "run_id": new_run_id("import-failing"), "case_id": case_id, "kind": "failing",
        "label": "Imported failing env (not executed)", "created_at": now_iso(),
        "test": {"name": test_name, "file": "", "command": []},
        "environment": None, "app_revision": None,
        "result": {"status": "imported", "test_outcome": "fail", "exit_code": None,
                   "duration_ms": 0, "runner": "none", "image_ref": None, "command": [],
                   "note": "Imported failing log; no test was executed."},
        "stdout": log_doc.raw, "stderr": "", "snapshot": failing, "snapshot_error": None,
        "log": log_doc.to_dict(),
    }
    store = Store()
    store.save_run(baseline_run)
    store.save_run(failing_run)
    session = {
        "case_id": case_id, "title": str(title), "summary": "Imported snapshots; reruns are unavailable.",
        "family": "import", "runnable": False, "imported": True,
        "supported_changes": [], "test": {"name": test_name, "file": "", "command": []},
        "captured_at": now_iso(),
        "runs": {"baseline": baseline_run, "failing": failing_run},
        "verifications": [], "diagnosis": None,
    }
    store.save_session(session)
    return session


def _short_hash(*parts: Any) -> str:
    payload = json.dumps(parts, sort_keys=True, default=str).encode()
    return hashlib.sha256(payload).hexdigest()[:8]


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def _run_view(run: dict[str, Any] | None) -> dict[str, Any] | None:
    if not run:
        return None
    return {
        "run_id": run["run_id"],
        "kind": run["kind"],
        "label": run["label"],
        "created_at": run["created_at"],
        "test": run["test"],
        "environment": run["environment"],
        "result": run["result"],
        "snapshot": run["snapshot"],
        "stdout": run["stdout"],
        "stderr": run["stderr"],
        "log": run["log"],
        "change_id": run.get("change_id"),
        "change_label": run.get("change_label"),
        "verdict": run.get("verdict"),
        "verdict_key": run.get("verdict_key"),
        "verification_diff": run.get("verification_diff"),
        "app_revision": run.get("app_revision"),
        "snapshot_error": run.get("snapshot_error"),
        "parent_run_id": run.get("parent_run_id"),
    }


def session_view(case_id: str) -> dict[str, Any]:
    case = load_case_or_import(case_id)
    session = Store().load_session(case_id)
    view: dict[str, Any] = {
        "case": {
            "id": case["id"],
            "title": case["title"],
            "summary": case.get("summary", ""),
            "family": case.get("family", "unknown"),
            "runnable": case["runnable"],
            "test": case["test"],
            "supported_changes": case["supported_changes"],
            "env_variants": case["variants"],
            "is_hero": case["id"] == HERO_CASE_ID,
        },
        "captured": bool(session and session.get("runs")),
        "captured_at": session.get("captured_at") if session else None,
        "capture_error": session.get("capture_error") if session else None,
        "runs": {},
        "diff": None,
        "diagnosis": session.get("diagnosis") if session else None,
        "verifications": [],
        "rerun": None,
        "runner": runner_availability(),
        "ai": AIConfig.from_env().public_status(),
    }
    if session and session.get("runs"):
        view["runs"] = {name: _run_view(run) for name, run in session["runs"].items()}
        view["diff"] = compute_diff(session)
        view["verifications"] = [_run_view(run) for run in session.get("verifications", [])]
        view["reruns_failing"] = [_run_view(run) for run in session.get("rerun_failing", [])]
        if not case.get("imported"):
            view["supported_change_view"] = [
                {**c, "effect_preview": rerun_environment(case, c["id"])["effect"]}
                for c in case["supported_changes"]
            ]
        else:
            view["supported_change_view"] = []
        view["verifiable"] = bool(case["runnable"]) and not case.get("imported")
    else:
        view["verifiable"] = bool(case["runnable"]) and not case.get("imported")
    if case.get("imported"):
        view["imported"] = True
        view["captured"] = True
    return view


def change_suggestion_for_diff(case: dict[str, Any], diff: dict[str, Any]) -> dict[str, Any] | None:
    """Map a difference row to the supported change that addresses it (target match)."""
    for change in case["supported_changes"]:
        target = change["target"]
        if target["section"] != diff["section"]:
            continue
        if change["kind"] in {"package_pin", "env_var"} and target["key"] == diff["key"]:
            return change
        if change["kind"] == "python_version" and target["key"] == "version" and diff["key"] == "version":
            return change
        if change["kind"] == "base_image" and target["key"] == "image" and diff["key"] == "image":
            return change
    return None


def reset_session(case_id: str) -> None:
    with _case_lock(case_id):
        load_case_or_import(case_id)
        Store().delete_session(case_id)


def available_cases() -> list[dict[str, Any]]:
    return list_cases()
