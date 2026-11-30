import { NextResponse, type NextRequest } from "next/server";

import { assign } from "@dga/events";

/**
 * Runs before every page request.
 *
 * - dga_uid: a random visitor id, set on the first request. Analytics and the demo service use
 *   it as the visitor's distinct id, and experiments assign arms from it.
 * - dga_ft: first touch (utm source, medium, campaign, external referrer domain, landing path),
 *   written once, so attribution is known from the very first request even if analytics never
 *   loads on that page view.
 * - Experiments: an article request is assigned an onboarding_v1 arm by hashing the visitor id
 *   (the same function the analysis uses) and rewritten to that arm's prerendered page. The URL
 *   in the browser does not change, nothing is fetched on the client to decide the layout, and
 *   both arms are static. dga_exp tells client code which arm it is in.
 *
 * Known bots and link previewers get none of this and see the unassigned page.
 */
const UID = "dga_uid";
const FIRST_TOUCH = "dga_ft";
const EXP = "dga_exp";
const TWO_YEARS_S = 60 * 60 * 24 * 365 * 2;
const ARTICLE = /^\/posts\/([a-z0-9]+(?:-[a-z0-9]+)*)\/?$/;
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

export async function proxy(request: NextRequest) {
  if (BOT_UA.test(request.headers.get("user-agent") ?? "")) return NextResponse.next();

  const existing = request.cookies.get(UID)?.value;
  const uid = existing || crypto.randomUUID();
  const article = request.nextUrl.pathname.match(ARTICLE);
  let response: NextResponse;
  let arm: string | null = null;
  if (article) {
    arm = await assign("onboarding_v1", uid);
    const target = request.nextUrl.clone();
    target.pathname = `/x/${arm}/posts/${article[1]}`;
    response = NextResponse.rewrite(target);
  } else {
    response = NextResponse.next();
  }

  const cookie = { path: "/", sameSite: "lax" as const, secure: request.nextUrl.protocol === "https:", maxAge: TWO_YEARS_S };
  if (!existing) response.cookies.set(UID, uid, cookie);
  if (arm && request.cookies.get(EXP)?.value !== `onboarding_v1=${arm}`) {
    response.cookies.set(EXP, `onboarding_v1=${arm}`, cookie);
  }
  if (!request.cookies.get(FIRST_TOUCH)?.value) {
    const ft = firstTouch(request.nextUrl, request.headers.get("referer"), request.headers.get("host"));
    response.cookies.set(FIRST_TOUCH, JSON.stringify(ft), cookie);
  }
  return response;
}

export const config = {
  // Pages only: not framework assets, the analytics proxy, the variant pages themselves, or
  // files with an extension. Prefetches go through too, so client-side navigation to an article
  // lands in the visitor's arm.
  matcher: ["/((?!_next/|ingest/|api/|x/|.*\\.[a-z0-9]+$).*)"],
};
