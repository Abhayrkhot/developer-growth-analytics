# Design

A technical publishing site with live ML demos, the analytics that show how developers move
through it, and the experiment platform used to change that. This document records what is
built, why, and how each result is measured.

## Goals and the numbers that back them

| Area | Target | How it is measured |
|---|---|---|
| Site performance | Lighthouse 95+ on every page type | Lighthouse CI, mobile preset (simulated 4G, 4x CPU slowdown), median of 5 runs per URL, production build; repeated against the deployed site |
| Instrumentation | 12 typed event types with attribution on every event | Tracking plan as code; CI fails on drift between the plan, the TypeScript SDK, the Python models and the warehouse |
| Demo service | 200 concurrent sessions at p95 < 300 ms | k6 session model (real demo journeys with think time) against a CPU-capped container; report the largest session count that holds p95 < 300 ms and < 1% errors |
| Onboarding | Demo activation 24% to 36% | Pre-registered A/B test on real visitors, analysed in Postgres with always-valid sequential tests; the experiment engine is first validated on simulations with known effects and on public RCT data |

Rule for the README: every number is generated from a file in `results/`, and CI checks that the
README matches. Simulated results are labelled as simulated and never presented as user data.

## System

```
                 browser
                    |
        +-----------v------------+        +---------------------------+
        |  Next.js (static SSG)  |        |  PostHog Cloud            |
        |  proxy: assignment,    |------->|  /ingest first-party      |
        |  first-touch cookie    | events |  reverse proxy            |
        +-----------+------------+        +-------------+-------------+
                    | demo calls (CORS)                 | HogQL query API
        +-----------v------------+                      | (incremental sync)
        |  FastAPI demo service  |  server events       |
        |  ONNX Runtime, batcher |--------------------->|
        +-----------+------------+                      |
                    | demo_runs                         |
        +-----------v-----------------------------------v-------------+
        |  PostgreSQL: app.* (service data), raw.* (synced events),     |
        |  analytics.* (dbt models: sessions, funnels, attribution,     |
        |  exposures, activation)                                       |
        +-----------------------------+---------------------------------+
                                      |
                       experiment engine (Python): SRM, delta method,
                       regression adjustment, mSPRT, power, reports
```

| Component | Path | Stack |
|---|---|---|
| Site | `apps/web` | Next.js, TypeScript, MDX, static generation |
| Event SDK | `packages/events` | TypeScript, generated from the tracking plan |
| Event models | `packages/events-py` | Pydantic, generated from the tracking plan |
| Demo service | `services/demo-api` | FastAPI, asyncio, ONNX Runtime, asyncpg |
| Warehouse and experiments | `analytics` | PostgreSQL, dbt, NumPy/SciPy |
| Load tests | `loadtest` | k6 |
| Tracking plan | `tracking-plan.yaml` | YAML, `tools/trackgen.py` |

## Decisions

### D1. Tracking plan as code

Events are declared once in `tracking-plan.yaml` (name, funnel stage, client or server source,
typed properties, enums, bounds). `tools/trackgen.py` generates the TypeScript types and runtime
spec, the Pydantic models and `docs/tracking-plan.md`. A typo in an event or property name is a
compile error in the site and a validation error in the service, and CI fails if any generated
file is stale. The generator rejects property names that suggest personal data (email, IP, raw
search text), so the plan cannot quietly start collecting it.

Alternative considered: hand-written types per language. They drift, and drift in analytics is
silent: the dashboard just shows fewer events.

### D2. Server-side truth for activation

Activation (a visitor runs a demo successfully) is counted from the demo service's own
`app.demo_runs` table, not from browser events. Developer audiences block analytics scripts at
high rates; a browser-only numerator undercounts activation by an unknown, possibly
variant-dependent amount. The browser `demo_run_requested` event carries a `run_id` that joins
it to the server record, which also measures how much client-side loss there is.

