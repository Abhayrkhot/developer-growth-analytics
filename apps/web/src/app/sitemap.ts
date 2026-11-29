import type { MetadataRoute } from "next";

import { getAllPosts } from "@/lib/posts";
import { absoluteUrl } from "@/lib/site";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const posts = await getAllPosts();
  const latest = posts[0]?.date;
  return [
    { url: absoluteUrl("/"), lastModified: latest },
    { url: absoluteUrl("/about") },
    ...posts.map((p) => ({ url: absoluteUrl(`/posts/${p.slug}`), lastModified: p.date })),
  ];
}
