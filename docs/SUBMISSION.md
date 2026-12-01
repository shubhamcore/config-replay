# Config Replay

**Track** · Developer Tools

## Problem

A Python test can pass in CI and fail on a developer's machine even when both
run the same code. Comparing environments by hand leaves developers with a list
of differences and little evidence about which one caused the failure.

## Solution

Config Replay compares two environment snapshots and ranks likely causes from
their exact differences and the failing test log. Each hypothesis links to
specific evidence. A developer can apply one supported change and rerun the
same test in Docker against the same fixture revision. The result shows the
exit code, log and effective snapshot difference.

## What to show judges

In the bundled reporting-client case, HTTPX 0.27.2 accepts the app's proxy
configuration and 0.28.1 rejects it. The recorded timezone-only change still
fails. Restoring the HTTPX pin makes the same test pass. Both outcomes appear
side by side and can be inspected individually. Run both changes live when
Docker is available.

## Evaluation

The bundled suite includes ten labeled causes and two insufficient-evidence
cases. An independent run on the captured inputs confirmed the heuristic
ranks the expected cause first in nine of ten cases and abstains in both
insufficient-evidence cases. The local Qwen3 model ranked 9/10 known causes
first and abstained on 0/1
evaluated insufficient-evidence cases. Its top suggestion passed in
10/10 Docker reruns. See [live results and video](LIVE_RESULTS.md).

See the [prototype README](../README.md), [90-second demo](DEMO.md), and
[independent benchmark](../benchmark/results/review/latest.md).
