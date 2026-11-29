/**
 * Typed product analytics for the site.
 *
 * `track()` only accepts events and properties from the tracking plan (generated types), adds
 * the common properties every client event carries, and validates the payload against the plan
 * in development. Events queue until the PostHog client loads, which happens when the browser is
 * idle, so analytics never competes with the page for the main thread. Ingestion goes through
 * /ingest on this origin (see next.config.ts), which content blockers keyed on PostHog's domain
 * do not match.
 */
import {
  PLAN_VERSION,
  validateEvent,
  type ClientEventName,
  type CommonClientProps,
  type EventProps,
  type Variant,
} from "@dga/events";

import { visitorId } from "./visitor";

type PostHogLite = import("posthog-js-lite").PostHog;
type Properties = NonNullable<Parameters<PostHogLite["capture"]>[1]>;

export interface RecordedEvent {
  event: string;
  props: Record<string, unknown>;
}

declare global {
  interface Window {
    __dgaEvents?: RecordedEvent[];
  }
}

const KEY = process.env.NEXT_PUBLIC_POSTHOG_KEY;
const DEBUG = process.env.NEXT_PUBLIC_ANALYTICS_DEBUG === "1";
const VALIDATE = process.env.NODE_ENV !== "production" || DEBUG;

let client: PostHogLite | null = null;
let loading: Promise<void> | null = null;
const queue: Array<[string, Record<string, unknown>]> = [];

function cookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const hit = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return hit ? decodeURIComponent(hit.slice(name.length + 1)) : null;
}

/** First touch, written once per visitor by the edge proxy: {s, m, c, r, l}. */
function firstTouch(): Partial<CommonClientProps> {
  const raw = cookie("dga_ft");
  if (!raw) return {};
  try {
    const ft = JSON.parse(raw) as Record<string, string | undefined>;
    const out: Partial<CommonClientProps> = {};
    if (ft.s) out.ft_source = ft.s.slice(0, 100);
    if (ft.m) out.ft_medium = ft.m.slice(0, 100);
    if (ft.c) out.ft_campaign = ft.c.slice(0, 100);
    if (ft.r) out.ft_referrer_domain = ft.r.slice(0, 253);
    if (ft.l) out.ft_landing_path = ft.l.slice(0, 200);
    return out;
  } catch {
    return {};
  }
}

/** The visitor's experiment arms, written by the edge proxy as `key=variant` pairs. */
export function experimentArm(key: "onboarding_v1"): Variant<"onboarding_v1"> | null {
  const raw = cookie("dga_exp");
  if (!raw) return null;
  for (const pair of raw.split(",")) {
    const [k, v] = pair.split("=");
    if (k === key && (v === "control" || v === "treatment")) return v;
  }
  return null;
}

function commonProps(): CommonClientProps {
  const arm = experimentArm("onboarding_v1");
  return {
    schema_version: PLAN_VERSION,
    page_path: location.pathname.slice(0, 200),
    ...firstTouch(),
    ...(arm ? { exp_onboarding_v1: arm } : {}),
  };
}

function send(event: string, props: Record<string, unknown>): void {
  if (client) client.capture(event, props as Properties);
  else queue.push([event, props]);
}

export function track<E extends ClientEventName>(event: E, props: EventProps[E]): void {
  if (typeof window === "undefined") return;
  const payload = { ...commonProps(), ...props } as Record<string, unknown>;
  if (VALIDATE) {
    const problems = validateEvent(event, payload);
    if (problems.length) console.error(`[analytics] ${event} violates the tracking plan`, problems);
  }
  if (DEBUG) (window.__dgaEvents ??= []).push({ event, props: payload });
  if (KEY) send(event, payload);
}

/** A collector event that is not part of the plan ($pageview). */
export function trackPageview(): void {
  if (typeof window === "undefined") return;
  if (DEBUG) (window.__dgaEvents ??= []).push({ event: "$pageview", props: { page_path: location.pathname } });
  if (KEY) send("$pageview", { $current_url: location.href, $pathname: location.pathname, ...commonProps() });
}

/** The PostHog session id, so server events from the demo service join the same session. */
export function analyticsSessionId(): string | null {
  return client ? client.getSessionId() : null;
}

/** Load the PostHog client once the page is idle. Safe to call more than once. */
export function startAnalytics(): void {
  if (!KEY || loading || typeof window === "undefined") return;
  loading = new Promise<void>((resolve) => {
    const load = () =>
      import("posthog-js-lite")
        .then(({ PostHog }) => {
          client = new PostHog(KEY, {
            host: `${location.origin}/ingest`,
            persistence: "localStorage",
            autocapture: false,
            captureHistoryEvents: false,
            preloadFeatureFlags: false,
            disableRemoteConfig: true,
            disableSurveys: true,
            disableGeoip: true,
            flushAt: 10,
            flushInterval: 5000,
            bootstrap: { distinctId: visitorId() },
          });
          for (const [event, props] of queue.splice(0)) client.capture(event, props as Properties);
        })
        .catch(() => {
          /* analytics failing to load must never affect the page */
        })
        .finally(resolve);
    if ("requestIdleCallback" in window) window.requestIdleCallback(() => void load(), { timeout: 4000 });
    else setTimeout(() => void load(), 2000);
  });
}
