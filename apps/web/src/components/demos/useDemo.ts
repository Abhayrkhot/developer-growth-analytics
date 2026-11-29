"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { Demo } from "@dga/events";

import { analyticsSessionId, track } from "@/lib/analytics";
import { DEMO_API_URL, runDemo, type RunResult } from "@/lib/demoApi";

import { useDemoContext, useInteracted } from "./context";

export type RunState<T> =
  | { status: "idle" }
  | { status: "running"; runId: string }
  | { status: "done"; result: Extract<RunResult<T>, { ok: true }> }
  | { status: "error"; result: Extract<RunResult<T>, { ok: false }> };

/** Runs a demo; a newer run supersedes an older one still in flight. */
export function useDemoRun<T>(demo: Demo) {
  const { slug } = useDemoContext();
  const interacted = useInteracted();
  const [state, setState] = useState<RunState<T>>({ status: "idle" });
  const latest = useRef<string | null>(null);
  const run = useCallback(
    async (input: Record<string, unknown>, inputKind: "example" | "custom") => {
      const runId = crypto.randomUUID();
      latest.current = runId;
      setState({ status: "running", runId });
      interacted(inputKind === "example" ? "choose_example" : "edit_input");
      // The same run_id is logged by the service, which is how client and server records join.
      track("demo_run_requested", { slug, demo, run_id: runId, input_kind: inputKind });
      const result = await runDemo<T>(demo, input, { runId, inputKind, phSessionId: analyticsSessionId() });
      if (latest.current !== runId) return result;
      setState(result.ok ? { status: "done", result } : { status: "error", result });
      return result;
    },
    [demo, slug, interacted],
  );
  return { state, run, interacted };
}

export interface Catalog {
  router: { examples: string[]; max_chars: number };
  retrieval: { examples: string[]; max_chars: number; docs: number };
  quantize: {
    source: string;
    matrices: { name: string; shape: number[]; description: string }[];
    bits: number[];
    group_sizes: number[];
    examples: { matrix: string; bits: number; granularity: string; group_size: number | null; symmetric: boolean }[];
  };
}

let catalogPromise: Promise<Catalog | null> | null = null;

export function loadCatalog(): Promise<Catalog | null> {
  catalogPromise ??= fetch(`${DEMO_API_URL}/v1/demos`)
    .then((r) => (r.ok ? (r.json() as Promise<Catalog>) : null))
    .catch(() => {
      catalogPromise = null; // allow a retry on the next mount
      return null;
    });
  return catalogPromise;
}

export function useCatalog(): Catalog | null | undefined {
  const [catalog, setCatalog] = useState<Catalog | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    void loadCatalog().then((c) => live && setCatalog(c));
    return () => {
      live = false;
    };
  }, []);
  return catalog;
}
