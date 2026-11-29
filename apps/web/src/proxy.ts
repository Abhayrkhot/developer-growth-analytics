import { NextResponse, type NextRequest } from "next/server";

/**
 * Runs before every page request.
 *
 * - dga_uid: a random visitor id, set on the first request. Analytics and the demo service use
 *   it as the visitor's distinct id, and experiments assign arms from it.
 * - dga_ft: first touch (utm source, medium, campaign, external referrer domain, landing path),
 *   written once, so attribution is known from the very first request even if analytics never
 *   loads on that page view.
 *
 * Known bots and link previewers get neither: they are not visitors.
 */
const UID = "dga_uid";
const FIRST_TOUCH = "dga_ft";
const TWO_YEARS_S = 60 * 60 * 24 * 365 * 2;
export const BOT_UA =
  /bot|crawl|spider|slurp|preview|facebookexternalhit|embedly|whatsapp|telegram|discord|lighthouse|headlesschrome|pingdom|uptime|monitor|curl|wget|python-requests|httpx|go-http-client|okhttp|axios|node-fetch/i;

export function referrerDomain(referer: string | null, host: string | null): string | undefined {
  if (!referer) return undefined;
  try {
    const ref = new URL(referer).hostname.replace(/^www\./, "");
    const own = (host ?? "").split(":")[0]?.replace(/^www\./, "");
    return ref && ref !== own ? ref.slice(0, 253) : undefined;
  } catch {
    return undefined;
  }
}

export function firstTouch(url: URL, referer: string | null, host: string | null): Record<string, string> {
  const p = url.searchParams;
  const ft: Record<string, string | undefined> = {
    s: p.get("utm_source") ?? undefined,
    m: p.get("utm_medium") ?? undefined,
    c: p.get("utm_campaign") ?? undefined,
    r: referrerDomain(referer, host),
    l: url.pathname,
  };
  return Object.fromEntries(
    Object.entries(ft)
      .filter((e): e is [string, string] => typeof e[1] === "string" && e[1].length > 0)
      .map(([k, v]) => [k, v.slice(0, 200)]),
  );
}

export function proxy(request: NextRequest) {
  const response = NextResponse.next();
  if (BOT_UA.test(request.headers.get("user-agent") ?? "")) return response;

  const secure = request.nextUrl.protocol === "https:";
  const cookie = { path: "/", sameSite: "lax" as const, secure, maxAge: TWO_YEARS_S };
  if (!request.cookies.get(UID)?.value) {
    response.cookies.set(UID, crypto.randomUUID(), cookie);
  }
  if (!request.cookies.get(FIRST_TOUCH)?.value) {
    const ft = firstTouch(request.nextUrl, request.headers.get("referer"), request.headers.get("host"));
    response.cookies.set(FIRST_TOUCH, JSON.stringify(ft), cookie);
  }
  return response;
}

export const config = {
  matcher: [
    {
      // Pages only: not framework assets, the analytics proxy, or files with an extension.
      source: "/((?!_next/|ingest/|api/|.*\\.[a-z0-9]+$).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
