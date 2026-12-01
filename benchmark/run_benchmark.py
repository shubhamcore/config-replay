#!/usr/bin/env python3
"""Config Replay benchmark.

    python benchmark/run_benchmark.py                # diagnose + verify every case (Docker needed for verify)
    python benchmark/run_benchmark.py --no-verify    # diagnosis only (no Docker)
    python benchmark/run_benchmark.py --ai           # ask the configured AI provider for diagnoses

For every labelled case it measures:

* top-1 / top-3 accuracy of the ranked hypotheses (cases with a known cause)
* abstention behaviour on the insufficient-evidence case
* how many runnable cases pass after applying the *top suggested* change
* the non-AI heuristic baseline on the same slices

Evaluation labels live in ``benchmark/labels.json`` and are never part of any
model prompt. Results are written to ``benchmark/results/benchmark-<stamp>.json``
and ``benchmark/results/benchmark-<stamp>.md``.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cfgreplay.ai import AIConfig  # noqa: E402
from cfgreplay.differ import compare_snapshots  # noqa: E402
from cfgreplay.fixtures import list_cases, load_case  # noqa: E402
from cfgreplay.orchestrator import (  # noqa: E402
    diagnose_session,
    runner_availability,
    verify_change,
)
from cfgreplay.store import Store  # noqa: E402

RESULTS = ROOT / "benchmark" / "results"
LABELS = json.loads((ROOT / "benchmark" / "labels.json").read_text(encoding="utf-8"))["cases"]
AI_EVALUABLE = {"ok", "insufficient"}


def evaluate_ranking(hypotheses: list[dict], label: dict, sections: dict) -> dict:
    expected = label.get("expected_diff")
    hits = []
    for hypothesis in hypotheses[:3]:
        refs = hypothesis.get("evidence_diff_ids", [])
        primary = sections.get(refs[0]) if refs else None
        hits.append(bool(expected and primary and
                         (primary.section, primary.key) == (expected["section"], expected["key"])))
    return {"top1": bool(hits and hits[0]), "top3": any(hits)}


def run_case(case_entry: dict[str, Any], do_verify: bool, use_ai: bool) -> dict[str, Any]:
    case = load_case(case_entry["id"])
    case_id = case["id"]
    label = LABELS[case_id]
    session = Store().load_session(case_id) or {}
    runs = session.get("runs", {})
    baseline = runs.get("baseline", {})
    failing = runs.get("failing", {})
    if not baseline.get("snapshot") or not failing.get("snapshot"):
        return {"case_id": case_id, "error": "missing snapshots; run benchmark/capture_cases.py"}
    if case["runnable"] and label["known_cause"] and any(
        (runs[name]["result"]["status"], runs[name]["result"]["test_outcome"]) != ("completed", outcome)
        for name, outcome in (("baseline", "pass"), ("failing", "fail"))
    ):
        return {"case_id": case_id, "error": "capture does not contain a completed pass/fail pair"}
    diffs = compare_snapshots(baseline["snapshot"], failing["snapshot"])
    sections = {diff.id: diff for diff in diffs}
    known = label["known_cause"]
    diagnosis = diagnose_session(case_id, mode="ai" if use_ai else "heuristic", persist=False)
    record = {
        "case_id": case_id,
        "family": case["family"],
        "known_cause": known,
        "runnable": case["runnable"],
        "expected_change_id": label.get("expected_change_id"),
        "diff_count": len(diffs),
        "capture_ids": {name: run["run_id"] for name, run in runs.items()},
    }
    for source in ("heuristic", "ai") if use_ai else ("heuristic",):
        result = diagnosis[source]
        status = result.get("status", "ok")
        usable = source == "heuristic" or status in AI_EVALUABLE
        hypotheses = result["hypotheses"]
        row = {
            "status": status,
            "reason": result.get("reason"),
            "hypotheses": hypotheses,
            "ranking": evaluate_ranking(hypotheses, label, sections) if known and usable else None,
            "abstained": result["insufficient_evidence"] if usable else None,
            "verification": None,
        }
        if do_verify and case["runnable"] and known and usable:
            change_id = hypotheses[0].get("proposed_change_id") if hypotheses else None
            row["verification"] = measure_change(case_id, change_id)
        record[source] = row
    if do_verify and case["runnable"] and not known:
        record["control_checks"] = [measure_change(case_id, change) for change in label.get("irrelevant_changes", [])]
    return record


def measure_change(case_id: str, change_id: str | None) -> dict:
    if not change_id:
        return {"change_id": None, "verdict": "no_suggestion"}
    try:
        run = verify_change(case_id, change_id)
    except Exception as exc:
        return {"change_id": change_id, "verdict": "unavailable", "reason": str(exc)}
    return {"change_id": change_id, "verdict": run["verdict_key"],
            "run_id": run["run_id"], "exit_code": run["result"]["exit_code"]}


def aggregate(results: list[dict[str, Any]], use_ai: bool) -> dict:
    completed = [row for row in results if "error" not in row]
    known = [row for row in completed if row["known_cause"]]
    unknown = [row for row in completed if not row["known_cause"]]

    def scores(source: str, cases: list[dict]) -> dict:
        ranked = [row[source]["ranking"] for row in cases if (row.get(source) or {}).get("ranking") is not None]
        return {"top1": sum(r["top1"] for r in ranked), "top3": sum(r["top3"] for r in ranked),
                "evaluated": len(ranked)}

    summary = {"cases": len(results), "known": len(known), "unknown": len(unknown),
               "errors": len(results) - len(completed), "model": AIConfig.from_env().model if use_ai else None}
    for source in ("heuristic", "ai") if use_ai else ("heuristic",):
        abstentions = [row[source]["abstained"] for row in unknown
                       if (row.get(source) or {}).get("abstained") is not None]
        reruns = [row[source]["verification"] for row in known if (row.get(source) or {}).get("verification")]
        summary[source] = {**scores(source, known),
                           "abstained": sum(abstentions), "abstention_evaluated": len(abstentions),
                           "rerun_eligible": sum(row["runnable"] for row in known),
                           "suggested": sum(bool(r["change_id"]) for r in reruns),
                           "passed": sum(r["verdict"] == "verified" for r in reruns),
                           "still_fails": sum(r["verdict"] == "still_fails" for r in reruns),
                           "unavailable": sum(r["verdict"] == "unavailable" for r in reruns)}
    if use_ai:
        paired = [row for row in known if row["ai"]["ranking"] is not None]
        summary["heuristic_on_ai_cases"] = scores("heuristic", paired)
    controls = [check for row in unknown for check in row.get("control_checks", [])]
    summary["control_checks"] = {status: sum(c["verdict"] == status for c in controls)
                                 for status in ("still_fails", "verified", "unavailable")}
    return summary


def render_markdown(payload: dict[str, Any]) -> str:
    summary = payload["aggregate"]
    lines = [
        "# Config Replay benchmark",
        "",
        f"Run: `{payload['stamp']}` · runner: {payload['runner']['reason']}",
        f"Model: {summary['model'] or 'N/A (real model not evaluated)'}",
        "",
        f"Cases: {summary['cases']} total · {summary['known']} known cause · "
        f"{summary['unknown']} insufficient evidence · {summary['errors']} errors",
        "",
        "| Source | Top-1 | Top-3 | Valid diagnoses (known cause) | Abstained (valid responses) |",
        "|---|---:|---:|---:|---:|",
    ]
    def ratio(value: int, denominator: int) -> str:
        return f"{value}/{denominator}" if denominator else "N/A"

    for key, name in (("heuristic", "Heuristic"), ("ai", "AI"), ("heuristic_on_ai_cases", "Heuristic on AI-evaluable cases")):
        row = summary.get(key)
        if not row:
            continue
        n = row["evaluated"]
        abstention = ratio(row["abstained"], row["abstention_evaluated"]) if "abstained" in row else "—"
        lines.append(f"| {name} | {ratio(row['top1'], n)} | {ratio(row['top3'], n)} | {n}/{summary['known']} | {abstention} |")
    if not payload["verify_requested"]:
        lines += ["", "Docker reruns were skipped for this invocation."]
    else:
        lines += ["", "| Source | Runnable known-cause cases | Suggestions | Passed | Still fails | Unavailable |",
                  "|---|---:|---:|---:|---:|---:|"]
        for key in ("heuristic", "ai"):
            if key in summary:
                r = summary[key]
                lines.append(f"| {key} | {r['rerun_eligible']} | {r['suggested']} | {r['passed']} | {r['still_fails']} | {r['unavailable']} |")
        c = summary["control_checks"]
        lines += ["", f"Control changes: {c['still_fails']} still failed, {c['verified']} passed, {c['unavailable']} unavailable."]
    lines += ["", "| Case | Heuristic top-1 | AI status | AI top-1 | Heuristic rerun | AI rerun |",
              "|---|---|---|---|---|---|"]
    for row in payload["results"]:
        if "error" in row:
            lines.append(f"| {row['case_id']} | error | — | — | — | — |")
            continue
        heuristic, ai = row["heuristic"], row.get("ai") or {}
        def result(entry: dict) -> str:
            ranking = entry.get("ranking")
            return "—" if ranking is None else "hit" if ranking["top1"] else "miss"
        def rerun(entry: dict) -> str:
            return (entry.get("verification") or {}).get("verdict", "—")
        lines.append(f"| {row['case_id']} | {result(heuristic)} | {ai.get('status', 'N/A')} | "
                     f"{result(ai)} | {rerun(heuristic)} | {rerun(ai)} |")
    lines += ["", "The first cited difference in each hypothesis is scored as its primary cause. "
              "Unavailable or invalid AI responses are counted in coverage. "
              "Each source uses its own top suggestion. The same fixture set was used for development, "
              "so the figures describe this case suite.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-verify", action="store_true", help="skip Docker rerun checks")
    parser.add_argument("--ai", action="store_true", help="use the configured AI provider for diagnoses")
    parser.add_argument("--only", action="append", default=[], help="case id (repeatable)")
    parser.add_argument("--output-dir", type=Path, default=RESULTS)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1,
                        help="number of independent cases to evaluate concurrently (default: 1)")
    args = parser.parse_args()

    runner = runner_availability()
    print(f"runner: {'available' if runner['available'] else 'UNAVAILABLE'} ({runner['reason']})")
    if args.ai and not AIConfig.from_env().configured:
        print("ERROR: --ai requested but CFG_AI_BASE_URL/CFG_AI_API_KEY/CFG_AI_MODEL are not all set.", file=sys.stderr)
        return 2
    if not args.no_verify and not runner["available"]:
        print("WARNING: Docker unavailable — verification checks will report 'unavailable'. "
              "Use --no-verify to skip them deliberately.", file=sys.stderr)

    entries = [c for c in list_cases()]
    if args.only:
        entries = [c for c in entries if c["id"] in set(args.only)]

    if not entries or set(args.only) - {entry["id"] for entry in entries}:
        parser.error("unknown case selection")
    def evaluate(entry: dict[str, Any]) -> dict[str, Any]:
        print(f"→ {entry['id']} …", flush=True)
        try:
            result = run_case(entry, do_verify=not args.no_verify, use_ai=args.ai)
        except Exception as exc:
            result = {"case_id": entry["id"], "error": str(exc)}
        outcome = f"ERROR: {result['error']}" if "error" in result else "done"
        print(f"  {entry['id']}: {outcome}", flush=True)
        return result

    if args.jobs == 1:
        results = [evaluate(entry) for entry in entries]
    else:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(evaluate, entries))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "stamp": stamp,
        "runner": runner,
        "ai_configured": args.ai,
        "verify_requested": not args.no_verify,
        "results": results,
        "aggregate": aggregate(results, args.ai),
    }
    results_dir = args.output_dir
    results_dir.mkdir(parents=True, exist_ok=True)
    json_path = results_dir / f"benchmark-{stamp}.json"
    md_path = results_dir / f"benchmark-{stamp}.md"
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    md = render_markdown(payload)
    md_path.write_text(md, encoding="utf-8")
    (results_dir / "latest.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (results_dir / "latest.md").write_text(md, encoding="utf-8")
    print(f"\nWrote {json_path} and {md_path}")
    print(json.dumps(payload["aggregate"], indent=2))
    return 1 if payload["aggregate"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
