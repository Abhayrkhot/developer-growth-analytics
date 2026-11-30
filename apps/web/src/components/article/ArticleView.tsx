import type { Metadata } from "next";
import type { MDXComponents } from "mdx/types";
import Link from "next/link";
import type { ComponentType } from "react";
import { preconnect } from "react-dom";

import type { Variant } from "@dga/events";

import { ArticleTracker } from "@/components/analytics/ArticleTracker";
import { ShareBar } from "@/components/analytics/ShareBar";
import { Demo } from "@/components/demos/Demo";
import { DEMO_API_URL } from "@/lib/demoApi";
import { formatDate, getAllPosts, getPost, type DemoId } from "@/lib/posts";
import { absoluteUrl, site } from "@/lib/site";

export type Arm = Variant<"onboarding_v1">;

export async function articleMetadata(slug: string): Promise<Metadata> {
  const post = await getPost(slug);
  const url = `/posts/${slug}`;
  return {
    title: post.title,
    description: post.summary,
    keywords: post.tags,
    // Variant pages point here too: one canonical page per article.
    alternates: { canonical: url },
    openGraph: {
      type: "article",
      url,
      title: post.title,
      description: post.summary,
      publishedTime: post.date,
      tags: post.tags,
    },
  };
}

function DemoPointer() {
  return (
    <p className="note demo-pointer">
      The live demo for this article is <a href="#demo">at the top of the page</a>.
    </p>
  );
}

/**
 * An article page. `arm` is the onboarding_v1 experiment arm the page was rendered for, or null
 * for the unassigned page (bots, direct links before assignment).
 *   control:   the demo sits where the article introduces it, with an empty input.
 *   treatment: the demo sits under the header, pre-filled with an example, one click to run.
 */
export async function ArticleView({ slug, arm }: { slug: string; arm: Arm | null }) {
  const post = await getPost(slug);
  const { default: Content } = (await import(`@content/posts/${slug}.mdx`)) as {
    default: ComponentType<{ components?: MDXComponents }>;
  };
  // Warm the connection to the demo service while the reader is still on the article text.
  if (post.demo) preconnect(DEMO_API_URL, { crossOrigin: "anonymous" });
  const others = (await getAllPosts()).filter((p) => p.slug !== slug).slice(0, 3);
  const repoUrl = `https://github.com/${post.repo}`;
  const headerDemo = arm === "treatment" && post.demo !== null;
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "TechArticle",
    headline: post.title,
    description: post.summary,
    datePublished: post.date,
    author: { "@type": "Person", name: site.name, url: site.github },
    url: absoluteUrl(`/posts/${slug}`),
    keywords: post.tags.join(", "),
    wordCount: post.words,
  };
  const components: MDXComponents = {
    Demo: ({ id }: { id: DemoId }) =>
      headerDemo ? <DemoPointer /> : <Demo id={id} slug={slug} placement="inline" />,
  };

  return (
    <article data-slug={slug} data-arm={arm ?? undefined}>
      <ArticleTracker slug={slug} hasDemo={post.demo !== null} words={post.words} arm={arm} />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <header className="post-header">
        <h1>{post.title}</h1>
        <p className="summary">{post.summary}</p>
        <div className="meta-row">
          <time dateTime={post.date}>{formatDate(post.date)}</time>
          <span>{post.readingMinutes} min read</span>
          <a href={repoUrl}>{post.repo}</a>
        </div>
      </header>
      {headerDemo && post.demo ? (
        <div id="demo">
          <Demo id={post.demo} slug={slug} placement="header" />
        </div>
      ) : null}
      <div className="prose">
        <Content components={components} />
      </div>
      <footer className="post-footer">
        <p>
          Code, data and the results behind every number: <a href={repoUrl}>{post.repo}</a>.
        </p>
        <ShareBar slug={slug} title={post.title} url={absoluteUrl(`/posts/${slug}`)} />
        {others.length > 0 ? (
          <>
            <h2 className="visually-hidden">More articles</h2>
            <ul>
              {others.map((p) => (
                <li key={p.slug}>
                  <Link href={`/posts/${p.slug}`}>{p.title}</Link>
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </footer>
    </article>
  );
}
