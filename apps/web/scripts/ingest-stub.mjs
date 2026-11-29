// Stand-in for PostHog's ingestion API during Lighthouse runs: accepts every batch with the
// response PostHog sends, so the page is measured with analytics loading and sending.
import { createServer } from "node:http";

const port = Number(process.env.INGEST_STUB_PORT ?? 26899);
let events = 0;
createServer((req, res) => {
  let body = "";
  req.on("data", (chunk) => (body += chunk));
  req.on("end", () => {
    events += 1;
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ status: 1 }));
  });
}).listen(port, "127.0.0.1", () => console.log(`ingest stub on ${port}`));
process.on("SIGTERM", () => {
  console.log(`ingest stub received ${events} requests`);
  process.exit(0);
});
