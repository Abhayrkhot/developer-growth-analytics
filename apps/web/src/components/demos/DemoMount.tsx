"use client";

import { useEffect, useRef, useState, type ComponentType } from "react";

import type { DemoId } from "@/lib/posts";

import type { Placement } from "./Demo";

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
        <Loaded slug={slug} placement={placement} />
      ) : failed ? (
        <p className="demo-loading">The demo failed to load. Reload the page to try again.</p>
      ) : (
        <p className="demo-loading">Loading demo...</p>
      )}
    </div>
  );
}
