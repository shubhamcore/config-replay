# Config Replay benchmark

Run: `20261130T235313Z` · runner: docker server 29.1.3
Model: N/A (real model not evaluated)

Cases: 12 total · 10 known cause · 2 insufficient evidence · 0 errors

| Source | Top-1 | Top-3 | Valid diagnoses (known cause) | Abstained (valid responses) |
|---|---:|---:|---:|---:|
| Heuristic | 9/10 | 9/10 | 10/10 | 2/2 |

| Source | Runnable known-cause cases | Suggestions | Passed | Still fails | Unavailable |
|---|---:|---:|---:|---:|---:|
| heuristic | 10 | 9 | 9 | 0 | 0 |

Control changes: 0 still failed, 0 passed, 2 unavailable.

| Case | Heuristic top-1 | AI status | AI top-1 | Heuristic rerun | AI rerun |
|---|---|---|---|---|---|
| hero_httpx_proxies | hit | N/A | — | verified | — |
| bench_added_dep | hit | N/A | — | verified | — |
| bench_insufficient | — | N/A | — | — | — |
| bench_locale_collation | hit | N/A | — | verified | — |
| bench_missing_setting | hit | N/A | — | verified | — |
| bench_packaging_legacy | hit | N/A | — | verified | — |
| bench_pytest8_warns | miss | N/A | — | no_suggestion | — |
| bench_python_312_distutils | hit | N/A | — | verified | — |
| bench_python_39_union | hit | N/A | — | verified | — |
| bench_timezone_report | hit | N/A | — | verified | — |
| bench_unrunnable_import | — | N/A | — | — | — |
| bench_urllib3_retry | hit | N/A | — | verified | — |

The first cited difference in each hypothesis is scored as its primary cause. Unavailable or invalid AI responses are counted in coverage. Each source uses its own top suggestion. The same fixture set was used for development, so the figures describe this case suite.
