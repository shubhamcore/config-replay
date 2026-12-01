# Live results

[90-second Docker demo](demo/Config-Replay-90s-Docker-Demo.webm) ·
[Run evidence](demo/Config-Replay-90s-Docker-Demo.json) ·
[Benchmark report](../benchmark/results/live-ai/latest.md) ·
[Raw benchmark results](../benchmark/results/live-ai/latest.json)

## Docker demonstration

Both reruns started from the same failing capture and used app revision
`29385d7dcb59`. The recording includes a diagnosis from Qwen3-4B-Instruct-2507-Q4_K_M.

| Run | Exit code | Outcome |
|---|---:|---|
| Baseline | 0 | Pass |
| Failing environment | 1 | Fail |
| Set TZ=UTC | 1 | Test still fails |
| Restore HTTPX 0.27.2 | 0 | Verified for this test |

Docker engine 29.1.3, Ubuntu WSL 2. All 55 project tests passed, including the
five Docker tests. The captioned recording is approximately 90 seconds.
Video SHA-256 is `c94c44ffcc8a7a96ee22b1c6b38bcbd11e880d9ccdccb0e887c518eb87f390ae`.

## Real model benchmark

Local Qwen3-4B-Instruct-2507 Q4_K_M via llama.cpp b12870, JSON object mode and
temperature 0. The model file SHA-256 matched `8cdb57cbb880d313736a9bc4e3d3d2485f145b5e19cf33783746e753e82641fc`.

| Measure | Heuristic | Qwen3 |
|---|---:|---:|
| Primary cause ranked first | 9/10 | 9/10 |
| Primary cause within top three | 9/10 | 9/10 |
| Abstained on insufficient-evidence cases | 2/2 | 0/1 |
| Top suggested change passed in Docker | 9/9 | 10/10 |
| Unavailable suggestion reruns | 0 | 0 |

Qwen3 speculated on one insufficient-evidence case and returned invalid output
on the other. Both are included in the raw results. The heuristic abstained on
both.

The heuristic ranked 9/10 cases first on the
same AI-evaluable subset. The suite contains 10 known causes
and 2 insufficient-evidence cases. These are development
fixtures and the sample is small.

The recording captures fresh runs of the demo fixture. The full benchmark uses
the exact input captures under `benchmark/captures/` and Docker tests each
source's suggested changes independently. With a configured model and Docker
running, reproduce it with:

```bash
CFG_DATA_DIR=benchmark/captures python3 benchmark/run_benchmark.py --ai --jobs 4
```

The revision check rejected two controls tied to an older capture. A fresh
capture verified that both control changes still fail.
[Fresh control report](../benchmark/results/live-control/latest.md)

[Model weights](https://huggingface.co/lmstudio-community/Qwen3-4B-Instruct-2507-GGUF) ·
[llama.cpp build](https://github.com/ggml-org/llama.cpp/releases/tag/b12870)