### D3. First-party ingestion path

Browser events go to `/ingest` on the site's own origin and are reverse-proxied to PostHog, so
blocklists that match PostHog's domain do not drop them. The PostHog script loads after the page
is idle, so it never competes with the content for the main thread.

### D4. Assignment at the edge, variants prerendered

The experiment variant is assigned in the Next.js proxy (middleware) by hashing the visitor id
with the experiment salt, then the request is rewritten to a statically prerendered variant of
the page. Consequences:

- no client-side flag fetch on the critical path, so no flicker and no layout shift;
- both variants are static and CDN-cacheable, so the experiment costs nothing in Lighthouse;
- assignment is deterministic and reproducible offline: the analysis recomputes every
  visitor's arm from the same hash and flags any mismatch.

Known bots are not assigned and see the control page. Exposure is logged when the
variant-dependent component mounts, not at assignment, so visitors who never render it are not
counted.

### D5. Postgres as the system of record, PostHog as the collector

PostHog is used for what it is good at (collection, session context, ad hoc product analytics).
Funnels, attribution and experiment analysis run in Postgres from events pulled with PostHog's
HogQL query API: an incremental sync keyed on a timestamp watermark with an overlap window,
idempotent on event UUID, with events that fail the tracking plan written to a quarantine table
instead of being dropped. The analysis can be rerun from the warehouse without depending on a
vendor UI, and the same code runs on simulated or historical data.

### D6. Inference off the event loop, on a thread pool with admission control

Model inference is CPU-bound. Running it on the asyncio loop stalls every other request. Each
model call runs in a worker thread (ONNX Runtime, NumPy and FAISS release the GIL), one worker
per CPU, counted from the cgroup quota so that a `--cpus 2` container gets two workers rather
than one per host CPU. When work is queued ahead of a request and its expected time to result
exceeds the 250 ms budget, the service rejects it with 503 and `Retry-After` instead of letting
every request get slow. A request that would start at once is always admitted.

Micro-batching was built and measured, and is not the default. The load tests compare four
strategies on the same code and 2 vCPU (README, "Load test"). The thread pool held the most
sessions within the SLO and degraded most gently past it. Readers think for seconds between
runs, so arrivals are sparse: batches averaged 1.0 to 2.1 requests even past saturation, too
few to amortise anything, while the fill wait and the single batch in flight add queueing. The
batcher stays available (`DGA_INFERENCE_MODE=batched`) for a workload with denser arrivals.

The first sweep also found a failure mode of the admission control itself. It judged every
request, including one that would start on an idle worker, by a moving average of batch time.
A few slow batches pushed the average over the budget; from then on every request was rejected,
nothing completed to correct the average, and one stage served nothing for the rest of the run.
Only requests with work queued ahead of them are now shed, and a regression test pins it.

### D7. Sequential testing for a low-traffic site

A new site gets little traffic, so the experiment will be watched while it runs. Repeatedly
checking a fixed-horizon test inflates false positives. The engine reports always-valid p-values
and confidence sequences (mixture SPRT), so checking daily is safe. Its false positive rate
under continuous monitoring is measured by simulation before it is trusted.

## Milestones

| | Scope |
|---|---|
| M0 | Repo, dev environment on the box, tracking plan and generators, CI |
| M1 | Site: MDX articles from the measured results of other projects, SEO, security headers, Lighthouse CI budgets |
| M2 | Demo service: router, hybrid retrieval and quantization demos, batcher, admission control, Postgres run log, metrics |
| M3 | Load tests: session model, design comparison, capacity at the latency SLO |
| M4 | Analytics: PostHog SDK wiring, server events, sync to Postgres, dbt models for sessions, funnels and attribution |
| M5 | Experiment engine: assignment, exposure, SRM, delta method, regression adjustment, mSPRT; validation on simulations and public RCT data |
| M6 | Deploy, pre-register and run the onboarding experiment on real traffic |
