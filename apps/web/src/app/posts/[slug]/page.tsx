import type { Metadata } from "next";
import type { MDXComponents } from "mdx/types";
import Link from "next/link";
import type { ComponentType } from "react";
import { preconnect } from "react-dom";

import { ArticleTracker } from "@/components/analytics/ArticleTracker";
import { ShareBar } from "@/components/analytics/ShareBar";
import { Demo } from "@/components/demos/Demo";
import { DEMO_API_URL } from "@/lib/demoApi";
import { formatDate, getAllPosts, getPost, listSlugs, type DemoId } from "@/lib/posts";
import { absoluteUrl, site } from "@/lib/site";

export const dynamicParams = false;

export async function generateStaticParams() {
  return (await listSlugs()).map((slug) => ({ slug }));
}

export async function generateMetadata({ params }: PageProps<"/posts/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const post = await getPost(slug);
  const url = `/posts/${slug}`;
  return {
    title: post.title,
    description: post.summary,
    keywords: post.tags,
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

export default async function PostPage({ params }: PageProps<"/posts/[slug]">) {
  const { slug } = await params;
  const post = await getPost(slug);
  const { default: Content } = (await import(`@content/posts/${slug}.mdx`)) as {
    default: ComponentType<{ components?: MDXComponents }>;
  };
  // Warm the connection to the demo service while the reader is still on the article text.
  if (post.demo) preconnect(DEMO_API_URL, { crossOrigin: "anonymous" });
  const others = (await getAllPosts()).filter((p) => p.slug !== slug).slice(0, 3);
  const repoUrl = `https://github.com/${post.repo}`;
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
    Demo: ({ id }: { id: DemoId }) => <Demo id={id} slug={slug} placement="inline" />,
  };

  return (
    <article data-slug={slug}>
      <ArticleTracker slug={slug} hasDemo={post.demo !== null} words={post.words} />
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
