import createMDX from "@next/mdx";
import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";
const siteUrl = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:26300";
// Must match the default in src/lib/demoApi.ts.
const demoApi = process.env.NEXT_PUBLIC_DEMO_API_URL ?? "http://localhost:26800";
const https = siteUrl.startsWith("https://");
const posthogHost = process.env.POSTHOG_INGEST_HOST ?? "https://us.i.posthog.com";
const posthogAssets = process.env.POSTHOG_ASSETS_HOST ?? "https://us-assets.i.posthog.com";

// Pages are statically generated, so a per-request nonce is not possible: Next's inline
// bootstrap scripts need 'unsafe-inline'. Everything else is locked down: scripts and
// connections only to this origin (analytics is proxied through /ingest) and the demo API.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  `connect-src 'self' ${new URL(demoApi).origin}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(https ? ["upgrade-insecure-requests"] : []),
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), interest-cohort=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ...(https
    ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" }]
    : []),
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@dga/events"],
  // PostHog ingestion through this origin. Required by the rewrites: PostHog's API paths end in
  // a slash, which Next would otherwise redirect away.
  skipTrailingSlashRedirect: true,
  async rewrites() {
    return [
      { source: "/ingest/static/:path*", destination: `${posthogAssets}/static/:path*` },
      { source: "/ingest/:path*", destination: `${posthogHost}/:path*` },
    ];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

// Plugins are referenced by name so Turbopack can serialize the MDX options.
const withMDX = createMDX({
  options: {
    remarkPlugins: ["remark-gfm"],
    rehypePlugins: [
      "rehype-slug",
      [
        "rehype-pretty-code",
        { theme: { light: "github-light-high-contrast", dark: "github-dark" }, keepBackground: false },
      ],
    ],
  },
});

export default withMDX(nextConfig);
