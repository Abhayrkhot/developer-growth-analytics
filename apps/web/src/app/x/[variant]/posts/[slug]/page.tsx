import type { Metadata } from "next";

import { EXPERIMENTS } from "@dga/events";

import { ArticleView, articleMetadata, type Arm } from "@/components/article/ArticleView";
import { listSlugs } from "@/lib/posts";

// Experiment variants of every article, prerendered at build time. The edge proxy rewrites
// /posts/<slug> here for assigned visitors; the URL in the browser does not change.
export const dynamicParams = false;

export async function generateStaticParams() {
  const slugs = await listSlugs();
  return EXPERIMENTS.onboarding_v1.flatMap((variant) => slugs.map((slug) => ({ variant, slug })));
}

export async function generateMetadata({ params }: PageProps<"/x/[variant]/posts/[slug]">): Promise<Metadata> {
  return articleMetadata((await params).slug);
}

export default async function VariantPage({ params }: PageProps<"/x/[variant]/posts/[slug]">) {
  const { variant, slug } = await params;
  return <ArticleView slug={slug} arm={variant as Arm} />;
}
