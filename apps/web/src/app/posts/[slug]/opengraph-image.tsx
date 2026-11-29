import { ImageResponse } from "next/og";

import { getPost, listSlugs } from "@/lib/posts";
import { site } from "@/lib/site";

export const size = { width: 1200, height: 630 };
export const contentType = "image/png";
export const alt = "Article title card";

export async function generateStaticParams() {
  return (await listSlugs()).map((slug) => ({ slug }));
}

export default async function Image({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const post = await getPost(slug);
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "72px",
          background: "#0f1115",
          color: "#e6e8eb",
        }}
      >
        <div style={{ fontSize: 30, color: "#6cb1ff" }}>{site.name}</div>
        <div style={{ fontSize: 64, fontWeight: 700, lineHeight: 1.15 }}>{post.title}</div>
        <div style={{ fontSize: 28, color: "#9aa4af" }}>{post.repo}</div>
      </div>
    ),
    size,
  );
}
