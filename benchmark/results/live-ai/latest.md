# Config Replay benchmark

Run: `20261201T000704Z` · runner: docker server 29.1.3
Model: Qwen3-4B-Instruct-2507-Q4_K_M

Cases: 12 total · 10 known cause · 2 insufficient evidence · 0 errors

| Source | Top-1 | Top-3 | Valid diagnoses (known cause) | Abstained (valid responses) |
|---|---:|---:|---:|---:|
| Heuristic | 9/10 | 9/10 | 10/10 | 2/2 |
| AI | 9/10 | 9/10 | 10/10 | 0/1 |
| Heuristic on AI-evaluable cases | 9/10 | 9/10 | 10/10 | — |

| Source | Runnable known-cause cases | Suggestions | Passed | Still fails | Unavailable |
|---|---:|---:|---:|---:|---:|
| heuristic | 10 | 9 | 9 | 0 | 0 |
| ai | 10 | 10 | 10 | 0 | 0 |

Control changes: 0 still failed, 0 passed, 2 unavailable.

| Case | Heuristic top-1 | AI status | AI top-1 | Heuristic rerun | AI rerun |
|---|---|---|---|---|---|
| hero_httpx_proxies | hit | ok | hit | verified | verified |
| bench_added_dep | hit | ok | hit | verified | verified |
| bench_insufficient | — | invalid | — | — | — |
| bench_locale_collation | hit | ok | miss | verified | verified |
| bench_missing_setting | hit | ok | hit | verified | verified |
| bench_packaging_legacy | hit | ok | hit | verified | verified |
| bench_pytest8_warns | miss | ok | hit | no_suggestion | verified |
| bench_python_312_distutils | hit | ok | hit | verified | verified |
| bench_python_39_union | hit | ok | hit | verified | verified |
| bench_timezone_report | hit | ok | hit | verified | verified |
| bench_unrunnable_import | — | ok | — | — | — |
| bench_urllib3_retry | hit | ok | hit | verified | verified |

The first cited difference in each hypothesis is scored as its primary cause. Unavailable or invalid AI responses are counted in coverage. Each source uses its own top suggestion. The same fixture set was used for development, so the figures describe this case suite.
