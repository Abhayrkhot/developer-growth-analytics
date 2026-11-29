"use client";

import { useState } from "react";

export function CopyButton() {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="copy-button"
      aria-label="Copy code"
      onClick={async (e) => {
        const code = e.currentTarget.parentElement?.querySelector("pre code");
        if (!code) return;
        try {
          await navigator.clipboard.writeText((code as HTMLElement).innerText);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          /* clipboard permission denied: leave the button as is */
        }
      }}
    >
      {copied ? "Copied" : "Copy"}
    </button>
  );
}
