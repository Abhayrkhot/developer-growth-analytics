import type { CSSProperties } from "react";

import type { DemoId } from "@/lib/posts";

import { DemoMount } from "./DemoMount";
import { DEMO_INFO } from "./registry";

export type Placement = "header" | "inline";

export function Demo({ id, slug, placement = "inline" }: { id: DemoId; slug: string; placement?: Placement }) {
  const info = DEMO_INFO[id];
  const titleId = `demo-${id}-${placement}`;
  return (
    <section
      className="demo-card"
      aria-labelledby={titleId}
      data-demo={id}
      style={{ "--demo-min-height": info.minHeight } as CSSProperties}
    >
      <header>
        {/* Under the article title the card is a section of its own; inside the article it sits under an h2. */}
        {placement === "header" ? <h2 id={titleId}>{info.title}</h2> : <h3 id={titleId}>{info.title}</h3>}
        <p>{info.blurb}</p>
      </header>
      <div className="demo-body">
        <DemoMount demo={id} slug={slug} placement={placement} />
      </div>
    </section>
  );
}
