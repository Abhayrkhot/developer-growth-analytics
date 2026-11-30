"use client";

import { useState } from "react";

import { prepareSession } from "@/lib/demoApi";

import { useDemoContext } from "./context";

import { RunStatus } from "./RunStatus";
import { useCatalog, useDemoRun } from "./useDemo";

type Granularity = "group" | "channel" | "tensor";

interface QuantResult {
  matrix: string;
  shape: [number, number];
  bits: number;
  granularity: Granularity;
  group_size: number | null;
  symmetric: boolean;
  rel_error: number;
  sqnr_db: number;
  max_abs_error: number;
  bits_per_weight: number;
  size_bytes: number;
  fp16_bytes: number;
  error_hist: number[];
  error_range: [number, number];
  row_rel_error: { p50: number; p99: number };
}

interface Params {
  matrix: string;
  bits: number;
  granularity: Granularity;
  group_size: number | null;
  symmetric: boolean;
}

const GRANULARITY_LABEL: Record<string, string> = { channel: "Per channel", tensor: "Per tensor" };

function Histogram({ values, range }: { values: number[]; range: [number, number] }) {
  const max = Math.max(...values, 1e-9);
  const w = 100 / values.length;
  return (
    <figure className="hist">
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="Distribution of the quantization error">
        {values.map((v, i) => (
          <rect key={i} x={i * w + 0.1} width={w - 0.2} y={40 - (v / max) * 40} height={(v / max) * 40} />
        ))}
      </svg>
      <figcaption>
        <span>{range[0].toPrecision(2)}</span>
        <span>error (dequantized minus original)</span>
        <span>{range[1].toPrecision(2)}</span>
      </figcaption>
    </figure>
  );
}

export default function QuantizeDemo() {
  const catalog = useCatalog();
  const { state, run, interacted } = useDemoRun<QuantResult>("quantize");
  const { placement } = useDemoContext();
  const [chosen, setParams] = useState<Params | null>(null);
  const q = catalog?.quantize;
  // Until the reader changes something, show the first example's settings.
  const params: Params | null = chosen ?? (q?.examples[0] as Params | undefined) ?? null;

  const kindOf = (p: Params): "example" | "custom" =>
    q?.examples.some(
      (ex) =>
        ex.matrix === p.matrix &&
        ex.bits === p.bits &&
        ex.granularity === p.granularity &&
        ex.group_size === p.group_size &&
        ex.symmetric === p.symmetric,
    )
      ? "example"
      : "custom";

  const update = (patch: Partial<Params>) => {
    if (!params) return;
    interacted("change_param");
    const next = { ...params, ...patch };
    if (next.granularity !== "group") next.group_size = null;
    else next.group_size ??= 128;
    setParams(next);
    void run({ ...next }, kindOf(next));
  };

  const result = state.status === "done" ? state.result.result : null;
  const runLabel = placement === "header" && !chosen ? "Run this example" : "Quantize";
  if (!q || !params) return <p className="demo-loading">Loading the matrices...</p>;

  return (
    <div className="demo">
      <div className="demo-form quant-controls" onFocus={prepareSession}>
        <label htmlFor="quant-matrix">Matrix</label>
        <select id="quant-matrix" value={params.matrix} onChange={(e) => update({ matrix: e.target.value })}>
          {q.matrices.map((m) => (
            <option key={m.name} value={m.name}>
              {m.description} ({m.shape.join(" x ")})
            </option>
          ))}
        </select>
        <fieldset className="segmented">
          <legend>Bits</legend>
          {q.bits.map((b) => (
            <label key={b}>
              <input type="radio" name="quant-bits" checked={params.bits === b} onChange={() => update({ bits: b })} />
              <span>{b}</span>
            </label>
          ))}
        </fieldset>
        <fieldset className="segmented">
          <legend>Scale per</legend>
          {q.group_sizes.map((g) => (
            <label key={g}>
              <input
                type="radio"
                name="quant-gran"
                checked={params.granularity === "group" && params.group_size === g}
                onChange={() => update({ granularity: "group", group_size: g })}
              />
              <span>{g} weights</span>
            </label>
          ))}
          {(["channel", "tensor"] as const).map((g) => (
            <label key={g}>
              <input type="radio" name="quant-gran" checked={params.granularity === g} onChange={() => update({ granularity: g })} />
              <span>{GRANULARITY_LABEL[g]}</span>
            </label>
          ))}
        </fieldset>
        <label className="toggle">
          <input type="checkbox" checked={params.symmetric} onChange={(e) => update({ symmetric: e.target.checked })} />
          <span>Symmetric (no zero point)</span>
        </label>
        <div className="demo-actions">
          <button type="button" className="btn btn-primary" disabled={state.status === "running"} onClick={() => void run({ ...params }, kindOf(params))}>
            {runLabel}
          </button>
        </div>
      </div>

      <RunStatus state={state} />

      {result ? (
        <div className="demo-result" aria-live="polite">
          <dl className="stats">
            <div>
              <dt>Relative error</dt>
              <dd>{(result.rel_error * 100).toFixed(2)}%</dd>
            </div>
            <div>
              <dt>SQNR</dt>
              <dd>{result.sqnr_db.toFixed(1)} dB</dd>
            </div>
            <div>
              <dt>Bits per weight</dt>
              <dd>{result.bits_per_weight.toFixed(3)}</dd>
            </div>
            <div>
              <dt>Size vs FP16</dt>
              <dd>{((result.size_bytes / result.fp16_bytes) * 100).toFixed(1)}%</dd>
            </div>
          </dl>
          <Histogram values={result.error_hist} range={result.error_range} />
          <p className="muted small">
            Worst 1% of output rows: {(result.row_rel_error.p99 * 100).toFixed(2)}% relative error (median row{" "}
            {(result.row_rel_error.p50 * 100).toFixed(2)}%). Weights: {q.source.replace(/@([0-9a-f]{7})[0-9a-f]+/, "@$1")}.
          </p>
        </div>
      ) : null}
    </div>
  );
}
