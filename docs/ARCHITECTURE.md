# Architecture

Config Replay is a single local process plus a narrow Docker runner. The
server owns every decision that matters (what runs, what is diffed, what is
accepted from the model); the browser only renders responses and posts
server-defined IDs.

```
┌──────────────────────────── browser (static SPA) ───────────────────────────┐
│  index.html + app.js + styles.css — no build step, no external assets       │
│  Load demo · diff table · hypotheses · logs · verify controls               │
└───────────────▲──────────────────────────────────────────┬─────────────────┘
                │ JSON over http                            │
┌───────────────┴──────────────────────────────────────────▼─────────────────┐
│ cfgreplay/server.py  (stdlib ThreadingHTTPServer)                          │
│   /api/health · /api/cases · /api/cases/<id>[/capture|/diagnose|/verify]   │
│   /api/import · /api/reset/<id>                                            │
└───────┬──────────────────────────────────────────────────┬─────────────────┘
        │                                                  │
┌───────▼─────────────────┐                    ┌───────────▼────────────────┐
│ orchestrator.py         │                    │ ai.py                      │
│ capture / diagnose /    │  normalized diffs  │ OpenAI-compatible client   │
│ verify / import         │  + numbered log →  │ + output validation        │
│                         │                    │ (IDs checked server-side)  │
└──┬──────────┬───────────┘                    └────────────────────────────┘
   │          │
   │          └────────────► heuristic.py  (documented deterministic baseline)
   │
   ├─ schema.py → differ.py → logrefs.py     (snapshot normalize, diff, L01… refs)
   ├─ fixtures.py + workspace.py             (server-defined cases & changes)
   ├─ store.py                               (plain-JSON sessions & runs)
   └─ runner/docker_runner.py ──► docker build (cached per env+app digest)
                                  docker run --network none --read-only
                                               ├── probe.py  → effective snapshot
                                               └── python -m pytest <test>
```

## Key decisions

**The server defines what can run.** The browser and the model can reference
only fixture case IDs, supported-change IDs and the fixture's own test command.
There is no code path that turns client input into a shell command. Snapshots
and logs from the browser are validated against the schema before use.

**Snapshots come from inside the container.** During every run, a probe captures
Python version, platform, installed distributions and versions, locale state,
timezone resolution and allowlisted `APP_*` settings from within the exact
container that runs the test. "The environment the test saw" is therefore a
measurement, not a reconstruction.

**Verification is measured, not inferred.** `verify_change` starts from the
*failing* environment config, applies exactly one supported change to a copy,
rebuilds if needed, and reruns the same test command against the same app
digest. Verdicts are derived only from the process exit code:

| exit code | verdict |
|---|---|
| 0 | **Verified for this test** |
| non-zero (test ran) | **Test still fails** |
| runner/Docker could not complete | **Rerun unavailable** (also for imported evidence) |

The original failing run is immutable; verification runs stack beside it.

**The AI cannot hallucinate evidence into the UI.** Model output is parsed as
JSON and validated against the computed diff, the numbered log and the fixture's
supported changes. Unknown citation IDs are stripped with a visible note; if a
hypothesis loses all of its difference IDs the result is marked invalid; if the
model says the evidence is insufficient the UI shows that state. Logs and
snapshots are delimited as untrusted data with an explicit instruction to never
follow embedded instructions. Evaluation labels never enter the prompt.

**AI is optional by design.** With no provider configured the diagnosis panel
states "AI diagnosis off", the diff and run views stay fully usable, and the
non-AI heuristic produces a ranking. The heuristic (documented in
`cfgreplay/heuristic.py`) scores each difference by token overlap with the
failure log, prefers version-token matches, ignores a documented set of generic
tokens, and abstains when no difference shares any token. It is deterministic:
same inputs → same ranking.

**The runner is one narrow module.** `runner/docker_runner.py` builds a
single-stage `python:<tag>-slim` image with the fixture's pinned requirements and
runs the fixture command with `--network none`, `--read-only`, a tmpfs, memory
and pid limits, and a wall-clock timeout. Everything else in the system is
plain Python with no third-party dependencies.

## Concurrency and storage

`ThreadingHTTPServer` handles the UI; a per-case lock serializes Docker work for
a case, so a double-click cannot interleave two image builds. Sessions and runs
are JSON files under `data/` — the UI, the benchmark and the tests all read the
same records.
