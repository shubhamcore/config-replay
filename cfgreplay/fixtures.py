"""Load and validate bundled fixture cases.

Each case is a directory under ``fixtures/cases/<case_id>`` containing:

* ``case.json``   — the case description (test, variants, supported changes)
* ``app/``        — the tiny Python application + tests the runner mounts

The case file is *server-defined*: the API only accepts fixture IDs, test
commands and environment variants that exist here. Nothing from the browser or
the model is ever turned into a shell command.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURES_ROOT = Path(__file__).resolve().parent.parent / "fixtures" / "cases"
HERO_CASE_ID = "hero_httpx_proxies"

CHANGE_KINDS = {"package_pin", "env_var", "python_version", "base_image"}
_VARIANT_KEYS = {"base_image", "install", "env"}


class FixtureError(ValueError):
    """Raised when a case file or a case ID is invalid."""


def _validate_change(change: dict[str, Any], case_id: str) -> None:
    where = f"{case_id}/supported_changes[{change.get('id', '?')}]"
    for field in ("id", "kind", "label", "target"):
        if field not in change:
            raise FixtureError(f"{where}: missing {field!r}")
    if change["kind"] not in CHANGE_KINDS:
        raise FixtureError(f"{where}: unsupported kind {change['kind']!r}")
    target = change["target"]
    if not isinstance(target, dict) or "section" not in target or "key" not in target:
        raise FixtureError(f"{where}: target must contain section and key")
    if change["kind"] == "package_pin":
        if target["section"] != "packages" or "package" not in change or "version" not in change:
            raise FixtureError(f"{where}: package_pin needs target.section=packages plus package/version")
    elif change["kind"] == "env_var":
        if target["section"] not in {"locale", "timezone", "settings"} or "env_key" not in change or "value" not in change:
            raise FixtureError(f"{where}: env_var needs a locale/timezone/settings target plus env_key/value")
    elif change["kind"] == "python_version":
        if target["section"] != "python" or not change.get("base_image"):
            raise FixtureError(f"{where}: python_version needs target.section=python plus base_image")
    elif change["kind"] == "base_image":
        if target["section"] != "platform" or not change.get("base_image"):
            raise FixtureError(f"{where}: base_image needs target.section=platform plus base_image")


def _validate_variant(name: str, variant: dict[str, Any], case_id: str) -> None:
    if not isinstance(variant, dict):
        raise FixtureError(f"{case_id}: variant {name!r} must be an object")
    extra = set(variant) - _VARIANT_KEYS
    if extra:
        raise FixtureError(f"{case_id}: variant {name!r} has unknown fields {sorted(extra)}")
    if not variant.get("base_image"):
        raise FixtureError(f"{case_id}: variant {name!r} needs base_image")
    if not isinstance(variant.get("install", []), list):
        raise FixtureError(f"{case_id}: variant {name!r} install must be a list")
    if not isinstance(variant.get("env", {}), dict):
        raise FixtureError(f"{case_id}: variant {name!r} env must be an object")


def load_case(case_id: str) -> dict[str, Any]:
    if not isinstance(case_id, str) or not case_id or "/" in case_id or ".." in case_id:
        raise FixtureError(f"invalid case id {case_id!r}")
    case_dir = FIXTURES_ROOT / case_id
    case_file = case_dir / "case.json"
    if not case_file.is_file():
        raise FixtureError(f"unknown case {case_id!r}")
    try:
        case = json.loads(case_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureError(f"{case_id}: case.json is not valid JSON: {exc}") from exc

    for field in ("id", "title", "test", "variants", "supported_changes", "runnable"):
        if field not in case:
            raise FixtureError(f"{case_id}: missing {field!r}")
    if case["id"] != case_id:
        raise FixtureError(f"{case_id}: id mismatch ({case['id']!r})")

    test = case["test"]
    for field in ("name", "file", "command"):
        if field not in test:
            raise FixtureError(f"{case_id}: test.{field} is required")
    command = test["command"]
    if not isinstance(command, list):
        raise FixtureError(f"{case_id}: test.command must be a list")
    if case["runnable"]:
        if not command or command[0] != "python" or "pytest" not in command:
            raise FixtureError(f"{case_id}: test.command must be a python -m pytest invocation")
        if any(not isinstance(part, str) or "\n" in part for part in command):
            raise FixtureError(f"{case_id}: test.command entries must be single-line strings")

    if not isinstance(case["variants"], dict):
        raise FixtureError(f"{case_id}: variants must be an object")
    if case["runnable"]:
        if set(case["variants"]) != {"baseline", "failing"}:
            raise FixtureError(f"{case_id}: variants must contain exactly baseline and failing")
        for name, variant in case["variants"].items():
            _validate_variant(name, variant, case_id)
        if not (case_dir / "app").is_dir():
            raise FixtureError(f"{case_id}: runnable case is missing its app/ directory")
    else:
        # diagnosis-only case: snapshot + log files, never executed
        snapshots = case.get("snapshots") or {}
        if set(snapshots) != {"baseline", "failing", "log"}:
            raise FixtureError(f"{case_id}: non-runnable case needs snapshots.baseline/failing/log file names")
        for rel in snapshots.values():
            target = (case_dir / rel).resolve()
            if not str(target).startswith(str(case_dir.resolve())) or not target.is_file():
                raise FixtureError(f"{case_id}: snapshot file {rel!r} is missing")
        case["variants"] = {}

    ids = set()
    for change in case["supported_changes"]:
        _validate_change(change, case_id)
        if change["id"] in ids:
            raise FixtureError(f"{case_id}: duplicate change id {change['id']!r}")
        ids.add(change["id"])

    case["_dir"] = str(case_dir)
    return case


def list_cases() -> list[dict[str, Any]]:
    cases = []
    for case_file in sorted(FIXTURES_ROOT.glob("*/case.json")):
        try:
            case = load_case(case_file.parent.name)
        except FixtureError:
            continue
        cases.append(
            {
                "id": case["id"],
                "title": case["title"],
                "summary": case.get("summary", ""),
                "family": case.get("family", "unknown"),
                "runnable": case["runnable"],
                "test": case["test"]["name"],
                "change_count": len(case["supported_changes"]),
                "is_hero": case["id"] == HERO_CASE_ID,
            }
        )
    cases.sort(key=lambda c: (not c["is_hero"], c["id"]))
    return cases


def change_by_id(case: dict[str, Any], change_id: str) -> dict[str, Any]:
    for change in case["supported_changes"]:
        if change["id"] == change_id:
            return change
    raise FixtureError(f"{case['id']}: unsupported change id {change_id!r}")
