"""Snapshot schema normalization and deterministic diffing."""

from __future__ import annotations

import copy
import unittest

from cfgreplay.differ import compare_snapshots, summarize
from cfgreplay.schema import (
    ALLOWED_SETTINGS,
    SnapshotError,
    normalize_package_name,
    normalize_snapshot,
)

BASE = {
    "schema_version": 1,
    "captured_at": "2026-11-30T10:00:00Z",
    "source": "test",
    "python": {"version": "3.11.9", "implementation": "CPython", "executable": "/usr/bin/python3"},
    "platform": {"image": "python:3.11-slim", "os": "Linux 6.1", "arch": "x86_64"},
    "packages": {"httpx": "0.27.2", "PyTest": "7.4.4", "charset_normalizer": "3.3.2"},
    "locale": {"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "preferred_encoding": "UTF-8", "setlocale": "C.UTF-8"},
    "timezone": {"TZ": "UTC", "resolved": "UTC"},
    "settings": {"APP_REGION": "us-east-1"},
}


class PackageNormalizationTest(unittest.TestCase):
    def test_pep503_normalization(self):
        self.assertEqual(normalize_package_name("Foo_Bar"), "foo-bar")
        self.assertEqual(normalize_package_name("charset_normalizer"), "charset-normalizer")
        self.assertEqual(normalize_package_name("A.B-C_d"), "a-b-c-d")

    def test_packages_sorted_and_normalized(self):
        snap = normalize_snapshot(BASE)
        self.assertEqual(list(snap["packages"]), ["charset-normalizer", "httpx", "pytest"])

    def test_package_list_form_accepted(self):
        raw = copy.deepcopy(BASE)
        raw["packages"] = ["httpx==0.27.2", {"name": "PyTest", "version": "7.4.4"}]
        snap = normalize_snapshot(raw)
        self.assertEqual(snap["packages"], {"httpx": "0.27.2", "pytest": "7.4.4"})

    def test_conflicting_duplicate_rejected(self):
        raw = copy.deepcopy(BASE)
        raw["packages"] = {"foo_bar": "1.0", "foo-bar": "2.0"}
        with self.assertRaises(SnapshotError):
            normalize_snapshot(raw)


class ValidationTest(unittest.TestCase):
    def test_unknown_field_rejected(self):
        raw = copy.deepcopy(BASE)
        raw["python"]["build"] = "weird"
        with self.assertRaises(SnapshotError):
            normalize_snapshot(raw)

    def test_secret_setting_rejected(self):
        raw = copy.deepcopy(BASE)
        raw["settings"] = {"APP_API_KEY_SECRET": "nope"}
        with self.assertRaises(SnapshotError):
            normalize_snapshot(raw)

    def test_setting_outside_allowlist_rejected(self):
        raw = copy.deepcopy(BASE)
        raw["settings"] = {"SOME_RANDOM_SETTING": "x"}
        with self.assertRaises(SnapshotError):
            normalize_snapshot(raw)
        self.assertIn("APP_REGION", ALLOWED_SETTINGS)

    def test_bad_schema_version_rejected(self):
        raw = copy.deepcopy(BASE)
        raw["schema_version"] = 99
        with self.assertRaises(SnapshotError):
            normalize_snapshot(raw)

    def test_missing_sections_normalize_to_empty (self):
        snap = normalize_snapshot({"schema_version": 1})
        self.assertEqual(snap["packages"], {})
        self.assertIsNone(snap["python"]["version"])


class DiffTest(unittest.TestCase):
    def setUp(self):
        self.before = normalize_snapshot(BASE)
        after_raw = copy.deepcopy(BASE)
        after_raw["packages"] = {"httpx": "0.28.1", "pytest": "7.4.4", "charset_normalizer": "3.3.2"}
        after_raw["timezone"] = {"TZ": "Asia/Kolkata", "resolved": "IST"}
        after_raw["settings"] = {"APP_REGION": "eu-west-1"}
        self.after = normalize_snapshot(after_raw)

    def test_change_kinds(self):
        diffs = compare_snapshots(self.before, self.after)
        by_key = {(d.section, d.key): d for d in diffs}
        self.assertEqual(by_key[("packages", "httpx")].change, "changed")
        self.assertEqual(by_key[("timezone", "TZ")].change, "changed")
        self.assertEqual(by_key[("settings", "APP_REGION")].change, "changed")

    def test_identical_snapshots_produce_no_diff(self):
        self.assertEqual(compare_snapshots(self.before, self.before), [])

    def test_removed_and_added(self):
        before = normalize_snapshot(BASE)
        after_raw = copy.deepcopy(BASE)
        after_raw["packages"] = {"httpx": "0.27.2", "pytest": "7.4.4", "brand-new": "1.0"}
        after = normalize_snapshot(after_raw)
        diffs = {(d.section, d.key): d for d in compare_snapshots(before, after)}
        self.assertEqual(diffs[("packages", "charset-normalizer")].change, "removed")
        self.assertEqual(diffs[("packages", "brand-new")].change, "added")

    def test_unavailable_value_is_labelled(self):
        before = normalize_snapshot(BASE)
        after_raw = copy.deepcopy(BASE)
        after_raw["python"] = {"version": "3.11.9"}  # implementation missing
        after = normalize_snapshot(after_raw)
        diffs = {(d.section, d.key): d for d in compare_snapshots(before, after)}
        row = diffs[("python", "implementation")]
        self.assertEqual(row.change, "removed")
        self.assertEqual(row.to_dict()["after_display"], "(unavailable)")

    def test_ids_are_stable_and_deterministic(self):
        first = compare_snapshots(self.before, self.after)
        second = compare_snapshots(self.before, self.after)
        self.assertEqual([d.id for d in first], [d.id for d in second])
        self.assertEqual([d.id for d in first], [f"D{i:02d}" for i in range(1, len(first) + 1)])

    def test_ids_independent_of_key_insertion_order(self):
        shuffled = copy.deepcopy(BASE)
        shuffled["packages"] = dict(reversed(list(BASE["packages"].items())))
        diffs_a = compare_snapshots(normalize_snapshot(BASE), self.after)
        diffs_b = compare_snapshots(normalize_snapshot(shuffled), self.after)
        self.assertEqual([(d.section, d.key, d.id) for d in diffs_a],
                         [(d.section, d.key, d.id) for d in diffs_b])

    def test_summary_counts(self):
        diffs = compare_snapshots(self.before, self.after)
        summary = summarize(diffs)
        self.assertEqual(summary["total"], len(diffs))
        self.assertEqual(summary["counts"]["changed"], 4)  # httpx, TZ, resolved, APP_REGION
        self.assertIn("changed", summary["text"])


if __name__ == "__main__":
    unittest.main()
