import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

import { assertMeta, countWords } from "@/lib/content";

const dir = path.resolve(import.meta.dirname, "..", "content", "posts");
const posts = readdirSync(dir)
  .filter((f) => f.endsWith(".mdx"))
  .map((f) => ({ slug: f.slice(0, -4), source: readFileSync(path.join(dir, f), "utf8") }));

function readMeta(source: string): unknown {
  const m = source.match(/^export const meta = (\{[\s\S]*?\n\});?/m);
  if (!m) throw new Error("no meta export");
  return vm.runInNewContext(`(${m[1]})`);
}

describe.each(posts)("content/posts/$slug.mdx", ({ slug, source }) => {
  const meta = assertMeta(slug, readMeta(source));

  it("has no em or en dashes", () => {
    expect(source).not.toMatch(/[–—]/);
  });

  it("places its demo exactly once, and only the declared one", () => {
    const tags = [...source.matchAll(/<Demo id="([a-z]+)" \/>/g)].map((m) => m[1]);
    expect(tags).toEqual(meta.demo ? [meta.demo] : []);
  });

  it("uses only known components and no imports or h1 headings", () => {
    const prose = source.replace(/```[\s\S]*?```/g, "").replace(/`[^`\n]*`/g, "");
    expect(prose).not.toMatch(/^import /m);
    expect(prose).not.toMatch(/^# /m);
    const used = new Set([...prose.matchAll(/<([A-Z][A-Za-z]*)/g)].map((m) => m[1]));
    for (const name of used) expect(["Demo", "Note", "BarChart"]).toContain(name);
  });

  it("gives every table column a header", () => {
    const lines = source.split("\n");
    lines.forEach((line, i) => {
      if (/^\|[-:| ]+\|$/.test(line) && i > 0) {
        const header = lines[i - 1]!.split("|").slice(1, -1);
        expect(header.every((cell) => cell.trim() !== ""), `line ${i}: ${lines[i - 1]}`).toBe(true);
      }
    });
  });

  it("is a full article", () => {
    expect(countWords(source)).toBeGreaterThan(900);
  });
});

describe("assertMeta", () => {
  const good = { title: "T", summary: "S", date: "2026-11-20", repo: "a/b", tags: ["x"], demo: null };

  it("accepts valid metadata", () => {
    expect(assertMeta("s", good)).toEqual(good);
  });

  it.each([
    [{ ...good, date: "20-11-2026" }, "meta.date"],
    [{ ...good, repo: "nope" }, "meta.repo"],
    [{ ...good, tags: [] }, "meta.tags"],
    [{ ...good, demo: "chat" }, "meta.demo"],
    [{ ...good, title: "x".repeat(91) }, "longer than"],
    [undefined, "missing"],
  ])("rejects %j", (meta, message) => {
    expect(() => assertMeta("s", meta)).toThrow(message);
  });
});

describe("countWords", () => {
  it("ignores code, components and the meta export", () => {
    const src = 'export const meta = {\n  title: "a b c",\n};\n\nOne two three.\n\n```py\nx = 1\n```\n\n<Demo id="router" />\n';
    expect(countWords(src)).toBe(3);
  });
});
