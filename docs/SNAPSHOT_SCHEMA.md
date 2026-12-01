# Snapshot schema (v1)

A snapshot is a small, **non-secret** description of one Python environment.
Config Replay normalizes it on load and diffs normalized snapshots only, so a
captured run and an imported file behave identically.

## Shape

```json
{
  "schema_version": 1,
  "captured_at": "2026-11-30T10:00:00Z",
  "source": "docker-run | manual | exported-ci | ...",
  "python":   { "version": "3.11.9", "implementation": "CPython", "executable": "/usr/local/bin/python" },
  "platform": { "image": "python:3.11-slim", "os": "Linux 6.1.0", "arch": "x86_64" },
  "packages": { "httpx": "0.27.2", "pytest": "7.4.4" },
  "locale":   { "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "preferred_encoding": "UTF-8", "setlocale": "C.UTF-8" },
  "timezone": { "TZ": "UTC", "resolved": "UTC" },
  "settings": { "APP_API_BASE": "https://api.example.test", "APP_REGION": "us-east-1" }
}
```

| Section | Fields | Notes |
|---|---|---|
| `python` | `version`, `implementation`, `executable` | `version` must look like `3.11.9` |
| `platform` | `image`, `os`, `arch` | base image / OS identifier |
| `packages` | name → exact version | also accepts `["httpx==0.27.2"]` or `[{name, version}]` |
| `locale` | `LC_ALL`, `LANG`, `preferred_encoding`, `setlocale` | `setlocale` is `null` when `setlocale()` failed |
| `timezone` | `TZ`, `resolved` | `resolved` is the runtime timezone abbreviation |
| `settings` | allowlisted app settings | see below |

Unknown sections/fields are rejected (`cfgreplay/schema.py`), which keeps typos
from silently checking nothing.

## Normalization rules

- Package names use PEP 503 normalization (`Foo_Bar` → `foo-bar`) and are
  sorted; a duplicate normalized name with conflicting versions is an error.
- `settings` keys must be in `ALLOWED_SETTINGS`
  (`APP_API_BASE`, `APP_REGION`, `APP_RETRY_COUNT`, `APP_TIMEOUT_S`,
  `APP_PROXY_MODE`, `APP_FEATURE_V2`, `APP_CACHE_TTL_S`). Keys that look like
  secrets (`*SECRET*`, `*TOKEN*`, `*PASSWORD*`, `*API_KEY*`, …) are rejected.
- `null`/missing values mean **unavailable** and are diffed as such.

## Difference rows

Each difference carries a stable ID (`D01…`) and one change kind:

| kind | meaning |
|---|---|
| `changed` | both values known and different |
| `added` | value exists only in the failing snapshot |
| `removed` | value exists only in the baseline snapshot |
| `unavailable` | the value could not be determined on either side |

IDs are assigned after sorting by (kind severity, section order, key), so the
same snapshot pair always yields the same IDs — evidence citations stay valid.

## Logs

Captured logs get 1-based references (`L01`, `L02`, …) over the exact captured
bytes; the first 400 lines are kept. Logs are always treated as **data** —
never instructions, never executed.

## Files in this repo

- `fixtures/cases/bench_unrunnable_import/{baseline,failing}.snapshot.json` and
  `failing.log` — a complete imported case.
- `data/cases/*/session.json` — the captured runs (each embeds its snapshot).
