"use client";

import { useState } from "react";

import { track } from "@/lib/analytics";

type Channel = "copy_link" | "x" | "linkedin" | "hacker_news" | "reddit";

export function ShareBar({ slug, title, url }: { slug: string; title: string; url: string }) {
  const [copied, setCopied] = useState(false);
  const u = encodeURIComponent(url);
  const t = encodeURIComponent(title);
  const links: { channel: Channel; label: string; href: string }[] = [
    { channel: "hacker_news", label: "Hacker News", href: `https://news.ycombinator.com/submitlink?u=${u}&t=${t}` },
    { channel: "reddit", label: "Reddit", href: `https://www.reddit.com/submit?url=${u}&title=${t}` },
    { channel: "linkedin", label: "LinkedIn", href: `https://www.linkedin.com/sharing/share-offsite/?url=${u}` },
    { channel: "x", label: "X", href: `https://x.com/intent/post?url=${u}&text=${t}` },
  ];
  return (
    <div className="share-bar" aria-label="Share this article">
      <span className="muted">Share:</span>
      <button
        type="button"
        className="chip"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(url);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          } catch {
            /* clipboard denied */
          }
          track("article_shared", { slug, channel: "copy_link" });
        }}
      >
        {copied ? "Link copied" : "Copy link"}
      </button>
      {links.map((l) => (
        <a
          key={l.channel}
          className="chip"
          href={l.href}
          target="_blank"
          rel="noopener noreferrer"
          onClick={() => track("article_shared", { slug, channel: l.channel })}
        >
          {l.label}
        </a>
      ))}
    </div>
  );
}
