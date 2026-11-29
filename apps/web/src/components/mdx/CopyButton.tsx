"use client";

import { useState } from "react";

import { track } from "@/lib/analytics";

export function CopyButton() {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="copy-button"
      aria-label="Copy code"
      onClick={async (e) => {
        const block = e.currentTarget.closest(".code-block");
        const code = block?.querySelector("pre code");
        if (!block || !code) return;
        try {
          await navigator.clipboard.writeText((code as HTMLElement).innerText);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          return; // clipboard permission denied: nothing was copied
        }
        const article = block.closest<HTMLElement>("article[data-slug]");
        if (!article?.dataset.slug) return;
        const blocks = Array.from(article.querySelectorAll(".code-block"));
        const language = block.querySelector("pre")?.getAttribute("data-language") ?? "text";
        track("code_copied", {
          slug: article.dataset.slug,
          block_index: Math.max(0, blocks.indexOf(block)),
          language: language.slice(0, 20),
        });
      }}
    >
      {copied ? "Copied" : "Copy"}
    </button>
  );
}
