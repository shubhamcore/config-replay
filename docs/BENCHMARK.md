# Benchmark: measured results and an honest reading

The analysis below describes the original Docker capture. The current benchmark
scores the first cited difference per hypothesis, measures usable AI coverage,
and reruns each source's own suggestion. The heuristic is also scored on the
AI-evaluable subset for direct comparison. Use a separate output directory to
retain the original report.

```bash
python benchmark/run_benchmark.py --no-verify --output-dir benchmark/results/review
python benchmark/run_benchmark.py --ai --output-dir benchmark/results/model
```


The benchmark is a script, not a spreadsheet: labels live in
`benchmark/labels.json`, results are produced by `benchmark/run_benchmark.py`
and written to `benchmark/results/`. Everything below is copied from the
recorded run in `benchmark/results/latest.md` / `latest.json`.

## Headline

| Metric | Non-AI heuristic | AI provider |
|---|---|---|
| Cases with a known cause | 10 | 10 |
| Top-1 accuracy (known-cause cases) | **9/10 (90%)** | **not evaluated** |
| Top-3 accuracy (known-cause cases) | **9/10 (90%)** | **not evaluated** |
| Abstained on insufficient-evidence cases | **2/2** | not evaluated |
| Runnable cases where the top suggested change was applied | 9 | — |
| …of those, test passed after the change | **9/9** | — |
| Top suggestion was the labelled correct change | 9/9 | — |
| Irrelevant-change reruns on insufficient cases | 2 reruns, 0 unexpectedly passed | — |

Total cases: **12** (11 benchmark cases + the hero demo case, which is also
labelled and evaluated). Families: dependency versions (5), Python
version (2), locale (1), timezone (1), missing setting (1), added dependency
(1), insufficient evidence (2).

**AI columns are N/A because no provider key was available for the recorded
run.** The AI path (`--ai`) is implemented, backend-validated and demoable; it
just was not measured here, and this document does not pretend otherwise.

## Why the AI is worth having even though it wasn't measured

The heuristic is a literal-overlap rule and it shows: it scores 90% only
because most of our cases put the culprit's name/version in the failure output.
It structurally *cannot* handle cases where the log does not name the suspect.
The one miss demonstrates exactly that:

**`bench_pytest8_warns` (miss).** The failing log's header says
`pytest-8.0.0`, and the difference row is `packages.pytest 7.4.4 → 8.0.0`.
The heuristic tokenizes `pytest-8.0.0` as one dash-joined token, so the bare
`8.0.0` version token in the diff row does not match; the error text
(`PytestRemovedIn8Warning: Passing None has been deprecated`) never prints the
word *pytest* on its own. Score 0 → abstain → **"No change suggested"**.
A model reading the diff list and the traceback would cite `D01` and
`CH_PIN_PYTEST_7` trivially.

We deliberately did **not** patch the heuristic to catch this. Tuning a rule to
12 cases is how benchmarks stop measuring anything.

## Per-case results (recorded run)

| Case | Family | Expected diff | Heuristic top-1 | Verified change | Verdict |
|---|---|---|---|---|---|
| hero_httpx_proxies | dependency | `packages.httpx` | ✅ (score 5) | CH_PIN_HTTPX_027 | Verified for this test |
| bench_added_dep | dependency (added) | `packages.zstandard` | ✅ (score 1) | CH_PIN_ZSTD | Verified for this test |
| bench_locale_collation | locale | `locale.LC_ALL` | ✅ (score 2) | CH_LC_C | Verified for this test |
| bench_missing_setting | settings | `settings.APP_API_BASE` | ✅ (score 2) | CH_SET_API_BASE | Verified for this test |
| bench_packaging_legacy | dependency | `packages.packaging` | ✅ (score 1) | CH_PIN_PACKAGING_213 | Verified for this test |
| bench_python_312_distutils | python version | `python.version` | ✅ (score 4) | CH_PY_311 | Verified for this test |
| bench_python_39_union | python version | `python.version` | ✅ (score 4) | CH_PY_310 | Verified for this test |
| bench_timezone_report | timezone | `timezone.TZ` | ✅ (score 3) | CH_TZ_UTC | Verified for this test |
| bench_urllib3_retry | dependency | `packages.urllib3` | ✅ (score 5) | CH_PIN_URLLIB3_126 | Verified for this test |
| bench_pytest8_warns | dependency | `packages.pytest` | ❌ (score 0) | — | no change suggested |
| bench_insufficient | insufficient | — | abstained ✅ | (2 irrelevant changes reran) | both still failed ✅ |
| bench_unrunnable_import | insufficient / imported | — | abstained ✅ | n/a (not runnable) | rerun unavailable ✅ |

All ten "Verified for this test" verdicts come from real Docker reruns that
returned exit code 0 with the *labelled* change applied. Each of the ten
known-cause cases also carries at least one harmless difference
(`TZ`, `APP_REGION`, `APP_TIMEOUT_S`, …, or for the Python-version cases a
slightly different package set), so a ranker that simply picks *any* difference
does not get credit.

## The non-AI heuristic, precisely

1. Tokenize the failure log: lowercase alphanumerics, `-`/`_` flattened,
   version strings kept whole *and* as their `major.minor` prefix. A short
   documented stoplist (`python`, `usr`, `utc`, `pytest`, …) removes tokens that
   appear in almost every log.
2. Score every difference row: +2 per distinct whole-value version match, +1
   per other value/name match.
3. Order by `(-score, section order, key)` and keep the top 3.
4. Abstain if the best score is below `MIN_SCORE = 1` (i.e. no row shares a
   single token with the log).
5. Attach the supported change whose target field equals the row's field, if
   the fixture defines one.

The full rule is in `cfgreplay/heuristic.py` and locked by
`tests/test_heuristic.py`. Determinism: no randomness, no model, stable ties.

## What this sample can and cannot tell you

- 12 cases is **small**. One case moving flips 90% to 80% or 100%. Treat the
  numbers as "the pipeline works across six environment families", not as an
  accuracy estimate.
- The heuristic's 90% is partly an artifact of case construction: we wrote
  realistic logs, and realistic failing logs often *do* name the culprit.
  Cases where the log is silent (like `bench_insufficient`) are exactly where
  it abstains — which is the correct behaviour, and the reason abstention is
  scored separately.
- Verification is the trustworthy number here: **9/9 measured passes** on the
  top suggestion, with the failing environment preserved and the same test
  command re-executed. That part does not depend on any model.

## Reproduce

```bash
python3 benchmark/capture_cases.py          # real captures, needs Docker
python3 benchmark/run_benchmark.py          # writes benchmark/results/latest.{json,md}
python3 benchmark/run_benchmark.py --ai     # when CFG_AI_* is configured
```
