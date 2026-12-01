# Config Replay — benchmark results

Run: `20261130T142230Z` · runner: docker server 26.1.5+dfsg1 · AI model: not configured (AI not evaluated)

## Summary

- Cases: **12** total, **10** with a known cause, **2** insufficient-evidence case(s), 0 error(s).
- Non-AI heuristic top-1: **90%** (9/10), top-3: **90%** (9/10).
- Heuristic abstained on **2/2** insufficient-evidence case(s).
- AI columns: **N/A** — no provider configured for this run (`CFG_AI_BASE_URL/CFG_AI_API_KEY/CFG_AI_MODEL` unset). The heuristic baseline is unaffected and fully evaluated.
- Runnable cases with a top suggested change: **9**; test passed after applying it: **9/9**.
- Of those, the top suggestion was the labelled correct change in **9** case(s), and **9/9** of those passed.
- Insufficient-evidence honesty checks: **2** irrelevant-change reruns, **0** unexpectedly passed.

## Per-case results

| Case | Family | Known cause | Diffs | Heuristic top-1 | Heuristic top-3 | AI top-1 | AI top-3 | Top change | Verification |
|---|---|---|---|---|---|---|---|---|---|
| hero_httpx_proxies | dependency | yes | 5 | ✅ | ✅ | n/a | n/a | CH_PIN_HTTPX_027 | Verified for this test |
| bench_added_dep | dependency | yes | 2 | ✅ | ✅ | n/a | n/a | CH_PIN_ZSTD | Verified for this test |
| bench_insufficient | insufficient_evidence | no | 0 | — | — | n/a | n/a | — | — |
| bench_locale_collation | locale | yes | 3 | ✅ | ✅ | n/a | n/a | CH_LC_C | Verified for this test |
| bench_missing_setting | settings | yes | 1 | ✅ | ✅ | n/a | n/a | CH_SET_API_BASE | Verified for this test |
| bench_packaging_legacy | dependency | yes | 4 | ✅ | ✅ | n/a | n/a | CH_PIN_PACKAGING_213 | Verified for this test |
| bench_pytest8_warns | dependency | yes | 3 | — | — | n/a | n/a | — | No change suggested |
| bench_python_312_distutils | python_version | yes | 7 | ✅ | ✅ | n/a | n/a | CH_PY_311 | Verified for this test |
| bench_python_39_union | python_version | yes | 6 | ✅ | ✅ | n/a | n/a | CH_PY_310 | Verified for this test |
| bench_timezone_report | timezone | yes | 2 | ✅ | ✅ | n/a | n/a | CH_TZ_UTC | Verified for this test |
| bench_unrunnable_import | insufficient_evidence | no | 5 | — | — | n/a | n/a | — | — |
| bench_urllib3_retry | dependency | yes | 2 | ✅ | ✅ | n/a | n/a | CH_PIN_URLLIB3_126 | Verified for this test |

## How to reread this

*Expected causes and expected change IDs come from `benchmark/labels.json` and are never included in a model prompt.*
The non-AI heuristic ranks differences by literal token overlap between the failure log and each difference row; the full rule is documented in `cfgreplay/heuristic.py` and locked by `tests/test_heuristic.py`.

Sample size is small (10 known-cause cases + 2 abstention cases). Treat differences of one or two cases as noise, not as a reliable accuracy estimate for either system.
