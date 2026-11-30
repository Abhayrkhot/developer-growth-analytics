import type { Metadata } from "next";

import { ArticleView, articleMetadata } from "@/components/article/ArticleView";
import { listSlugs } from "@/lib/posts";

export const dynamicParams = false;

export async function generateStaticParams() {
  return (await listSlugs()).map((slug) => ({ slug }));
}

export async function generateMetadata({ params }: PageProps<"/posts/[slug]">): Promise<Metadata> {
  return articleMetadata((await params).slug);
}

/** The unassigned article: served to bots and anyone the edge proxy did not assign. */
export default async function PostPage({ params }: PageProps<"/posts/[slug]">) {
  return <ArticleView slug={(await params).slug} arm={null} />;
}
