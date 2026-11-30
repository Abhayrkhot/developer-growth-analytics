"use client";

import { useState } from "react";

import { prepareSession } from "@/lib/demoApi";

import { useDemoContext } from "./context";

import { RunStatus } from "./RunStatus";
import { useCatalog, useDemoRun } from "./useDemo";

interface Hit {
  doc_id: string;
  title: string;
  snippet: string;
  score: number;
  dense_rank: number | null;
  bm25_rank: number | null;
  found_by: "both" | "dense" | "bm25";
}

interface RetrievalResult {
  hits: Hit[];
  timing_ms: { dense: number; bm25: number };
}

export default function RetrievalDemo() {
  const catalog = useCatalog();
  const { state, run, interacted } = useDemoRun<RetrievalResult>("retrieval");
  const { placement } = useDemoContext();
  const [edited, setQuery] = useState<string | null>(null);
  const examples = catalog?.retrieval.examples ?? [];
  const query = edited ?? (placement === "header" ? (examples[0] ?? "") : "");
  const isExample = examples.includes(query);
  const result = state.status === "done" ? state.result.result : null;

  return (
    <div className="demo">
      <form
        className="demo-form"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          if (query.trim()) void run({ query }, isExample ? "example" : "custom");
        }}
      >
        <label htmlFor="retrieval-query">Question</label>
        <div className="input-row">
          <input
            id="retrieval-query"
            type="search"
            maxLength={catalog?.retrieval.max_chars ?? 300}
            value={query}
            placeholder="Ask a question about a Wikipedia topic"
            onFocus={prepareSession}
            onChange={(e) => {
              interacted("edit_input");
              setQuery(e.target.value);
            }}
          />
          <button type="submit" className="btn btn-primary" disabled={!query.trim() || state.status === "running"}>
            {placement === "header" && isExample ? "Run this example" : "Search"}
          </button>
        </div>
        {examples.length > 0 ? (
          <div className="chips" aria-label="Example questions">
            {examples.map((ex) => (
              <button
                key={ex}
                type="button"
                className="chip"
                onClick={() => {
                  setQuery(ex);
                  void run({ query: ex }, "example");
                }}
              >
                {ex}
              </button>
            ))}
          </div>
        ) : null}
      </form>

      <RunStatus state={state} />

      {result ? (
        <ol className="hits" aria-live="polite">
          {result.hits.map((h) => (
            <li key={h.doc_id} className="hit">
              <div className="hit-title">{h.title}</div>
              <p className="hit-snippet">{h.snippet}</p>
              <div className="meta-row">
                <span className="badge">{h.found_by === "both" ? "dense + BM25" : h.found_by === "dense" ? "dense only" : "BM25 only"}</span>
                {h.dense_rank ? <span>dense #{h.dense_rank}</span> : null}
                {h.bm25_rank ? <span>BM25 #{h.bm25_rank}</span> : null}
                <span>fused {h.score.toFixed(3)}</span>
              </div>
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}
