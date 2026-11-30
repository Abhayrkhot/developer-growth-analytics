// k6 session model for the demo service.
//
// Each virtual user is one reader's demo session: it creates a session token, then loops
// "run a demo, then think" with 3 to 10 s between runs (uniform), the way a reader tries a demo
// while reading. The demo mix is 40% router, 40% retrieval, 20% quantize. A share of runs use
// the catalog's example inputs (cache hits, like a reader clicking an example); the rest use
// unique HotpotQA questions, so they miss the cache and do real inference.
//
// Latency is recorded only after the ramp-up, so the numbers describe the steady state at
// SESSIONS concurrent sessions.
//
//   k6 run -e API_URL=http://127.0.0.1:26800 -e SESSIONS=200 -e OUT=result.json sessions.js
import http from "k6/http";
import { check, sleep } from "k6";
import { SharedArray } from "k6/data";
import exec from "k6/execution";
import { Counter, Rate, Trend } from "k6/metrics";

const BASE = __ENV.API_URL || "http://127.0.0.1:26800";
const SESSIONS = Number(__ENV.SESSIONS || 200);
const RAMP_S = Number(__ENV.RAMP_S || 60);
const HOLD_S = Number(__ENV.HOLD_S || 180);
const THINK_MIN = Number(__ENV.THINK_MIN || 3);
const THINK_MAX = Number(__ENV.THINK_MAX || 10);
const EXAMPLE_SHARE = Number(__ENV.EXAMPLE_SHARE || 0.3);
const SLO_MS = Number(__ENV.SLO_MS || 300);

const questions = new SharedArray("questions", () => JSON.parse(open(__ENV.QUESTIONS || "./data/questions.json")));

const runLatency = new Trend("run_latency", true); // every response, including 503s
const okLatency = new Trend("ok_latency", true); // successful runs only: what a reader waits for
const runErrors = new Rate("run_errors");
const runs = new Counter("runs");
const shed = new Counter("runs_shed");
const limited = new Counter("runs_rate_limited");
const cacheHits = new Rate("run_cache_hit");

export const options = {
  scenarios: {
    sessions: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [
        { duration: `${RAMP_S}s`, target: SESSIONS },
        { duration: `${HOLD_S}s`, target: SESSIONS },
      ],
      gracefulRampDown: "5s",
      gracefulStop: "10s",
    },
  },
  thresholds: {
    ok_latency: [`p(95)<${SLO_MS}`],
    run_errors: ["rate<0.01"],
    // Non-binding: these only make k6 report per-demo latency in the summary.
    "ok_latency{demo:router}": ["max>=0"],
    "ok_latency{demo:retrieval}": ["max>=0"],
    "ok_latency{demo:quantize}": ["max>=0"],
  },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max", "count"],
  discardResponseBodies: false,
  noConnectionReuse: false,
};

function uuid4() {
  const h = "0123456789abcdef";
  let s = "";
  for (let i = 0; i < 36; i++) {
    if (i === 8 || i === 13 || i === 18 || i === 23) s += "-";
    else if (i === 14) s += "4";
    else if (i === 19) s += h[8 + Math.floor(Math.random() * 4)];
    else s += h[Math.floor(Math.random() * 16)];
  }
  return s;
}

function pick(arr) {
  return arr[Math.floor(Math.random() * arr.length)];
}

export function setup() {
  const res = http.get(`${BASE}/v1/demos`);
  if (res.status !== 200) throw new Error(`catalog: ${res.status}`);
  return { catalog: res.json() };
}

let token = null;

function session() {
  if (token) return token;
  const res = http.post(`${BASE}/v1/sessions`, JSON.stringify({ distinct_id: `loadtest-${exec.vu.idInTest}` }), {
    headers: { "content-type": "application/json" },
    tags: { name: "session" },
  });
  check(res, { "session created": (r) => r.status === 201 });
  token = res.status === 201 ? res.json("token") : null;
  return token;
}

