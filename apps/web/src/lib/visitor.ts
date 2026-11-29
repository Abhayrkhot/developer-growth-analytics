/**
 * Anonymous visitor id. The edge proxy sets the `dga_uid` cookie on the first request (so the
 * experiment arm is known before any JavaScript runs); this falls back to a random id kept in
 * localStorage when the cookie is missing, for example in local development without the proxy.
 */
const COOKIE = "dga_uid";
const STORAGE_KEY = "dga_uid";

function readCookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

export function visitorId(): string {
  const fromCookie = readCookie(COOKIE);
  if (fromCookie) return fromCookie;
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored) return stored;
    const fresh = crypto.randomUUID();
    localStorage.setItem(STORAGE_KEY, fresh);
    return fresh;
  } catch {
    return crypto.randomUUID();
  }
}
