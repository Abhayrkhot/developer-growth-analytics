import type { Demo } from "@dga/events";

import { visitorId } from "./visitor";

export const DEMO_API_URL = (process.env.NEXT_PUBLIC_DEMO_API_URL ?? "http://localhost:26800").replace(/\/$/, "");

export type ErrorKind = "invalid_input" | "rate_limited" | "overloaded" | "timeout" | "internal" | "network" | "unauthorized";

export interface Timing {
  total_ms: number;
  queue_ms: number;
  compute_ms: number;
  batch_size: number;
}

export type RunResult<T> =
  | { ok: true; runId: string; result: T; cacheHit: boolean; timing: Timing; clientMs: number }
  | { ok: false; runId: string; error: ErrorKind; detail: string; retryAfterS: number | null };

interface StoredSession {
  token: string;
  expiresAt: number;
  visitor: string;
}

const SESSION_KEY = "dga_demo_session";
let pending: Promise<string> | null = null;

function readSession(visitor: string): string | null {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const s = JSON.parse(raw) as StoredSession;
    // Refresh a minute early so a token never expires mid-request.
    return s.visitor === visitor && s.expiresAt * 1000 > Date.now() + 60_000 ? s.token : null;
  } catch {
    return null;
  }
}

async function sessionToken(force = false): Promise<string> {
  const visitor = visitorId();
  if (!force) {
    const cached = readSession(visitor);
    if (cached) return cached;
  }
  pending ??= (async () => {
    try {
      const res = await fetch(`${DEMO_API_URL}/v1/sessions`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ distinct_id: visitor }),
      });
      if (!res.ok) throw new Error(`session ${res.status}`);
      const body = (await res.json()) as { token: string; expires_at: number };
      try {
        sessionStorage.setItem(SESSION_KEY, JSON.stringify({ token: body.token, expiresAt: body.expires_at, visitor }));
      } catch {
        /* storage unavailable: keep the token in memory only */
      }
      return body.token;
    } finally {
      pending = null;
    }
  })();
  return pending;
}

/** Create the session ahead of the first run, so the first click pays for one round trip. */
export function prepareSession(): void {
  void sessionToken().catch(() => undefined);
}

export async function runDemo<T>(
  demo: Demo,
  input: Record<string, unknown>,
  opts: { runId: string; inputKind: "example" | "custom"; phSessionId?: string | null },
): Promise<RunResult<T>> {
  const started = performance.now();
  const body = JSON.stringify({
    run_id: opts.runId,
    input_kind: opts.inputKind,
    input,
    ph_session_id: opts.phSessionId ?? null,
  });
  for (let attempt = 0; attempt < 2; attempt++) {
    let res: Response;
    try {
      const token = await sessionToken(attempt > 0);
      res = await fetch(`${DEMO_API_URL}/v1/demos/${demo}/runs`, {
        method: "POST",
        headers: { "content-type": "application/json", authorization: `Bearer ${token}` },
        body,
      });
    } catch {
      return { ok: false, runId: opts.runId, error: "network", detail: "Could not reach the demo service.", retryAfterS: null };
    }
    if (res.status === 401 && attempt === 0) continue; // expired or rotated secret: new session
    const payload = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (res.ok) {
      return {
        ok: true,
        runId: opts.runId,
        result: payload.result as T,
        cacheHit: Boolean(payload.cache_hit),
        timing: payload.timing as Timing,
        clientMs: performance.now() - started,
      };
    }
    const retry = res.headers.get("retry-after");
    return {
      ok: false,
      runId: opts.runId,
      error: (payload.error as ErrorKind) ?? "internal",
      detail: String(payload.detail ?? res.statusText),
      retryAfterS: retry ? Number(retry) : null,
    };
  }
  return { ok: false, runId: opts.runId, error: "unauthorized", detail: "Session expired.", retryAfterS: null };
}

export function errorMessage(r: Extract<RunResult<unknown>, { ok: false }>): string {
  switch (r.error) {
    case "overloaded":
      return `The demo service is busy right now. Try again in ${r.retryAfterS ?? 2} s.`;
    case "rate_limited":
      return `That was a lot of runs in a short time. Try again in ${r.retryAfterS ?? 5} s.`;
    case "invalid_input":
      return r.detail;
    case "timeout":
      return "The demo took too long. Try again.";
    case "network":
      return r.detail;
    default:
      return "Something went wrong on the demo service.";
  }
}
