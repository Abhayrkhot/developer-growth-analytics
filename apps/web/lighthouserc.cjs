// Lighthouse CI: every page type, mobile preset (Moto G Power class device, simulated slow 4G,
// 4x CPU slowdown), 5 runs per URL, production build. The budgets fail the build.
const fs = require("node:fs");
const path = require("node:path");

const port = process.env.LHCI_PORT || "26310";
const base = `http://localhost:${port}`;
const slugs = fs
  .readdirSync(path.join(__dirname, "content", "posts"))
  .filter((f) => f.endsWith(".mdx"))
  .map((f) => f.slice(0, -4))
  .sort();

// Articles are measured at their prerendered experiment variants: Lighthouse 13 sends a plain
// mobile Chrome user agent, so at /posts/<slug> the edge proxy would assign it a random arm on
// every run. Control for every article; treatment (demo above the fold, loading during the page
// load) for every article that has a demo.
const demoSlugs = slugs.filter((s) =>
  /\n\s*demo:\s*"[a-z]+"/.test(fs.readFileSync(path.join(__dirname, "content", "posts", `${s}.mdx`), "utf8")),
);

const budget = (minScore) => ["error", { minScore, aggregationMethod: "median-run" }];

module.exports = {
  ci: {
    collect: {
      // Production build with analytics enabled against a local stub endpoint.
      startServerCommand: `bash scripts/lighthouse-server.sh`,
      startServerReadyPattern: "Ready",
      url: [
        `${base}/`,
        `${base}/about`,
        ...slugs.map((s) => `${base}/x/control/posts/${s}`),
        ...demoSlugs.map((s) => `${base}/x/treatment/posts/${s}`),
      ],
      numberOfRuns: Number(process.env.LHCI_RUNS || 5),
      settings: {
        chromeFlags: "--headless=new --no-sandbox --disable-dev-shm-usage",
        ...(process.env.LHCI_PRESET === "desktop" ? { preset: "desktop" } : {}),
      },
    },
    assert: {
      assertions: {
        "categories:performance": budget(0.95),
        "categories:accessibility": budget(0.95),
        "categories:best-practices": budget(0.95),
        "categories:seo": budget(0.95),
      },
    },
    upload: {
      target: "filesystem",
      outputDir: process.env.LHCI_OUT || ".lighthouseci/reports",
    },
  },
};
