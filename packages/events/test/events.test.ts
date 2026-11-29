import { describe, expect, expectTypeOf, it } from "vitest";

import {
  EVENT_SPEC,
  EXPERIMENTS,
  PLAN_VERSION,
  isCollectorKey,
  validateEvent,
  type ClientEventName,
  type EventName,
  type EventProps,
  type ServerEventName,
} from "../src/index";

const common = { schema_version: PLAN_VERSION, page_path: "/posts/learned-llm-router" };
const runId = "00000000-0000-4000-8000-000000000007";

describe("validateEvent", () => {
  it("accepts a valid client event with collector keys", () => {
    expect(
      validateEvent("demo_run_requested", {
        ...common,
        exp_onboarding_v1: "treatment",
        slug: "learned-llm-router",
        demo: "router",
        run_id: runId,
        input_kind: "example",
        $current_url: "https://example.test/",
        utm_source: "hn",
      }),
    ).toEqual([]);
  });

  it.each([
    ["unknown event", "nope", {}, 'unknown event "nope"'],
    ["missing property", "article_viewed", { ...common, slug: "a", has_demo: true }, "word_count: required"],
    ["bad enum", "demo_impression", { ...common, slug: "a", demo: "chat", placement: "header" }, "demo: expected one of"],
    ["bad pattern", "article_viewed", { ...common, slug: "Not A Slug", has_demo: true, word_count: 3 }, "does not match"],
    ["non-integer", "article_viewed", { ...common, slug: "a", has_demo: true, word_count: 1.5 }, "expected an integer"],
    ["unknown key", "article_viewed", { ...common, slug: "a", has_demo: true, word_count: 1, oops: 1 }, 'unknown property "oops"'],
    ["missing common", "article_viewed", { slug: "a", has_demo: true, word_count: 1 }, "common.client.page_path: required"],
    ["bad uuid", "demo_run_requested", { ...common, slug: "a", demo: "router", run_id: "x", input_kind: "custom" }, "run_id: does not match"],
  ])("rejects %s", (_label, event, props, needle) => {
    const errors = validateEvent(event, props as Record<string, unknown>);
    expect(errors.join("\n")).toContain(needle);
  });
});

describe("generated types", () => {
  it("has a spec entry for every event type and splits sources", () => {
    const names = Object.keys(EVENT_SPEC);
    expect(names).toHaveLength(12);
    expectTypeOf<keyof EventProps>().toEqualTypeOf<EventName>();
    expectTypeOf<ClientEventName | ServerEventName>().toEqualTypeOf<EventName>();
    expectTypeOf<EventProps["demo_impression"]["demo"]>().toEqualTypeOf<
      "router" | "retrieval" | "quantize"
    >();
    expect(EXPERIMENTS.onboarding_v1).toEqual(["control", "treatment"]);
  });

  it("recognises collector keys", () => {
    expect(isCollectorKey("$pathname")).toBe(true);
    expect(isCollectorKey("slug")).toBe(false);
  });
});
