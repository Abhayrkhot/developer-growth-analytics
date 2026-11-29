export const site = {
  name: "Abhay Khot",
  title: "Abhay Khot: engineering notes",
  description:
    "Write-ups of systems and ML projects with live demos. Every number comes from a results file in the linked repository.",
  url: (process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:26300").replace(/\/$/, ""),
  github: "https://github.com/Abhayrkhot",
} as const;

export function absoluteUrl(path: string): string {
  return `${site.url}${path.startsWith("/") ? path : `/${path}`}`;
}
