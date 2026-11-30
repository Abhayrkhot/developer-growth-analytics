// Stand-in for the demo service during Lighthouse runs in CI, where the real service (and its
// 500 MB of model artifacts) is not available: serves the catalog the demo cards fetch on load,
// captured from the real service (test/fixtures/catalog.json).
import { readFileSync } from "node:fs";
import { createServer } from "node:http";

const port = Number(process.env.DEMO_API_STUB_PORT ?? 26800);
const catalog = readFileSync(new URL("../test/fixtures/catalog.json", import.meta.url));
createServer((req, res) => {
  res.setHeader("access-control-allow-origin", req.headers.origin ?? "*");
  res.setHeader("vary", "origin");
  if (req.method === "GET" && req.url === "/v1/demos") {
    res.writeHead(200, { "content-type": "application/json", "cache-control": "public, max-age=300" });
    res.end(catalog);
  } else {
    res.writeHead(404, { "content-type": "application/json" });
    res.end('{"error":"not_found"}');
  }
}).listen(port, "127.0.0.1", () => console.log(`demo api stub on ${port}`));
