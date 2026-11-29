"""Prometheus metrics for the demo service."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 1, 2, 5)


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        r = self.registry
        self.requests = Counter(
            "dga_requests_total", "HTTP requests", ["route", "status"], registry=r
        )
        self.latency = Histogram(
            "dga_request_seconds", "Request latency", ["route"], buckets=LATENCY_BUCKETS, registry=r
        )
        self.runs = Counter(
            "dga_demo_runs_total", "Demo runs by outcome", ["demo", "outcome"], registry=r
        )
        self.batch_size = Histogram(
            "dga_batch_size",
            "Items per batch",
            ["batcher"],
            buckets=(1, 2, 4, 8, 12, 16, 24, 32, 64),
            registry=r,
        )
        self.batch_seconds = Histogram(
            "dga_batch_seconds",
            "Batch compute time",
            ["batcher"],
            buckets=LATENCY_BUCKETS,
            registry=r,
        )
        self.queue_depth = Gauge("dga_queue_depth", "Queued requests", ["batcher"], registry=r)
        self.shed = Counter(
            "dga_shed_total", "Requests rejected by admission control", ["batcher"], registry=r
        )
        self.cache = Counter("dga_cache_total", "Result cache lookups", ["demo", "hit"], registry=r)
        # Set from the sinks' own counters at scrape time, so a gauge of a running total.
        self.dropped = Gauge(
            "dga_analytics_dropped_records",
            "Analytics records dropped since start",
            ["sink"],
            registry=r,
        )
