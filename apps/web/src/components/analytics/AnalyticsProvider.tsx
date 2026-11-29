"use client";

import { usePathname } from "next/navigation";
import { useReportWebVitals } from "next/web-vitals";
import { useEffect } from "react";

import { startAnalytics, track, trackPageview } from "@/lib/analytics";

type Metric = Parameters<Parameters<typeof useReportWebVitals>[0]>[0];
const VITALS = new Set(["LCP", "INP", "CLS", "FCP", "TTFB"]);
const RATINGS = new Set(["good", "needs-improvement", "poor"]);

// A stable function reference, so Next reports each metric once.
function reportVital(metric: Metric): void {
  if (!VITALS.has(metric.name) || !RATINGS.has(metric.rating)) return;
  track("web_vital_reported", {
    metric: metric.name as "LCP" | "INP" | "CLS" | "FCP" | "TTFB",
    value: Math.max(0, Math.round(metric.value * 1000) / 1000),
    rating: metric.rating as "good" | "needs-improvement" | "poor",
    navigation_type: String(metric.navigationType ?? "").slice(0, 30) || undefined,
  });
}

/** Loads analytics when idle, records a pageview per route, and reports Core Web Vitals. */
export function AnalyticsProvider() {
  const pathname = usePathname();
  useReportWebVitals(reportVital);
  useEffect(() => {
    startAnalytics();
  }, []);
  useEffect(() => {
    trackPageview();
  }, [pathname]);
  return null;
}
