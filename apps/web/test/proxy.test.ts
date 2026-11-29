import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { BOT_UA, firstTouch, proxy, referrerDomain } from "@/proxy";

const CHROME = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36";

function request(url: string, headers: Record<string, string> = {}): NextRequest {
  return new NextRequest(url, { headers: { "user-agent": CHROME, ...headers } });
}

function setCookies(res: Response): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of res.headers.getSetCookie()) {
    const [pair] = line.split(";");
    const i = pair!.indexOf("=");
    out[pair!.slice(0, i)] = decodeURIComponent(pair!.slice(i + 1));
  }
  return out;
}

describe("first touch", () => {
  it("reads utm tags, the external referrer and the landing path", () => {
    const ft = firstTouch(
      new URL("https://site.test/posts/a?utm_source=hn&utm_medium=social&utm_campaign=launch"),
      "https://www.news.ycombinator.com/item?id=1",
      "site.test",
    );
    expect(ft).toEqual({ s: "hn", m: "social", c: "launch", r: "news.ycombinator.com", l: "/posts/a" });
  });

  it("ignores internal and malformed referrers", () => {
    expect(referrerDomain("https://www.site.test/x", "site.test")).toBeUndefined();
    expect(referrerDomain("not a url", "site.test")).toBeUndefined();
    expect(referrerDomain(null, "site.test")).toBeUndefined();
  });
});

describe("proxy", () => {
  it("sets the visitor id and first touch once", () => {
    const res = proxy(request("https://site.test/posts/a?utm_source=hn", { referer: "https://reddit.com/r/x" }));
    const cookies = setCookies(res);
    expect(cookies.dga_uid).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(cookies.dga_ft!)).toEqual({ s: "hn", r: "reddit.com", l: "/posts/a" });
    expect(res.headers.getSetCookie().join(";")).toContain("Secure");

    const again = proxy(request("https://site.test/", { cookie: "dga_uid=abc; dga_ft=%7B%7D" }));
    expect(again.headers.getSetCookie()).toEqual([]);
  });

  it("leaves bots alone", () => {
    for (const ua of ["Googlebot/2.1", "Mozilla/5.0 (compatible; Chrome-Lighthouse)", "curl/8.5.0", "Slackbot-LinkExpanding 1.0"]) {
      expect(BOT_UA.test(ua), ua).toBe(true);
      expect(proxy(request("https://site.test/", { "user-agent": ua })).headers.getSetCookie()).toEqual([]);
    }
    expect(BOT_UA.test(CHROME)).toBe(false);
  });
});
