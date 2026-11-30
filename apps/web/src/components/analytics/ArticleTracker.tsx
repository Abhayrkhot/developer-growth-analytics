"use client";

import { useEffect } from "react";

import { track } from "@/lib/analytics";

const READ_DEPTH = 0.6;
const READ_ACTIVE_S = 30;
const IDLE_AFTER_S = 30;

type Placement = "article_header" | "article_body" | "demo_result" | "footer";

function repoFromHref(href: string): string | null {
  const m = href.match(/^https:\/\/github\.com\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)/);
  return m?.[1] ? m[1].replace(/\.git$/, "") : null;
}

/**
 * Article-level events: article_viewed (and experiment_exposed) on mount; article_read once the reader has scrolled
 * through 60% of the article with 30 s of active time (tab visible, input in the last 30 s);
 * repo_clicked for links to GitHub repositories anywhere on the page.
 */
export function ArticleTracker({
  slug,
  hasDemo,
  words,
  arm,
}: {
  slug: string;
  hasDemo: boolean;
  words: number;
  arm: "control" | "treatment" | null;
}) {
  useEffect(() => {
    track("article_viewed", { slug, has_demo: hasDemo, word_count: words });
    // Exposure: the demo's placement depends on the arm, so rendering an article with a demo
    // in either arm is an exposure. The analysis starts each visitor at their first one.
    if (hasDemo && arm) track("experiment_exposed", { experiment: "onboarding_v1", variant: arm, slug });

    const article = document.querySelector<HTMLElement>("article");
    let maxDepth = 0;
    let activeS = 0;
    let lastInput = performance.now();
    let read = false;

    const depth = () => {
      if (!article) return 0;
      const rect = article.getBoundingClientRect();
      const seen = window.innerHeight - rect.top;
      return Math.min(1, Math.max(0, seen / Math.max(rect.height, 1)));
    };
    const maybeRead = () => {
      if (read || maxDepth < READ_DEPTH || activeS < READ_ACTIVE_S) return;
      read = true;
      track("article_read", { slug, depth_pct: Math.round(maxDepth * 100), active_seconds: Math.round(activeS) });
    };
    const onScroll = () => {
      lastInput = performance.now();
      maxDepth = Math.max(maxDepth, depth());
      maybeRead();
    };
    const onInput = () => {
      lastInput = performance.now();
    };
    const tick = window.setInterval(() => {
      if (document.visibilityState === "visible" && performance.now() - lastInput < IDLE_AFTER_S * 1000) {
        activeS += 1;
        maybeRead();
      }
    }, 1000);
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a");
      const repo = a ? repoFromHref(a.href) : null;
      if (!a || !repo) return;
      const placement: Placement = a.closest(".demo-card")
        ? "demo_result"
        : a.closest(".post-header")
          ? "article_header"
          : a.closest(".post-footer, .site-footer")
            ? "footer"
            : "article_body";
      track("repo_clicked", { slug, repo, placement });
    };

    maxDepth = depth();
    window.addEventListener("scroll", onScroll, { passive: true });
    for (const ev of ["pointerdown", "keydown", "mousemove", "touchstart"] as const)
      window.addEventListener(ev, onInput, { passive: true });
    document.addEventListener("click", onClick, { capture: true });
    return () => {
      window.clearInterval(tick);
      window.removeEventListener("scroll", onScroll);
      for (const ev of ["pointerdown", "keydown", "mousemove", "touchstart"] as const) window.removeEventListener(ev, onInput);
      document.removeEventListener("click", onClick, { capture: true });
    };
  }, [slug, hasDemo, words, arm]);
  return null;
}
