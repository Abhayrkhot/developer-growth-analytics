"use client";

import { useState } from "react";

import { prepareSession } from "@/lib/demoApi";

import { useDemoContext } from "./context";

import { RunStatus } from "./RunStatus";
import { useCatalog, useDemoRun } from "./useDemo";

type Preset = "best" | "balanced" | "economy" | "cheapest";

interface RouterResult {
  models: { id: string; name: string; quality: number; cost_usd: number }[];
  reference_model: string;
  choices: Record<Preset, { lambda: number; model: string; cost_vs_reference: number }>;
}

const PRESETS: { id: Preset; label: string; hint: string }[] = [
  { id: "best", label: "Best answer", hint: "lambda 0: highest predicted quality at any price" },
  { id: "balanced", label: "95% of GPT-4", hint: "lambda 31.6: calibrated to 95% of GPT-4 Turbo's quality" },
  { id: "economy", label: "Economy", hint: "lambda 300: the gateway's default" },
  { id: "cheapest", label: "Cheapest", hint: "a very large lambda: cost dominates" },
];

function pct(x: number): string {
  return `${(x * 100).toFixed(x < 0.1 ? 1 : 0)}%`;
}

export default function RouterDemo() {
  const catalog = useCatalog();
  const { state, run, interacted } = useDemoRun<RouterResult>("router");
  const { placement } = useDemoContext();
  const [edited, setPrompt] = useState<string | null>(null);
  const [preset, setPreset] = useState<Preset>("balanced");
  const examples = catalog?.router.examples ?? [];
  // Treatment (demo under the header) starts pre-filled with the first example.
  const prefill = placement === "header" ? (examples[0] ?? "") : "";
  const prompt = edited ?? prefill;
  const isExample = examples.includes(prompt);
  const result = state.status === "done" ? state.result.result : null;
  const choice = result?.choices[preset];
  const ranked = result ? [...result.models].sort((a, b) => b.quality - a.quality) : [];

  return (
    <div className="demo">
      <form
        className="demo-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (prompt.trim()) void run({ prompt }, isExample ? "example" : "custom");
        }}
      >
        <label htmlFor="router-prompt">Prompt</label>
        <textarea
          id="router-prompt"
          rows={3}
          maxLength={catalog?.router.max_chars ?? 2000}
          value={prompt}
          placeholder="Ask anything a user might send to an LLM"
          onFocus={prepareSession}
          onChange={(e) => {
            interacted("edit_input");
            setPrompt(e.target.value);
          }}
        />
        {examples.length > 0 ? (
          <div className="chips" aria-label="Example prompts">
            {examples.map((ex) => (
              <button
                key={ex}
                type="button"
                className="chip"
                onClick={() => {
                  setPrompt(ex);
                  void run({ prompt: ex }, "example");
                }}
              >
                {ex.length > 48 ? `${ex.slice(0, 46)}...` : ex}
              </button>
            ))}
          </div>
        ) : null}
        <div className="demo-actions">
          <button type="submit" className="btn btn-primary" disabled={!prompt.trim() || state.status === "running"}>
            {placement === "header" && isExample ? "Run this example" : "Route it"}
          </button>
        </div>
      </form>

      <fieldset className="segmented">
        <legend>Operating point</legend>
        {PRESETS.map((p) => (
          <label key={p.id} title={p.hint}>
            <input type="radio" name="router-preset" value={p.id} checked={preset === p.id} onChange={() => {
                interacted("change_param");
                setPreset(p.id);
              }}
            />
            <span>{p.label}</span>
          </label>
        ))}
      </fieldset>

      <RunStatus state={state} />

      {result && choice ? (
        <div className="demo-result" aria-live="polite">
          <p className="demo-headline">
            Routed to <strong>{result.models.find((m) => m.id === choice.model)?.name}</strong> at{" "}
            <strong>{pct(choice.cost_vs_reference)}</strong> of GPT-4 Turbo&apos;s cost for this prompt.
          </p>
          <table className="demo-table">
            <caption className="visually-hidden">Predicted quality and cost per model</caption>
            <thead>
              <tr>
                <th scope="col">Model</th>
                <th scope="col">Predicted quality</th>
                <th scope="col">Cost per call</th>
              </tr>
            </thead>
            <tbody>
              {ranked.map((m) => (
                <tr key={m.id} data-chosen={m.id === choice.model ? "true" : undefined}>
                  <th scope="row">{m.name}</th>
                  <td>
                    <span className="meter" aria-hidden="true">
                      <span style={{ width: `${Math.round(m.quality * 100)}%` }} />
                    </span>
                    {m.quality.toFixed(2)}
                  </td>
                  <td>${m.cost_usd.toPrecision(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
