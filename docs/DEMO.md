# 90-second demo script

**Prep:** `cd config-replay && python3 -m cfgreplay.server`, open
<http://127.0.0.1:8777>. Start Docker for live reruns. Configure a model for live AI diagnosis.
Without Docker, show the **Recorded** outcomes under **Latest result for each
tested change**. Select each result to inspect its own diff and log. Describe
these as captures from an earlier Docker run.

---

**0:00 — The question.**
"Python passes on CI, fails on my laptop, same commit. Config Replay answers
*why* — and proves the fix by rerunning the same test in the failing
environment."

**0:10 — Load the demo.**
Click **▶ Load demo case**.
Top strip: **PASS** (baseline, known-good) · **FAIL** (failing env). Point at the timing and exit codes. The bundled case includes recorded verifications.

**0:20 — The evidence.**
"...makes the fields, values and IDs easy to cite."
Point at **D01 `packages.httpx` 0.27.2 → 0.28.1** and the two harmless rows
(`TZ`, `APP_REGION`). "Five differences on purpose — three are noise."

**0:35 — Diagnose.**
Click **Diagnose**. (If no AI key is configured the app says *AI diagnosis off*
and shows the non-AI baseline — same layout, same citations.)
Top hypothesis: *httpx differs…* with evidence chips **D01**, **L3**.
Click **L3** → the numbered log opens and highlights `report-client deps:
httpx 0.28.1`. Scroll to **L24**: `TypeError: Client.__init__() got an
unexpected keyword argument 'proxies'`.

**0:50 — Verify the intended change.**
Click **Run & verify** on **Pin httpx to 0.27.2**.
Docker rebuilds the failing env with the pin and reruns the same test command
against the same app revision. Result: **Verified for this test**, exit 0,
with **Snapshot difference: failing env → verification** showing
`packages.httpx 0.28.1 → 0.27.2` and `packages.sniffio` added as a real
dependency of 0.27.2.

**1:10 — The rerun decides, not the hypothesis.**
Click **Run & verify** on the irrelevant **Set TZ=UTC**.
Result: **Test still fails**. "The guess didn't fix it, so the tool says so —
and the failing environment is still there for comparison."

**1:25 — Close.**
"The diff is real, the citations are validated, and the pass you just saw came
from an actual pytest run in Docker. That's Config Replay."

---

## Capture fresh baseline and failing runs

```bash
python3 benchmark/capture_cases.py --only hero_httpx_proxies --assert
```

Expected output:

```
docker: True (docker server …)
[captured  ~15s] hero_httpx_proxies
  baseline  PASS  exit=0 …
  failing   FAIL  exit=1 …
```

Then confirm the three reruns in the UI (or via the API):

```bash
curl -s -X POST localhost:8777/api/cases/hero_httpx_proxies/verify \
     -H 'Content-Type: application/json' -d '{"change_id":"CH_PIN_HTTPX_027"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['view']['verifications'][0]['verdict'])"
# Verified for this test

curl -s -X POST localhost:8777/api/cases/hero_httpx_proxies/verify \
     -H 'Content-Type: application/json' -d '{"change_id":"CH_TZ_UTC"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['view']['verifications'][0]['verdict'])"
# Test still fails
```
