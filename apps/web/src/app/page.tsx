import Link from "next/link";

import { formatDate, getAllPosts } from "@/lib/posts";
import { site } from "@/lib/site";

const DEMO_LABEL = { router: "Live router", retrieval: "Live search", quantize: "Live quantizer" };

export default async function Home() {
  const posts = await getAllPosts();
  return (
    <>
      <section className="intro">
        <h1>Engineering notes</h1>
        <p>{site.description}</p>
      </section>
      <ol className="post-list" aria-label="Articles">
        {posts.map((post) => (
          <li key={post.slug} className="post-card">
            <h2>
              <Link href={`/posts/${post.slug}`}>{post.title}</Link>
            </h2>
            <p>{post.summary}</p>
            <div className="meta-row">
              <time dateTime={post.date}>{formatDate(post.date)}</time>
              <span>{post.readingMinutes} min read</span>
              {post.demo ? <span className="badge">{DEMO_LABEL[post.demo]}</span> : null}
            </div>
          </li>
        ))}
      </ol>
    </>
  );
}
