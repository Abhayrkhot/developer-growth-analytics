export * from "./generated";
export { assign, bucket } from "./assignment";

import { COMMON_SPEC, EVENT_SPEC, type EventName, type PropSpec } from "./generated";

/** Keys the collector (PostHog) adds itself. They are not part of the plan. */
const COLLECTOR_KEY = /^(\$.*|token|distinct_id|(utm|ft_utm)_[a-z_]+|gclid|fbclid|msclkid)$/;

export function isCollectorKey(key: string): boolean {
  return COLLECTOR_KEY.test(key);
}

export function isEventName(name: string): name is EventName {
  return Object.prototype.hasOwnProperty.call(EVENT_SPEC, name);
}

function checkValue(spec: PropSpec, value: unknown): string | null {
  switch (spec.type) {
    case "string": {
      if (typeof value !== "string") return "expected a string";
      if (spec.maxLength !== undefined && value.length > spec.maxLength)
        return `longer than ${spec.maxLength} characters`;
      if (spec.pattern !== undefined && !new RegExp(spec.pattern).test(value))
        return `does not match ${spec.pattern}`;
      return null;
    }
    case "number": {
      if (typeof value !== "number" || !Number.isFinite(value)) return "expected a finite number";
      if (spec.integer && !Number.isInteger(value)) return "expected an integer";
      if (spec.min !== undefined && value < spec.min) return `below minimum ${spec.min}`;
      if (spec.max !== undefined && value > spec.max) return `above maximum ${spec.max}`;
      return null;
    }
    case "boolean":
      return typeof value === "boolean" ? null : "expected a boolean";
    case "enum":
      return typeof value === "string" && spec.values.includes(value)
        ? null
        : `expected one of ${spec.values.join(", ")}`;
  }
}

/**
 * Check one event's properties against the tracking plan. Returns a list of problems,
 * empty when the payload is valid. Collector keys are ignored.
 */
export function validateEvent(event: string, props: Record<string, unknown>): string[] {
  if (!isEventName(event)) return [`unknown event "${event}"`];
  const own = EVENT_SPEC[event];
  const common = COMMON_SPEC[own.source];
  const errors: string[] = [];
  for (const key of Object.keys(props)) {
    if (!(key in own.properties) && !(key in common) && !isCollectorKey(key))
      errors.push(`${event}: unknown property "${key}"`);
  }
  for (const [where, specs] of [
    [event, own.properties],
    [`common.${own.source}`, common],
  ] as const) {
    for (const [key, spec] of Object.entries(specs)) {
      const value = props[key];
      if (value === undefined || value === null) {
        if (spec.required) errors.push(`${where}.${key}: required`);
        continue;
      }
      const problem = checkValue(spec, value);
      if (problem) errors.push(`${where}.${key}: ${problem}`);
    }
  }
  return errors;
}
