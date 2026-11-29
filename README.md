# developer-growth-analytics

A technical publishing site with live ML demos, the product analytics that show how developers
move through it, and the experiment platform used to improve it.

- **Site**: Next.js and TypeScript, statically generated MDX articles, interactive demos loaded
  only when they scroll into view, Lighthouse budgets enforced in CI.
- **Demo service**: async FastAPI running ONNX models behind a micro-batcher with admission
  control, load-tested with a k6 session model.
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
| `/` | 100 | 100 | 100 | 100 | 0.76 s | 30 ms | 0.000 | 143 KB |
| `/about` | 100 | 100 | 100 | 100 | 0.76 s | 64 ms | 0.000 | 142 KB |
| `/posts/cuda-kernels-vs-cublas-flashattention` | 100 | 100 | 100 | 100 | 0.91 s | 24 ms | 0.000 | 143 KB |
| `/posts/hybrid-retrieval-100k-wikipedia` | 100 | 100 | 100 | 100 | 0.91 s | 29 ms | 0.000 | 143 KB |
| `/posts/learned-llm-router` | 100 | 100 | 100 | 100 | 0.91 s | 57 ms | 0.000 | 143 KB |
| `/posts/post-training-quantization-from-scratch` | 100 | 100 | 100 | 100 | 0.91 s | 33 ms | 0.000 | 143 KB |

Lighthouse 13.6.0, mobile preset, simulate throttling (150 ms RTT, 1.6 Mbps, 4x CPU slowdown), median of 5 runs per page, production build served by `next start` (commit `a46976a`). Scores are medians; LCP, TBT, CLS and JS (transferred script bytes) are from the median run. Source: [`results/lighthouse/box-mobile.json`](results/lighthouse/box-mobile.json).
<!-- END:lighthouse -->

CI enforces the same budget on every push: the build fails if any page's median score in any
category drops below 95 (`apps/web/lighthouserc.cjs`).

### Demo service capacity

<!-- BEGIN:loadtest -->
_Not measured yet._
<!-- END:loadtest -->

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
| `services/demo-api` | FastAPI demo service: ONNX embedder, router, hybrid search, quantizer, micro-batcher |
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
