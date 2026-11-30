# developer-growth-analytics

A technical publishing site with live ML demos, the product analytics that show how developers
move through it, and the experiment platform used to improve it.

- **Site**: Next.js and TypeScript, statically generated MDX articles, interactive demos loaded
  only when they scroll into view, Lighthouse budgets enforced in CI.
- **Demo service**: async FastAPI running ONNX models on a CPU-sized thread pool with admission
  control, load-tested with a k6 session model against three other execution strategies.
- **Analytics**: a typed tracking plan (12 event types) generated into the site's SDK and the
  service's models, PostHog for collection, PostgreSQL as the system of record for funnels,
  attribution and experiments.
- **Experiments**: deterministic edge assignment with prerendered variants, SRM checks, delta
  method, regression adjustment and always-valid sequential tests, validated on simulations and
  public randomized-trial data before being used on real traffic.

Status: in progress. Design and milestones: [`docs/design.md`](docs/design.md). Event catalog:
[`docs/tracking-plan.md`](docs/tracking-plan.md).

Every number this README will report is generated from a file in [`results/`](results) by
[`tools/gen_readme.py`](tools/gen_readme.py), and CI fails if the README drifts from them.
Simulated results are labelled as simulated.

## Results

### Site performance

<!-- BEGIN:lighthouse -->
Lowest median score on any page and category: **100**. Worst page per category: performance 100, accessibility 100, best practices 100, SEO 100.

| Page | Performance | Accessibility | Best practices | SEO | LCP | TBT | CLS | JS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `/` | 100 | 100 | 100 | 100 | 0.76 s | 64 ms | 0.000 | 183 KB |
| `/about` | 100 | 100 | 100 | 100 | 0.76 s | 32 ms | 0.000 | 180 KB |
| `/x/control/posts/cuda-kernels-vs-cublas-flashattention` | 100 | 100 | 100 | 100 | 0.91 s | 62 ms | 0.000 | 183 KB |
| `/x/control/posts/hybrid-retrieval-100k-wikipedia` | 100 | 100 | 100 | 100 | 0.91 s | 54 ms | 0.000 | 183 KB |
| `/x/control/posts/learned-llm-router` | 100 | 100 | 100 | 100 | 0.91 s | 64 ms | 0.000 | 183 KB |
| `/x/control/posts/post-training-quantization-from-scratch` | 100 | 100 | 100 | 100 | 0.91 s | 51 ms | 0.000 | 183 KB |
| `/x/treatment/posts/hybrid-retrieval-100k-wikipedia` | 100 | 100 | 100 | 100 | 0.90 s | 53 ms | 0.004 | 187 KB |
| `/x/treatment/posts/learned-llm-router` | 100 | 100 | 100 | 100 | 0.91 s | 56 ms | 0.015 | 187 KB |
| `/x/treatment/posts/post-training-quantization-from-scratch` | 100 | 100 | 100 | 100 | 0.91 s | 53 ms | 0.003 | 187 KB |

Lighthouse 13.6.0, mobile preset, simulate throttling (150 ms RTT, 1.6 Mbps, 4x CPU slowdown), median of 5 runs per page, production build served by `next start` (commit `6bfe379`), analytics enabled against a stub ingestion endpoint. Articles are measured at both experiment arms; treatment pages load their demo, catalog included, during the page load. Scores are medians; LCP, TBT, CLS and JS (transferred script bytes) are from the median run. Source: [`results/lighthouse/box-mobile.json`](results/lighthouse/box-mobile.json).
<!-- END:lighthouse -->

CI enforces the same budget on every push: the build fails if any page's median score in any
category drops below 95 (`apps/web/lighthouserc.cjs`).

### Demo service capacity

<!-- BEGIN:loadtest -->
| Strategy (same code, same 2 vCPU) | Sessions at p95 < 300 ms and < 1% errors | p99 there | Next step up |
|---|---:|---:|---|
| Inference on the event loop | 300 | 212 ms | 400: p95 444 ms, 0.0% errors |
| Thread pool, one request per call | 500 | 262 ms | 600: p95 270 ms, 3.4% errors |
| Micro-batching, one batch in flight, 2 ms wait | 300 | 351 ms | 400: p95 308 ms, 0.7% errors |
| Pipelined micro-batching, one batch per vCPU, no wait | 400 | 216 ms | 500: p95 287 ms, 1.1% errors |

Thread pool, one request per call (the service default), step by step:

| Sessions | Runs/s | p50 | p95 | p99 | Errors | Shed | Cache hits |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 200 | 30.8 | 22 ms | 63 ms | 96 ms | 0.00% | 0 | 42% |
| 300 | 45.9 | 24 ms | 81 ms | 123 ms | 0.00% | 0 | 42% |
| 400 | 61.2 | 25 ms | 110 ms | 169 ms | 0.02% | 2 | 44% |
| 500 | 76.6 | 32 ms | 191 ms | 262 ms | 0.54% | 74 | 44% |
| 600 | 91.1 | 55 ms | 270 ms | 333 ms | 3.39% | 556 | 44% |
| 700 | 105.3 | 98 ms | 307 ms | 363 ms | 8.94% | 1695 | 47% |
| 800 | 121.0 | 39 ms | 318 ms | 372 ms | 14.07% | 3063 | 51% |
| 1,000 | 150.8 | 26 ms | 344 ms | 402 ms | 23.46% | 6369 | 58% |

