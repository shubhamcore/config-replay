"""Snapshot comparison with stable difference IDs.

Every difference gets an ID (``D01``, ``D02`` ...). IDs are assigned after
sorting by severity, then by the documented section order, then by key, so the
same pair of snapshots always yields the same IDs (deterministic tie-breaking).

Change kinds
------------
changed      both values known and different
added        value only known in the "after" (typically failing) snapshot
removed      value only known in the "before" snapshot
unavailable  the value could not be determined on either side

Null and missing values are both treated as "unknown".
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

from .schema import SECTION_LABELS, section_keys

CHANGE_KINDS = ("changed", "added", "removed", "unavailable")
_SEVERITY = {"changed": 0, "added": 1, "removed": 1, "unavailable": 2}
_SECTION_ORDER = {name: index for index, name in enumerate(
    ("python", "platform", "packages", "locale", "timezone", "settings")
)}

UNKNOWN_DISPLAY = "(unavailable)"


@dataclass(frozen=True)
class Difference:
    id: str
    section: str
    key: str
    change: str
    before: str | None
    after: str | None

    @property
    def label(self) -> str:
        if self.section == "packages":
            return f"packages → {self.key}"
        return f"{self.section} → {self.key}"

    @property
    def material(self) -> bool:
        """True when the row carries usable evidence (something is known)."""
        return self.change != "unavailable"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["label"] = self.label
        payload["before_display"] = self.before if self.before is not None else UNKNOWN_DISPLAY
        payload["after_display"] = self.after if self.after is not None else UNKNOWN_DISPLAY
        return payload


def compare_snapshots(before: dict[str, Any], after: dict[str, Any]) -> list[Difference]:
    """Return the ordered, ID-stamped difference list for two normalized snapshots."""
    rows: list[tuple[str, str, str, str, str | None, str | None]] = []
    for section in ("python", "platform", "packages", "locale", "timezone", "settings"):
        left = before.get(section) or {}
        right = after.get(section) or {}
        keys = sorted(set(section_keys(before, section)) | set(section_keys(after, section)))
        for key in keys:
            b = left.get(key)
            a = right.get(key)
            if b is not None and a is not None:
                if b == a:
                    continue
                kind = "changed"
            elif b is None and a is not None:
                kind = "added"
            elif b is not None and a is None:
                kind = "removed"
            else:
                kind = "unavailable"
            rows.append((section, key, kind, b, a, None))  # type: ignore[arg-type]

    # Order: change kind is the first key, but a "changed" dependency should
    # outrank an "added" locale row only within the same section? No — keep the
    # documented global rule: severity, then section order, then key.
    rows.sort(key=lambda r: (_SEVERITY[r[2]], _SECTION_ORDER[r[0]], r[1]))
    diffs: list[Difference] = []
    for index, (section, key, kind, b, a, _) in enumerate(rows, start=1):
        diffs.append(Difference(id=f"D{index:02d}", section=section, key=key, change=kind, before=b, after=a))
    return diffs


def summarize(diffs: list[Difference]) -> dict[str, Any]:
    """Concise human + machine summary of a diff list."""
    counts = {kind: 0 for kind in CHANGE_KINDS}
    for diff in diffs:
        counts[diff.change] += 1
    material = [d for d in diffs if d.material]
    parts: list[str] = []
    if counts["changed"]:
        parts.append(f"{counts['changed']} changed")
    if counts["added"]:
        parts.append(f"{counts['added']} added")
    if counts["removed"]:
        parts.append(f"{counts['removed']} removed")
    if counts["unavailable"]:
        parts.append(f"{counts['unavailable']} unavailable")
    if not diffs:
        text = "No differences between the two snapshots."
    else:
        text = f"{len(diffs)} difference{'s' if len(diffs) != 1 else ''}: " + ", ".join(parts) + "."
    return {"counts": counts, "total": len(diffs), "material": len(material), "text": text}


def diff_index(diffs: list[Difference]) -> dict[str, Difference]:
    return {d.id: d for d in diffs}


def section_label(section: str) -> str:
    return SECTION_LABELS.get(section, section)
