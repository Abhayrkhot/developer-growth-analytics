# Load tests

`sessions.js` is a k6 session model of readers trying the demos: each virtual user creates a
demo session, then repeatedly runs a demo and thinks for 3 to 10 seconds. The mix is 40%
router, 40% retrieval, 20% quantize, and 30% of runs use the catalog's example inputs (cache
hits, like clicking an example); the rest use unique questions so they do real inference.
Latency is recorded only after the ramp-up.

`run_capacity.sh` runs the sweep on the box. It builds the service image from the working tree,
then for each execution strategy starts the service pinned to 2 vCPU, steps the number of
concurrent sessions, and stops a strategy once it is far past the SLO:

| Mode | Model calls |
|---|---|
| `inline` | on the event loop, ONNX Runtime using both vCPUs |
| `threadpool` | one request per call, one worker per vCPU, one ONNX thread each |
| `batched` | micro-batches of up to 16, one in flight, up to 2 ms to fill |
| `pipelined` | micro-batches, one in flight per vCPU, one ONNX thread each, no fill wait |

Capacity is the most sessions at which successful runs have p95 under 300 ms and fewer than 1%
of runs are rejected or fail. `tools/loadtest_summary.py` turns the per-step JSON into
`results/loadtest/<label>/summary.json`, which the README is generated from.

```bash
loadtest/run_capacity.sh                      # full sweep, about 90 minutes
MODES=batched STEPS="200 400" loadtest/run_capacity.sh
uv run python tools/loadtest_summary.py results/loadtest/box-2vcpu
```

## What the sweeps found

- **The thread pool wins at this traffic shape.** Results are in the README's load-test table.
  Readers think for 3 to 10 s between runs, so even past saturation the micro-batcher's batches
  averaged 1.0 to 2.1 requests; the fill wait and a single batch in flight cost more than the
  batching saved. Past capacity the thread pool keeps p95 near the SLO and sheds the excess,
  while both batching modes let p95 climb to 0.6 to 1.3 s.
- **Admission control can lock itself out.** The first sweep rejected every uncached request
  in one stage for the rest of a run: a few slow batches pushed the moving-average batch time
  over the budget, the batcher shed even requests that would have started on an idle worker,
  so nothing completed and the average never recovered. Its results were discarded; the fix
  (shed only when work is queued ahead) has a regression test in `tests/test_batcher.py`.
- **Measure what users get.** Rejected runs return in about a millisecond, so their latency
  hides overload. The thresholds use the latency of successful runs and count every rejection
  as an error.
- **Keep-alive must outlast think time.** With uvicorn's default 5 s keep-alive the service
  closed idle connections while sessions were thinking and k6 saw EOF errors; the image sets
  75 s.

`data/questions.json` holds 5,000 questions from the HotpotQA training split (Yang et al., 2018;
CC BY-SA 4.0), used only as realistic, unique inputs.