k6 session model: each session runs a demo, then thinks 3 to 10 s, 40% router, 40% retrieval, 20% quantize, 30% example inputs. Latency is of successful runs, in the steady state after a 60 s ramp, over 180 s per step; errors include every rejected run. API pinned to CPUs 10,11 (one hyperthreaded P-core of a 12th Gen Intel(R) Core(TM) i7-12700H), k6 and Postgres on other cores; every run is written to Postgres. Commit `bcaec4b`. Source: [`results/loadtest/box-2vcpu/summary.json`](results/loadtest/box-2vcpu/summary.json).
<!-- END:loadtest -->

### Experiment engine

The onboarding experiment is pre-registered in
[`docs/experiments/onboarding_v1.md`](docs/experiments/onboarding_v1.md). Before it sees real
traffic, the engine is checked against simulations with known answers and a real randomized
trial:

<!-- BEGIN:experiments -->
**Simulated** (known truth; tests the statistics, not the site): 24% baseline, 24% to 30% for the A/B rows, 4,000 experiments per row, 34 looks.

| Procedure | False positives (A/A) | Power at 859/arm | Power at 1,718/arm | Mean stop, 1,718/arm max |
|---|---:|---:|---:|---:|
| Fixed horizon, one look | 4.9% | 79.3% | 97.5% | 1,718 (no early stop) |
| z test at every look (peeking) | 29.7% | 89.1% | 99.2% | 382 |
| Mixture SPRT at every look (used) | 1.5% | 48.5% | 88.3% | 912 |

Peeking's power is not comparable: it buys it with a 29.7% false-positive rate. Interval coverage: fixed-horizon 95.6%; the confidence sequence held at every look simultaneously in 99.1% of runs. SRM at p < 0.001 with 1,718 units: a 52/48 split is caught 4.5% of the time, 55/45 81.0%. Regression adjustment on first-touch channel cut variance by only 2.9% (coverage 96.8%): new visitors have no pre-period behaviour to adjust for.

**Real randomized trial**: Hillstrom MineThatData E-Mail Analytics Challenge (2008), 64,000 customers. Men's e-mail vs no e-mail, site visits: 10.6% to 18.3%, +7.66 points [7.00, 8.32]; SRM p = 0.90. Regression adjustment: variance -2.9%. Replayed in 200 random arrival orders, the sequential test stopped in 100.0% of them at a median 750 per arm (of 21,306), and its confidence sequence at the stop contained the full-sample estimate 100.0% of the time. Placebo A/A on the real no-e-mail arm (1,000 splits): 5.2% false positives at one look, 1.8% for the sequential test checked every 250 units.

Sources: [`results/experiments/validation.json`](results/experiments/validation.json), [`results/experiments/hillstrom.json`](results/experiments/hillstrom.json).
<!-- END:experiments -->

### Retrieval demo quality

The live search demo is a cheaper configuration than the pipeline its article measures (small
embedder, no reranker), so it is measured on its own:

<!-- BEGIN:retrieval -->
| Pipeline | Recall@10 [95% CI] | Both gold paragraphs in top 10 |
|---|---:|---:|
| hybrid (demo) | 83.9% [81.2%, 86.4%] | 69.8% |
| dense | 81.6% [78.9%, 84.2%] | 66.2% |
| bm25 | 75.2% [72.5%, 78.0%] | 53.2% |

400 answerable questions from the rag-evaluation-platform test split, answerable questions. bge-small-en-v1.5 (Qdrant ONNX), CLS pooling, 256 tokens; HNSW M=32, efSearch=128 (top-10 overlap with exact search 98.6%); BM25 k1=0.9, b=0.4; weighted fusion alpha=0.7 over the top 100 of each; no reranker. Per query, batched: embedding 4.4 ms, HNSW 0.18 ms, BM25 2.20 ms. Source: [`results/retrieval/demo_quality.json`](results/retrieval/demo_quality.json).
<!-- END:retrieval -->

## Layout

| Path | What |
|---|---|
| `tracking-plan.yaml` | Event definitions, the single source of truth for analytics |
| `tools/trackgen.py` | Generates the TypeScript SDK types, Pydantic models and docs from the plan |
| `apps/web` | The site: Next.js App Router, MDX articles in `content/posts`, demo islands, typed analytics SDK, edge proxy |
| `services/demo-api` | FastAPI demo service: ONNX embedder, router, hybrid search, quantizer, batcher with admission control |
| `analytics` | PostHog to Postgres sync, dbt warehouse models, traffic simulator, experiment engine |
| `db/migrations` | Postgres schema (dbmate): `app` (service), `raw` (synced events) |
| `loadtest` | k6 session model and the capacity sweep |
| `deploy/compose.yaml` | Local stack: Postgres, migrations, demo service |
| `packages/events` | TypeScript event types and runtime validation |
| `packages/events-py` | Pydantic event models and payload checks |
| `docs/` | Design, decisions, tracking plan |

## Development

Requirements: Docker. Everything runs in the dev image (`docker/dev.Dockerfile`: Node 24, pnpm,
Python 3.12 with uv, Chromium, k6, dbmate).

```bash
scripts/dev.sh 'uv sync --all-packages && pnpm install'
scripts/dev.sh 'uv run python tools/trackgen.py --check && uv run pytest -q && pnpm test'
```

After editing `tracking-plan.yaml`, regenerate with `uv run python tools/trackgen.py`; CI fails
if the generated files are stale.

## License

MIT
