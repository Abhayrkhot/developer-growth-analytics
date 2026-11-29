import type { Demo } from "@dga/events";

export type DemoId = Demo;

export interface PostMeta {
  title: string;
  summary: string;
  date: string;
  repo: string;
  tags: string[];
  demo: DemoId | null;
}

export interface Post extends PostMeta {
  slug: string;
  words: number;
  readingMinutes: number;
}

export const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const DEMOS: readonly DemoId[] = ["router", "retrieval", "quantize"];

/** Fail the build on malformed article metadata instead of rendering a broken page. */
export function assertMeta(slug: string, meta: unknown): PostMeta {
  const fail = (msg: string): never => {
    throw new Error(`content/posts/${slug}.mdx: ${msg}`);
  };
  if (typeof meta !== "object" || meta === null) return fail("missing `export const meta`");
  const m = meta as Record<string, unknown>;
  const str = (key: string, max: number): string => {
    const v = m[key];
    if (typeof v !== "string" || v.trim() === "") return fail(`meta.${key} must be a string`);
    if (v.length > max) return fail(`meta.${key} is longer than ${max} characters`);
    return v;
  };
  const title = str("title", 90);
  const summary = str("summary", 200);
  const date = str("date", 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || Number.isNaN(Date.parse(date)))
    fail("meta.date must be YYYY-MM-DD");
  const repo = str("repo", 140);
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo)) fail("meta.repo must be owner/name");
  const tags = m.tags;
  if (!Array.isArray(tags) || tags.length === 0 || !tags.every((t) => typeof t === "string"))
    fail("meta.tags must be a non-empty string array");
  const demo = m.demo ?? null;
  if (demo !== null && !DEMOS.includes(demo as DemoId)) fail(`meta.demo must be one of ${DEMOS}`);
  return { title, summary, date, repo, tags: tags as string[], demo: demo as DemoId | null };
}

/** Words of prose: drops the meta export, code fences, JSX tags and Markdown syntax. */
export function countWords(source: string): number {
  const prose = source
    .replace(/^export const meta = \{[\s\S]*?\n\};?\s*$/m, " ")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/<[A-Z][\s\S]*?\/>/g, " ")
    .replace(/<\/?[A-Za-z][^>]*>/g, " ")
    .replace(/[#>*_`|[\]()-]/g, " ");
  return prose.split(/\s+/).filter((w) => /[A-Za-z0-9]/.test(w)).length;
}
