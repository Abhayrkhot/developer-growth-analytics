"use client";

import { createContext, useCallback, useContext, useRef } from "react";

import type { Demo } from "@dga/events";

import { track } from "@/lib/analytics";

import type { Placement } from "./Demo";

export interface DemoContextValue {
  demo: Demo;
  slug: string;
  placement: Placement;
}

export const DemoContext = createContext<DemoContextValue | null>(null);

export function useDemoContext(): DemoContextValue {
  const ctx = useContext(DemoContext);
  if (!ctx) throw new Error("demo components must render inside DemoMount");
  return ctx;
}

type Action = "edit_input" | "choose_example" | "change_param";

/** Returns a callback that records demo_interacted the first time the reader uses a control. */
export function useInteracted(): (action: Action) => void {
  const { demo, slug } = useDemoContext();
  const done = useRef(false);
  return useCallback(
    (action: Action) => {
      if (done.current) return;
      done.current = true;
      track("demo_interacted", { slug, demo, action });
    },
    [demo, slug],
  );
}
