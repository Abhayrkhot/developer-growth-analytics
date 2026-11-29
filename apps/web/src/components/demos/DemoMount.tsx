"use client";

import { useEffect, useRef, useState, type ComponentType } from "react";

import { track } from "@/lib/analytics";
import type { DemoId } from "@/lib/posts";

import { DemoContext } from "./context";
import type { Placement } from "./Demo";

const IMPRESSION_RATIO = 0.5;
const IMPRESSION_MS = 1000;

export interface DemoProps {
  slug: string;
  placement: Placement;
}

// Each demo is its own chunk, fetched only when its card approaches the viewport.
const LOADERS: Record<DemoId, () => Promise<{ default: ComponentType<DemoProps> }>> = {
  router: () => import("./RouterDemo"),
  retrieval: () => import("./RetrievalDemo"),
  quantize: () => import("./QuantizeDemo"),
};

export function DemoMount({ demo, slug, placement }: { demo: DemoId } & DemoProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [Loaded, setLoaded] = useState<ComponentType<DemoProps> | null>(null);
  const [failed, setFailed] = useState(false);

  // demo_impression: at least half of the card visible for one continuous second.
  useEffect(() => {
    const card = ref.current?.closest(".demo-card");
    if (!card) return;
    let timer: number | undefined;
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry && entry.intersectionRatio >= IMPRESSION_RATIO) {
          timer ??= window.setTimeout(() => {
            track("demo_impression", { slug, demo, placement });
            io.disconnect();
          }, IMPRESSION_MS);
        } else if (timer !== undefined) {
          window.clearTimeout(timer);
          timer = undefined;
        }
      },
      { threshold: [0, IMPRESSION_RATIO, 1] },
    );
    io.observe(card);
    return () => {
      io.disconnect();
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [demo, slug, placement]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let cancelled = false;
    const load = () =>
      LOADERS[demo]()
        .then((mod) => !cancelled && setLoaded(() => mod.default))
        .catch(() => !cancelled && setFailed(true));
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          io.disconnect();
          void load();
        }
      },
      { rootMargin: "400px 0px" },
    );
    io.observe(el);
    return () => {
      cancelled = true;
      io.disconnect();
    };
  }, [demo]);

  return (
    <div ref={ref}>
      {Loaded ? (
        <DemoContext.Provider value={{ demo, slug, placement }}>
          <Loaded slug={slug} placement={placement} />
        </DemoContext.Provider>
      ) : failed ? (
        <p className="demo-loading">The demo failed to load. Reload the page to try again.</p>
      ) : (
        <p className="demo-loading">Loading demo...</p>
      )}
    </div>
  );
}
