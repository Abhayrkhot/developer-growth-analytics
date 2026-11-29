import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { assign, bucket, EXPERIMENT_CONFIG, type ExperimentKey } from "../src/index";

interface Case {
  experiment: ExperimentKey;
  unit: string;
  bucket: number;
  arm: string;
}

const cases = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "fixtures", "assignment.json"), "utf8"),
) as Case[];

describe("assignment matches the Python implementation", () => {
  it("reproduces every bucket and arm in the shared fixture", async () => {
    expect(cases.length).toBeGreaterThan(1000);
    for (const c of cases) {
      const salt = EXPERIMENT_CONFIG[c.experiment].salt;
      expect(await bucket(c.experiment, salt, c.unit)).toBe(c.bucket);
      expect(await assign(c.experiment, c.unit)).toBe(c.arm);
    }
  });

  it("splits roughly by weight", () => {
    const treatment = cases.filter((c) => c.arm === "treatment").length / cases.length;
    expect(treatment).toBeGreaterThan(0.45);
    expect(treatment).toBeLessThan(0.55);
  });
});
