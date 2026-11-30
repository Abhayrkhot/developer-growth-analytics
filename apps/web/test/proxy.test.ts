import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { assign } from "@dga/events";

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

function rewrittenTo(res: Response): string | null {
  const target = res.headers.get("x-middleware-rewrite");
  return target ? new URL(target).pathname : null;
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
  it("sets the visitor id and first touch once", async () => {
    const res = await proxy(request("https://site.test/?utm_source=hn", { referer: "https://reddit.com/r/x" }));
    const cookies = setCookies(res);
    expect(cookies.dga_uid).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(cookies.dga_ft!)).toEqual({ s: "hn", r: "reddit.com", l: "/" });
    expect(res.headers.getSetCookie().join(";")).toContain("Secure");
    expect(rewrittenTo(res)).toBeNull(); // not an article: no experiment

    const again = await proxy(request("https://site.test/", { cookie: "dga_uid=abc; dga_ft=%7B%7D" }));
    expect(again.headers.getSetCookie()).toEqual([]);
  });

  it("assigns an article request to the visitor's arm and rewrites to that variant", async () => {
    for (const uid of ["visitor-1", "visitor-2", "visitor-3", "visitor-4", "visitor-5", "visitor-6"]) {
      const arm = await assign("onboarding_v1", uid);
      const res = await proxy(request("https://site.test/posts/learned-llm-router", { cookie: `dga_uid=${uid}; dga_ft=%7B%7D` }));
      expect(rewrittenTo(res)).toBe(`/x/${arm}/posts/learned-llm-router`);
      expect(setCookies(res).dga_exp).toBe(`onboarding_v1=${arm}`);
      // Same visitor, same arm, no cookie churn once dga_exp is set.
      const again = await proxy(
        request("https://site.test/posts/learned-llm-router", { cookie: `dga_uid=${uid}; dga_ft=%7B%7D; dga_exp=onboarding_v1=${arm}` }),
      );
      expect(rewrittenTo(again)).toBe(`/x/${arm}/posts/learned-llm-router`);
      expect(again.headers.getSetCookie()).toEqual([]);
    }
  });

  it("assigns a first-time visitor from the id it just issued", async () => {
    const res = await proxy(request("https://site.test/posts/learned-llm-router"));
    const { dga_uid, dga_exp } = setCookies(res);
    const arm = await assign("onboarding_v1", dga_uid!);
    expect(dga_exp).toBe(`onboarding_v1=${arm}`);
    expect(rewrittenTo(res)).toBe(`/x/${arm}/posts/learned-llm-router`);
  });

  it("leaves bots alone", async () => {
    for (const ua of ["Googlebot/2.1", "Mozilla/5.0 (compatible; Chrome-Lighthouse)", "curl/8.5.0", "Slackbot-LinkExpanding 1.0"]) {
      expect(BOT_UA.test(ua), ua).toBe(true);
      const res = await proxy(request("https://site.test/posts/learned-llm-router", { "user-agent": ua }));
      expect(res.headers.getSetCookie()).toEqual([]);
      expect(rewrittenTo(res)).toBeNull();
    }
    expect(BOT_UA.test(CHROME)).toBe(false);
  });
});
