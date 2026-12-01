"""Snapshot schema for Config Replay.

A snapshot is a small, non-secret description of one Python environment:

    {
      "schema_version": 1,
      "captured_at": "2026-11-30T10:00:00Z",
      "source": "docker-run",
      "python":    {"version": "3.11.9", "implementation": "CPython", "executable": "/usr/local/bin/python"},
      "platform":  {"image": "python:3.11-slim", "os": "Linux ...", "arch": "x86_64"},
      "packages":  {"httpx": "0.27.2", "pytest": "7.4.4"},
      "locale":    {"LC_ALL": "C.UTF-8", "LANG": "", "preferred_encoding": "UTF-8", "setlocale": "C.UTF-8"},
      "timezone":  {"TZ": "UTC", "resolved": "UTC"},
      "settings":  {"APP_API_BASE": "https://api.example.test"}
    }

Normalization rules (applied on load, before any comparison):

* package names are normalized per PEP 503 (``Foo_Bar`` -> ``foo-bar``) and sorted
* fixed sections accept only the documented fields; unknown fields are rejected
* a missing field / null value means "unavailable" and is diffed as such
* settings must come from the non-secret allowlist below, and secret-looking
  keys are rejected outright

The normalized form is what the differ, the heuristic and the AI prompt all see,
so imported snapshots and captured snapshots behave identically.
"""

from __future__ import annotations

import re
from typing import Any

SCHEMA_VERSION = 1

SECTIONS: tuple[str, ...] = ("python", "platform", "packages", "locale", "timezone", "settings")

# Canonical display / diff order inside each fixed section.
SECTION_FIELD_ORDER: dict[str, tuple[str, ...]] = {
    "python": ("version", "implementation", "executable"),
    "platform": ("image", "os", "arch"),
    "locale": ("LC_ALL", "LANG", "preferred_encoding", "setlocale"),
    "timezone": ("TZ", "resolved"),
}

SECTION_LABELS: dict[str, str] = {
    "python": "Python",
    "platform": "Platform",
    "packages": "Packages",
    "locale": "Locale",
    "timezone": "Timezone",
    "settings": "App settings",
}

# Small allowlist of harmless, non-secret application settings.
ALLOWED_SETTINGS: frozenset[str] = frozenset(
    {
        "APP_API_BASE",
        "APP_REGION",
        "APP_RETRY_COUNT",
        "APP_TIMEOUT_S",
        "APP_PROXY_MODE",
        "APP_FEATURE_V2",
        "APP_CACHE_TTL_S",
    }
)

_SECRET_HINTS = re.compile(r"(SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|PRIVATE|CREDENTIAL)", re.IGNORECASE)
_PKG_NAME_OK = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class SnapshotError(ValueError):
    """Raised when a snapshot does not follow the documented schema."""


def normalize_package_name(name: str) -> str:
    """PEP 503 normalization: lowercase, runs of -_. collapse to a single '-'."""
    return re.sub(r"[-_.]+", "-", str(name).strip()).lower()


def _require_str(value: Any, where: str, allow_none: bool = True) -> str | None:
    if value is None and allow_none:
        return None
    if isinstance(value, str):
        return value
    raise SnapshotError(f"{where}: expected a string{'' if allow_none else ''}, got {type(value).__name__}")


def _normalize_python(raw: Any) -> dict[str, str | None]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SnapshotError("python: expected an object")
    unknown = set(raw) - set(SECTION_FIELD_ORDER["python"])
    if unknown:
        raise SnapshotError(f"python: unknown field(s) {sorted(unknown)}")
    version = _require_str(raw.get("version"), "python.version")
    if version is not None and not re.match(r"^\d+(\.\d+){1,3}([a-zA-Z0-9.+-]*)?$", version):
        raise SnapshotError(f"python.version: not a version string: {version!r}")
    return {
        "version": version,
        "implementation": _require_str(raw.get("implementation"), "python.implementation"),
        "executable": _require_str(raw.get("executable"), "python.executable"),
    }


def _normalize_platform(raw: Any) -> dict[str, str | None]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SnapshotError("platform: expected an object")
    unknown = set(raw) - set(SECTION_FIELD_ORDER["platform"])
    if unknown:
        raise SnapshotError(f"platform: unknown field(s) {sorted(unknown)}")
    return {
        "image": _require_str(raw.get("image"), "platform.image"),
        "os": _require_str(raw.get("os"), "platform.os"),
        "arch": _require_str(raw.get("arch"), "platform.arch"),
    }


