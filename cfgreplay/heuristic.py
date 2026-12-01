"""Non-AI baseline: rank differences by literal overlap with the failure log.

This is deliberately simple and fully documented so the benchmark can compare
an LLM against a transparent rule.

Algorithm
---------
1. Build a vocabulary from the failing log: lowercase alphanumeric tokens of
   length >= 2, with '-' and '_' flattened to a single '_' so ``urllib3``,
   ``urllib-3`` and ``urllib_3`` match. Version-like tokens (``0.28.1``,
   ``3.11``) are kept whole and also split into their major.minor prefix.
2. For each difference row, build the same vocabulary from the row's label
   (section + key) and from both values. A row that names a package carries the
   package name plus its before/after versions.
3. A row scores ``2`` for every distinct log token that matches a whole value
   token (e.g. a version string), ``1`` for every distinct log token that
   matches a name token (package name, setting name, module name).
4. Evidence lines for a hypothesis: log error lines containing a matched token,
   preferring lines that pytest marked as errors; at most three.
5. Abstain (return no hypotheses, ``insufficient_evidence=True``) when the best
   row scores below ``MIN_SCORE``. ``MIN_SCORE`` is 1: a single shared token is
   enough to name a suspect, because the benchmark measured that stricter
   thresholds only lose true positives (see benchmark/results). Rows with no
   shared token are never proposed.

Deterministic tie-breaking: rows are ordered by (-score, section order, key) —
no randomness, no model calls. Hypotheses are capped at three.
"""

from __future__ import annotations

import re
from typing import Any

from .differ import Difference
from .logrefs import LogDoc

MIN_SCORE = 1
MAX_HYPOTHESES = 3

# Tokens that appear in almost every Python log and say nothing about a
# *difference*. Without this stoplist a literal-overlap ranker would cite
# e.g. ``python.executable = /usr/bin/python`` for any traceback, because the
# traceback prints "Python 3.11.18". Kept deliberately short and documented.
_GENERIC_TOKENS = frozenset({
    "python", "python2", "python3", "cpython", "pytest", "platform", "linux", "linux2",
    "usr", "local", "opt", "venv", "bin", "lib", "app", "work", "srv", "root",
    "utf", "utf_8", "c", "posix", "amd64", "x86", "x86_64", "arm64", "darwin", "windows",
    "utc", "gmt", "cet", "ist",
})
_SECTION_ORDER = {name: i for i, name in enumerate(("python", "platform", "packages", "locale", "timezone", "settings"))}
_TOKEN = re.compile(r"[a-z0-9][a-z0-9._+-]*", re.IGNORECASE)


def _norm(token: str) -> str:
    return token.strip().lower().replace("-", "_")


def _tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    out: set[str] = set()
    for match in _TOKEN.finditer(text):
        raw = match.group(0).strip("._+-")
        if len(raw) < 2:
            continue
        out.add(_norm(raw))
        # version prefixes: "0.28.1" -> "0.28", "3.11.18" -> "3.11"
        parts = raw.split(".")
        if len(parts) >= 3 and all(p.isdigit() for p in parts):
            out.add(_norm(".".join(parts[:2])))
        if "_" in raw or "-" in raw:
            out.add(_norm(raw.replace("-", "_")))
    return out - _GENERIC_TOKENS


def _is_version_like(token: str) -> bool:
    return bool(re.fullmatch(r"\d+(\.\d+)+", token))


def _row_vocab(diff: Difference) -> tuple[set[str], set[str]]:
    """Return (name_tokens, value_tokens) for a difference row."""
    name_tokens: set[str] = set()
    value_tokens: set[str] = set()
    if diff.section == "packages":
        name_tokens |= _tokens(diff.key) | _tokens(diff.key.replace("-", "_"))
    else:
        name_tokens |= _tokens(diff.key)
        name_tokens |= _tokens(f"{diff.section}_{diff.key}")
    for value in (diff.before, diff.after):
        value_tokens |= _tokens(value)
    return name_tokens, value_tokens


def score_rows(diffs: list[Difference], log: LogDoc) -> list[dict[str, Any]]:
    """Expose per-row scores (used by tests / debugging and the report)."""
    log_tokens = _tokens(log.raw)
    scored: list[dict[str, Any]] = []
    for diff in diffs:
        if not diff.material:
            scored.append({"diff_id": diff.id, "score": 0, "matched": []})
            continue
        name_tokens, value_tokens = _row_vocab(diff)
        matched: set[str] = set()
        score = 0
        for token in log_tokens:
            if token in value_tokens and _is_version_like(token):
                score += 2
                matched.add(token)
            elif token in value_tokens:
                score += 1
                matched.add(token)
            elif token in name_tokens:
                score += 1
                matched.add(token)
        scored.append({"diff_id": diff.id, "score": score, "matched": sorted(matched)})
    scored.sort(key=lambda row: (-row["score"], _diff_sort_key(diffs, row["diff_id"])))
    return scored


def _diff_sort_key(diffs: list[Difference], diff_id: str) -> tuple[int, str]:
    for diff in diffs:
        if diff.id == diff_id:
            return (_SECTION_ORDER.get(diff.section, 99), diff.key)
    return (99, diff_id)


def _evidence_for(diff: Difference, log: LogDoc, matched: set[str]) -> list[str]:
    if not matched:
        return []
    error_refs = set(log.error_lines)
    hits: list[tuple[int, str]] = []
    for line in log.lines:
        line_tokens = _tokens(line.text)
        if line_tokens & matched:
            # prefer lines pytest flagged as errors, then earliest line
            priority = 0 if line.ref in error_refs else 1
            hits.append((priority, line.ref))
    hits.sort(key=lambda pair: (pair[0], int(pair[1][1:])))
    return [ref for _, ref in hits[:3]]


def rank(diffs: list[Difference], log: LogDoc) -> dict[str, Any]:
    """Return heuristic hypotheses: {hypotheses: [...], insufficient_evidence: bool, scores: [...]}."""
    scored = score_rows(diffs, log)
    top_score = scored[0]["score"] if scored else 0
    if top_score < MIN_SCORE:
        return {
            "hypotheses": [],
            "insufficient_evidence": True,
            "reason": f"No difference row shares any token with the failure output (threshold {MIN_SCORE}).",
            "scores": scored,
        }
    hypotheses: list[dict[str, Any]] = []
    for row in [r for r in scored if r["score"] >= MIN_SCORE][:MAX_HYPOTHESES]:
        diff = next(d for d in diffs if d.id == row["diff_id"])
        matched = set(row["matched"])
        direction = _direction_text(diff)
        hypotheses.append(
            {
                "cause": f"{diff.label} differs between the environments ({_describe(diff)}), and the failure log mentions it.",
                "evidence_diff_ids": [diff.id],
                "evidence_log_refs": _evidence_for(diff, log, matched),
                "explanation": (
                    f"Heuristic match: scored {row['score']} from log tokens {', '.join(row['matched'][:6]) or '(none)'}. "
                    f"{direction}"
                ),
                "source": "heuristic",
                "score": row["score"],
            }
        )
    return {"hypotheses": hypotheses, "insufficient_evidence": False, "scores": scored}


def _describe(diff: Difference) -> str:
    before = diff.before if diff.before is not None else "unavailable"
    after = diff.after if diff.after is not None else "unavailable"
    return f"{before} → {after}"


def _direction_text(diff: Difference) -> str:
    before = diff.before if diff.before is not None else "unavailable"
    after = diff.after if diff.after is not None else "unavailable"
    return f"The failing environment has {diff.key}={after} where the baseline has {before}."
