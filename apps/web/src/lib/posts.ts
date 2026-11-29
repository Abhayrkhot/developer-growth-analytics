import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { cache } from "react";

export { assertMeta, countWords, SLUG_RE, type DemoId, type Post, type PostMeta } from "./content";
import { assertMeta, countWords, SLUG_RE, type Post } from "./content";

const POSTS_DIR = path.join(process.cwd(), "content", "posts");

export const listSlugs = cache(async (): Promise<string[]> => {
  const files = await readdir(POSTS_DIR);
  const slugs = files.filter((f) => f.endsWith(".mdx")).map((f) => f.slice(0, -4));
  for (const slug of slugs) {
    if (!SLUG_RE.test(slug)) throw new Error(`content/posts/${slug}.mdx: file name is not a slug`);
  }
  return slugs.sort();
});

export const getPost = cache(async (slug: string): Promise<Post> => {
  const mod = (await import(`@content/posts/${slug}.mdx`)) as { meta?: unknown };
  const meta = assertMeta(slug, mod.meta);
  const words = countWords(await readFile(path.join(POSTS_DIR, `${slug}.mdx`), "utf8"));
  return { ...meta, slug, words, readingMinutes: Math.max(1, Math.round(words / 230)) };
});

export const getAllPosts = cache(async (): Promise<Post[]> => {
  const posts = await Promise.all((await listSlugs()).map((slug) => getPost(slug)));
  return posts.sort((a, b) => b.date.localeCompare(a.date) || a.slug.localeCompare(b.slug));
});

export function formatDate(date: string): string {
  return new Date(`${date}T00:00:00Z`).toLocaleDateString("en-US", {
    year: "numeric",
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  });
}