function input(demo, catalog) {
  const example = Math.random() < EXAMPLE_SHARE;
  if (demo === "router") {
    const prompt = example ? pick(catalog.router.examples) : `${pick(questions)} [${uuid4().slice(0, 8)}]`;
    return { kind: example ? "example" : "custom", input: { prompt } };
  }
  if (demo === "retrieval") {
    // Stay under the service's length limit after adding the cache-busting suffix.
    const max = catalog.retrieval.max_chars - 6;
    const query = example ? pick(catalog.retrieval.examples) : `${pick(questions).slice(0, max)} ${uuid4().slice(0, 4)}`;
    return { kind: example ? "example" : "custom", input: { query } };
  }
  const q = catalog.quantize;
  if (example) return { kind: "example", input: pick(q.examples) };
  const gran = pick(["group", "group", "group", "channel", "tensor"]);
  return {
    kind: "custom",
    input: {
      matrix: pick(q.matrices).name,
      bits: pick(q.bits),
      granularity: gran,
      group_size: gran === "group" ? pick(q.group_sizes) : null,
      symmetric: Math.random() < 0.5,
    },
  };
}

export default function (data) {
  const t = session();
  if (!t) {
    sleep(1);
    return;
  }
  const r = Math.random();
  const demo = r < 0.4 ? "router" : r < 0.8 ? "retrieval" : "quantize";
  const { kind, input: inp } = input(demo, data.catalog);
  const res = http.post(
    `${BASE}/v1/demos/${demo}/runs`,
    JSON.stringify({ run_id: uuid4(), input_kind: kind, input: inp }),
    {
      headers: { "content-type": "application/json", authorization: `Bearer ${t}` },
      tags: { name: `run_${demo}` },
      timeout: "10s",
    },
  );
  const steady = Date.now() - exec.scenario.startTime > RAMP_S * 1000;
  if (steady) {
    runs.add(1, { demo });
    runLatency.add(res.timings.duration, { demo });
    runErrors.add(res.status !== 200, { demo });
    if (res.status === 503) shed.add(1, { demo });
    if (res.status === 429) limited.add(1, { demo });
    if (res.status === 200) {
      okLatency.add(res.timings.duration, { demo });
      cacheHits.add(res.json("cache_hit") === true, { demo });
    }
  }
  check(res, { "run ok": (x) => x.status === 200 });
  sleep(THINK_MIN + Math.random() * (THINK_MAX - THINK_MIN));
}

function metric(data, name) {
  const m = data.metrics[name];
  return m ? m.values : null;
}

export function handleSummary(data) {
  const out = {
    params: {
      sessions: SESSIONS,
      ramp_s: RAMP_S,
      hold_s: HOLD_S,
      think_s: [THINK_MIN, THINK_MAX],
      example_share: EXAMPLE_SHARE,
      slo_ms: SLO_MS,
      mix: { router: 0.4, retrieval: 0.4, quantize: 0.2 },
      api_url: BASE,
      label: __ENV.LABEL || "",
    },
    run_latency_ms: metric(data, "run_latency"),
    ok_latency_ms: metric(data, "ok_latency"),
    run_errors: metric(data, "run_errors"),
    runs: metric(data, "runs"),
    shed: metric(data, "runs_shed"),
    rate_limited: metric(data, "runs_rate_limited"),
    cache_hit: metric(data, "run_cache_hit"),
    thresholds_ok: Object.values(data.metrics).every((m) => !m.thresholds || Object.values(m.thresholds).every((t) => t.ok)),
    per_demo: {},
  };
  for (const demo of ["router", "retrieval", "quantize"]) {
    out.per_demo[demo] = metric(data, `ok_latency{demo:${demo}}`);
  }
  const files = { stdout: `${JSON.stringify({ ok: out.ok_latency_ms, errors: out.run_errors })}\n` };
  if (__ENV.OUT) files[__ENV.OUT] = JSON.stringify(out, null, 2);
  return files;
}
