# Load tests

`sessions.js` is a k6 session model of readers trying the demos: each virtual user creates a
demo session, then repeatedly runs a demo and thinks for 3 to 10 seconds. The mix is 40%
router, 40% retrieval, 20% quantize, and 30% of runs use the catalog's example inputs (cache
hits, like clicking an example); the rest use unique questions so they do real inference.
Latency is recorded only after the ramp-up.

`run_capacity.sh` runs the sweep on the box: for each execution strategy (inline, thread pool,
micro-batching) it starts the service pinned to 2 vCPU, steps the number of concurrent
sessions, and stops a strategy once it is far past the SLO. `tools/loadtest_summary.py` turns
the per-step JSON into `results/loadtest/<label>/summary.json`, which the README is generated
from.

```bash
loadtest/run_capacity.sh                      # full sweep, about an hour
MODES=batched STEPS="200 400" loadtest/run_capacity.sh
uv run python tools/loadtest_summary.py results/loadtest/box-2vcpu
```

`data/questions.json` holds 5,000 questions from the HotpotQA training split (Yang et al., 2018;
CC BY-SA 4.0), used only as realistic, unique inputs.
