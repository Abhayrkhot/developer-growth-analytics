"use client";

import { errorMessage } from "@/lib/demoApi";

import type { RunState } from "./useDemo";

export function RunStatus<T>({ state }: { state: RunState<T> }) {
  if (state.status === "running") return <p className="demo-status" role="status">Running...</p>;
  if (state.status === "error")
    return (
      <p className="demo-status demo-error" role="alert">
        {errorMessage(state.result)}
      </p>
    );
  if (state.status === "done") {
    const t = state.result.timing;
    return (
      <p className="demo-status" role="status">
        {state.result.cacheHit
          ? `Served from cache in ${Math.round(state.result.clientMs)} ms.`
          : `Server time ${t.total_ms.toFixed(0)} ms (queue ${t.queue_ms.toFixed(1)} ms, compute ${t.compute_ms.toFixed(1)} ms, batch of ${t.batch_size}); ${Math.round(state.result.clientMs)} ms round trip.`}
      </p>
    );
  }
  return null;
}
