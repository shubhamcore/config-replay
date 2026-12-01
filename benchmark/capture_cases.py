#!/usr/bin/env python3
"""Capture real baseline/failing runs for every runnable fixture case.

    python benchmark/capture_cases.py                 # capture all runnable cases
    python benchmark/capture_cases.py --only hero_httpx_proxies
    python benchmark/capture_cases.py --assert          # also assert PASS/FAIL as labelled

Sessions are written to data/cases/<id>/session.json and runs to data/runs/.
The app reads these captures directly, so a fresh clone with bundled captures
can demo without Docker; Docker is only needed to rerun/verify.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfgreplay.fixtures import list_cases, load_case  # noqa: E402
from cfgreplay.orchestrator import capture_session, runner_availability  # noqa: E402
from cfgreplay.store import Store  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", action="append", default=[], help="case id to capture (repeatable)")
    parser.add_argument("--assert", dest="do_assert", action="store_true",
                        help="fail if baseline does not PASS or failing env does not FAIL as labelled")
    parser.add_argument("--skip-cached", action="store_true", help="reuse existing sessions")
    parser.add_argument("--verify", action="store_true",
                        help="after capturing, rerun each case with its expected change and require a pass "
                             "(proves the case is runnable in the direction it is claimed to be)")
    args = parser.parse_args()

    docker = runner_availability()
    print(f"docker: {docker['available']} ({docker['reason']})")
    if not docker["available"]:
        print("ERROR: Docker is required to capture real runs.", file=sys.stderr)
        return 1

    cases = [c for c in list_cases() if c["runnable"]]
    if args.only:
        cases = [c for c in cases if c["id"] in set(args.only)]
    failures = 0
    for entry in cases:
        case = load_case(entry["id"])
        existing = Store().load_session(case["id"])
        if args.skip_cached and existing and existing.get("runs"):
            print(f"[cache] {case['id']}")
        else:
            started = time.monotonic()
            try:
                session = capture_session(case["id"], force=True)
            except Exception as exc:
                print(f"[ERROR] {case['id']}: {exc}", file=sys.stderr)
                failures += 1
                continue
            elapsed = time.monotonic() - started
            print(f"[captured {elapsed:5.1f}s] {case['id']}")
        session = Store().load_session(case["id"])
        for name in ("baseline", "failing"):
            run = session["runs"].get(name)
            if not run:
                print(f"  {name}: MISSING")
                failures += 1
                continue
            outcome = run["result"]["test_outcome"]
            print(f"  {name:9s} {outcome.upper():5s} exit={run['result']['exit_code']} "
                  f"{run['result']['duration_ms']}ms image={run['result']['image_ref']}")
            if args.do_assert:
                expected = case["test"].get(f"expected_{name}", "pass" if name == "baseline" else "fail")
                if outcome != expected:
                    print(f"  !! expected {expected}, got {outcome}", file=sys.stderr)
                    failures += 1
        # snapshots are part of the deliverable: print a compact summary
        for name in ("baseline", "failing"):
            run = session["runs"].get(name) or {}
            snap = run.get("snapshot") or {}
            print(f"  {name:9s} snapshot: python={snap.get('python', {}).get('version')} "
                  f"image={snap.get('platform', {}).get('image')} pkgs={len(snap.get('packages') or {})}")
    if args.verify:
        import json as _json
        from cfgreplay.orchestrator import verify_change

        labels = _json.loads((Path(__file__).resolve().parent / "labels.json").read_text())["cases"]
        for entry in cases:
            label = labels.get(entry["id"], {})
            change_id = label.get("expected_change_id")
            if not change_id:
                continue
            run = verify_change(entry["id"], change_id)
            mark = "OK " if run["verdict_key"] == "verified" else "BAD"
            print(f"  [{mark}] {entry['id']:28s} {change_id:24s} -> {run['verdict']}")
            if run["verdict_key"] != "verified":
                failures += 1
    if failures:
        print(f"\n{failures} capture problem(s).", file=sys.stderr)
        return 1
    print("\nAll captures completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
