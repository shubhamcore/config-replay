# Config Replay

**Why does this Python test pass in one environment and fail in another?**

Config Replay compares a known-good environment with a failing one, ranks the
likely causes with citations to exact evidence, and reruns the same test after
one targeted change — in Docker, against the same application revision — so a
*machine* decides whether the fix worked.

Built for **AI Vibeathon 2026** in the **Developer Tools** track.

[![CI](https://github.com/shubhamcore/config-replay/actions/workflows/ci.yml/badge.svg)](https://github.com/shubhamcore/config-replay/actions/workflows/ci.yml)

**Judge walkthrough:** Run `python -m cfgreplay.server` and click **Load demo case**.
Under **Latest result for each tested change**, select the recorded HTTPX pin
(PASS) and the recorded timezone change (FAIL). Each selection shows its own
snapshot diff, log, revision, exit code, and timestamp. Docker enables fresh
reruns. A configured model enables live AI diagnosis.

[Round 1 deck](docs/Config-Replay-Round-1.pptx) ·
[Live results and 90-second recording](docs/LIVE_RESULTS.md) ·
[Real AI benchmark](benchmark/results/live-ai/latest.md) ·
[Independent ranking check](benchmark/results/review/latest.md) ·
[Demo script](docs/DEMO.md)

| Diff + ranked hypotheses | Verified rerun |
|---|---|
| ![diagnosed](docs/demo/live-ai-diagnosis.png) | ![verified](docs/demo/live-docker-verification.png) |

More screenshots: [`docs/shots/`](docs/shots/) — the *Test still fails* state,
the insufficient-evidence state, the imported/unrunnable state, and the
*AI configured but unreachable* fallback state.

## What it does (60 seconds)

1. **Compare** — loads two environment snapshots captured from real Docker runs
   and shows them side by side with a stable ID per difference (`D01`, `D02`, …).
2. **Diagnose** — sends the numbered differences plus the numbered failing log to
   a configurable OpenAI-compatible model, validates every citation on the
   backend, and shows up to three ranked hypotheses. Without an AI provider it
   runs a transparent non-AI baseline instead, and says so.
3. **Verify** — applies **one** supported change to a *copy* of the failing
   environment and reruns the *same* test. The UI reports
   **Verified for this test**, **Test still fails**, or **Rerun unavailable**,
   plus the exact snapshot difference between the failing run and the rerun.
   The original failing environment stays visible for comparison.

## Prerequisites

- Python **3.10+** (stdlib only — no pip install needed to *run* the app)
- **Docker** for real reruns (the app runs, and pre-captured results display,
  without it; reruns show "Rerun unavailable")
- The local web app also runs on Windows. For reruns use Docker with Linux containers.

## Start the app

```bash
cd config-replay
python3 -m cfgreplay.server
# open http://127.0.0.1:8777
```

Then click **▶ Load demo case** (bundled captures load instantly; the server
captures fresh runs only if a case has never been captured).

The server binds to loopback by default. Set `PORT` to change the port. Data is stored as plain JSON under `data/`
(override with `CFG_DATA_DIR`).

## AI configuration

The AI layer is optional. Configure an OpenAI-compatible
`/chat/completions` provider to enable model diagnosis:

```bash
export CFG_AI_BASE_URL="https://api.openai.com/v1"   # or a local gateway
export CFG_AI_API_KEY="sk-…"
export CFG_AI_MODEL="gpt-4o-mini"                    # anything the endpoint serves
# optional
export CFG_AI_TIMEOUT_S=45
export CFG_AI_JSON_MODE=auto      # auto | object | none  (response_format handling)
```

With no key: the app reports **"AI diagnosis off"** in the header and in the
diagnosis panel, keeps the diff and run views fully usable, and evaluates the
non-AI baseline ranker instead. Nothing is sent anywhere unless you configure a
provider. Model output is treated as untrusted: JSON is parsed, every
difference ID / log reference / proposed change ID is validated on the backend,
and invalid citations are stripped (or the whole result is marked invalid if
nothing survives — see `cfgreplay/ai.py` and `tests/test_validation.py`).

To check provider reachability: `python3 -m cfgreplay.ai`. When a provider is configured, diagnosis sends the selected diff and failing log to it. Use sanitized evidence and keep credentials in your shell environment.

## Demo steps (≈90 seconds)

The script is in [`docs/DEMO.md`](docs/DEMO.md). Short version:

1. Click **Load demo case** → see baseline **PASS** and failing env **FAIL**.
2. Diff shows the `httpx 0.27.2 → 0.28.1` change plus two harmless differences
   (`TZ`, `APP_REGION`).
3. Click **Diagnose** → top hypothesis cites the `httpx` diff and log line
   `L3` (and `L24`: `TypeError: … unexpected keyword argument 'proxies'`).
4. Click **Run & verify** on **Pin httpx to 0.27.2** → real Docker rerun →
   **Verified for this test**, with the before/after snapshot proving the pin.
5. Click **Run & verify** on the irrelevant change **Set TZ=UTC** → the rerun
   **still fails**, demonstrating that the machine decides, not the hypothesis.

## Reprovision the demo in a separate data directory

```bash
export CFG_DATA_DIR="$(mktemp -d)"
python3 benchmark/capture_cases.py --only hero_httpx_proxies --assert
python3 -m cfgreplay.server
```

`--assert` fails loudly if the baseline does not PASS or the failing env does
not FAIL, i.e. the demo can never silently degrade. Add `--verify` to also rerun
each captured case with its labelled change and require **Verified for this
test** — so "runnable" is only ever claimed for cases that actually ran.

## Tests

```bash
python3 -m unittest discover -s tests
python3 -m unittest tests.test_e2e_docker -v     # 5 real-Docker end-to-end checks
```

- `tests/test_snapshot.py` — schema validation, package normalization, stable &
  deterministic difference IDs, change-kind labelling.
- `tests/test_validation.py` — invalid/hallucinated evidence IDs, log refs and
  change IDs; abstention; prompt-injection delimiters; "no labels in prompt".
- `tests/test_verification.py` — verified / still-fails / unavailable verdicts,
  change application, stacked runs, preserved baseline & failing runs.
- `tests/test_e2e_docker.py` — **real Docker run**: baseline PASS, failing FAIL,
  irrelevant change still fails, intended change verified, same app revision.
  Skips (not fails) when Docker is absent.
- `tests/test_heuristic.py` — locks the non-AI baseline's documented rule.

## Benchmark

```bash
python3 benchmark/capture_cases.py                 # capture all runnable cases (Docker)
python3 benchmark/run_benchmark.py                 # diagnose + verify everything
python3 benchmark/run_benchmark.py --no-verify     # no Docker
python3 benchmark/run_benchmark.py --ai            # also evaluate the configured model
```

Results are written to `benchmark/results/benchmark-<stamp>.{json,md}` and
`latest.{json,md}`. Labels live in `benchmark/labels.json` and are **never**
included in a model prompt. See [`docs/BENCHMARK.md`](docs/BENCHMARK.md) for the
analysis and an honest reading of the numbers.

## Snapshots & logs

- Schema and an example: [`docs/SNAPSHOT_SCHEMA.md`](docs/SNAPSHOT_SCHEMA.md)
- Bundled sample snapshots: `fixtures/cases/*/baseline.snapshot.json`,
  `failing.snapshot.json` (the non-runnable case) and the captured sessions in
  `data/cases/*/session.json`.
- Import your own evidence in the UI (**Import snapshots + log**) to get
  diagnosis without execution; reruns are clearly marked unavailable.

## Repository layout

```
cfgreplay/           Python package (stdlib only)
  schema.py          snapshot schema + normalization
  differ.py          deterministic diffing with stable IDs
  logrefs.py         numbered log lines (L01…)
  heuristic.py       documented, deterministic non-AI ranker
  ai.py              OpenAI-compatible provider + output validation
  fixtures.py        fixture case loading/validation
  workspace.py       env configs + supported-change application
  orchestrator.py    capture / diagnose / verify / import
  store.py           JSON persistence
  server.py          HTTP server + JSON API
runner/
  docker_runner.py   narrow Docker runner + in-container probe
app/static/          single-page UI (no build step, no external assets)
fixtures/cases/      bundled apps, tests, environment variants, changes
benchmark/           labels.json, capture_cases.py, run_benchmark.py, results/
tests/               unit + real-Docker end-to-end tests
docs/                README assets, architecture, demo script, benchmark notes
data/                captured runs and sessions (plain JSON)
```

## Known limitations

- The benchmark covers twelve development fixtures. See [Live results](docs/LIVE_RESULTS.md)
  for model coverage, Docker rerun outcomes and the tested model configuration.
- **Python only**, **local only**, **no auth**, **no GitHub integration** — by
  scope. The runner executes fixture-defined commands only; imported data is
  never executed.
- The heuristic baseline is a literal-overlap rule. It misses cases where the
  version only appears joined (e.g. `pytest-8.0.0` in the header) — see
  `docs/BENCHMARK.md` for the measured miss. The threshold and tokenization are
  deliberately *not* tuned to the 12-case set; the sample is too small.
- The one bundled "imported" case has no runnable fixture, so its rerun state is
  permanently "unavailable" by design.
- Docker builds are single-stage `python:<tag>-slim` images; pip needs network
  at build time (the test phase runs `--network none`). Expect ~3–15 s per rerun
  depending on the image cache.
- Result labels like "Verified for this test" are truthful only for the exact
  captured test; they are not a claim about the rest of the suite.