def _normalize_packages(raw: Any) -> dict[str, str | None]:
    """Accept a mapping {name: version} or a list of "name==version" / {name, version}."""
    items: list[tuple[str, Any]] = []
    if raw is None:
        return {}
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str):
                if "==" in entry:
                    name, version = entry.split("==", 1)
                else:
                    name, version = entry, None
                items.append((name, version))
            elif isinstance(entry, dict):
                items.append((entry.get("name", ""), entry.get("version")))
            else:
                raise SnapshotError(f"packages: unsupported entry {entry!r}")
    else:
        raise SnapshotError("packages: expected an object or a list")

    out: dict[str, str | None] = {}
    for raw_name, raw_version in items:
        name = normalize_package_name(raw_name)
        if not name:
            raise SnapshotError("packages: empty package name")
        if not _PKG_NAME_OK.match(name):
            raise SnapshotError(f"packages: invalid package name {raw_name!r}")
        version = _require_str(raw_version, f"packages.{name}")
        if version is not None:
            version = version.strip()
        if name in out and out[name] != version:
            raise SnapshotError(f"packages: duplicate normalized name {name!r} with conflicting versions")
        out[name] = version
    return {name: out[name] for name in sorted(out)}


def _normalize_locale(raw: Any) -> dict[str, str | None]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SnapshotError("locale: expected an object")
    unknown = set(raw) - set(SECTION_FIELD_ORDER["locale"])
    if unknown:
        raise SnapshotError(f"locale: unknown field(s) {sorted(unknown)}")
    return {field: _require_str(raw.get(field), f"locale.{field}") for field in SECTION_FIELD_ORDER["locale"]}


def _normalize_timezone(raw: Any) -> dict[str, str | None]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SnapshotError("timezone: expected an object")
    unknown = set(raw) - set(SECTION_FIELD_ORDER["timezone"])
    if unknown:
        raise SnapshotError(f"timezone: unknown field(s) {sorted(unknown)}")
    return {field: _require_str(raw.get(field), f"timezone.{field}") for field in SECTION_FIELD_ORDER["timezone"]}


def _normalize_settings(raw: Any) -> dict[str, str | None]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SnapshotError("settings: expected an object")
    out: dict[str, str | None] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise SnapshotError("settings: keys must be strings")
        if _SECRET_HINTS.search(key):
            raise SnapshotError(f"settings: refusing secret-looking key {key!r} (snapshots must be non-secret)")
        if key not in ALLOWED_SETTINGS:
            raise SnapshotError(
                f"settings: {key!r} is not in the allowlist ({', '.join(sorted(ALLOWED_SETTINGS))})"
            )
        out[key] = _require_str(value, f"settings.{key}")
    return {key: out[key] for key in sorted(out)}


def normalize_snapshot(raw: Any, origin: str = "snapshot") -> dict[str, Any]:
    """Validate and normalize one snapshot. Raises SnapshotError on bad input."""
    if not isinstance(raw, dict):
        raise SnapshotError(f"{origin}: expected a JSON object")
    version = raw.get("schema_version")
    if version != SCHEMA_VERSION:
        raise SnapshotError(f"{origin}: unsupported schema_version {version!r} (expected {SCHEMA_VERSION})")

    extra = set(raw) - ({"schema_version", "captured_at", "source", "notes"} | set(SECTIONS))
    if extra:
        raise SnapshotError(f"{origin}: unknown top-level field(s) {sorted(extra)}")

    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at": raw.get("captured_at"),
        "source": raw.get("source") or "unknown",
        "python": _normalize_python(raw.get("python")),
        "platform": _normalize_platform(raw.get("platform")),
        "packages": _normalize_packages(raw.get("packages")),
        "locale": _normalize_locale(raw.get("locale")),
        "timezone": _normalize_timezone(raw.get("timezone")),
        "settings": _normalize_settings(raw.get("settings")),
    }


def section_keys(snapshot: dict[str, Any], section: str) -> list[str]:
    """Ordered key list for a section: canonical order first, then alphabetical."""
    data = snapshot.get(section) or {}
    canonical = SECTION_FIELD_ORDER.get(section)
    if canonical is None:  # packages / settings: alphabetical
        return sorted(data)
    ordered = [key for key in canonical if key in data]
    ordered.extend(sorted(set(data) - set(canonical)))
    return ordered
