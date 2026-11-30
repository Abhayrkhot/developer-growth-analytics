"""Demo pipelines: embedding, demo-specific compute, a result cache, and the execution strategy.

Router and retrieval share one embedding stage (bge-small), then each has its own batched
stage (kNN + MLP routing; HNSW + BM25 search and fusion). Quantization is a single stage.
Every stage is a `Runner`; which one is set by `inference_mode` so the load tests can compare
strategies on identical code:

* threadpool  MicroBatcher with max_batch=1: one request per call on a thread pool (default)
* batched     MicroBatcher with batching, pipelining and admission control
* inline      the call runs on the event loop (blocks every other request while it runs)
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from dga_demo.batcher import BatchInfo, MicroBatcher
from dga_demo.config import Settings
from dga_demo.demos.quantize import GROUP_SIZES, QuantParams
from dga_demo.demos.router import PRESETS
from dga_demo.metrics import Metrics

F32 = npt.NDArray[np.float32]

ROUTER_EXAMPLES = (
    "Write a Python function that checks whether a string is a palindrome.",
    "What is the capital of Australia?",
    "Prove that the square root of 2 is irrational.",
    "Summarize the main causes of the French Revolution in three sentences.",
    "A train leaves at 3 pm at 60 mph and a second leaves the same station at 4 pm at 80 mph. "
    "When does the second train catch up?",
)
QUANTIZE_EXAMPLES = (
    QuantParams("mlp.down_proj", 4, "group", 128, False),
    QuantParams("mlp.down_proj", 3, "group", 128, False),
    QuantParams("mlp.down_proj", 4, "channel", None, True),
    QuantParams("self_attn.q_proj", 2, "group", 32, False),
)
MAX_PROMPT_CHARS = 2000
MAX_QUERY_CHARS = 300


class Embeds(Protocol):
    def embed(self, texts: Sequence[str]) -> F32: ...


class HasJson(Protocol):
    def to_json(self) -> dict[str, Any]: ...


class Routes(Protocol):
    def run(self, emb: F32, prompts: list[str]) -> Sequence[HasJson]: ...


class Searches(Protocol):
    def run(self, emb: F32, queries: list[str], k: int = 10) -> Sequence[Any]: ...


class Quantizes(Protocol):
    matrices: dict[str, F32]
    descriptions: dict[str, str]
    source: str

    def run(self, params: list[QuantParams]) -> Sequence[HasJson]: ...


@dataclass
class Models:
    embedder: Embeds
    router: Routes
    retrieval: Searches
    quantizer: Quantizes
    retrieval_examples: list[str] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)


class Runner(Protocol):
    name: str

    def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def submit(
        self, payload: Any, *, timeout_s: float, budget_ms: float | None = None
    ) -> tuple[Any, BatchInfo]: ...


class InlineRunner:
    """Runs each call directly on the event loop. The naive baseline for the load tests."""

    def __init__(self, name: str, fn: Callable[[Sequence[Any]], Sequence[Any]]) -> None:
        self.name = name
        self._fn = fn

    def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def submit(
        self, payload: Any, *, timeout_s: float, budget_ms: float | None = None
    ) -> tuple[Any, BatchInfo]:
        t0 = time.perf_counter()
        (result,) = self._fn([payload])
        return result, BatchInfo(1, 0.0, (time.perf_counter() - t0) * 1000.0)


@dataclass(frozen=True, slots=True)
class Outcome:
    result: dict[str, Any]
    cache_hit: bool
    queue_ms: float
    compute_ms: float
    batch_size: int


class InvalidInput(ValueError):
    pass


def normalize_text(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        raise InvalidInput("input is empty")
    if len(cleaned) > limit:
        raise InvalidInput(f"input is longer than {limit} characters")
    return cleaned


class DemoService:
    def __init__(self, settings: Settings, models: Models, metrics: Metrics) -> None:
        self.settings = settings
        self.models = models
        self.metrics = metrics
        self._cache: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
        s = settings
        self.embed = self._runner(
            "embed",
            lambda texts: list(models.embedder.embed(list(texts))),
            s.embed_max_batch,
            s.embed_max_wait_ms,
            s.embed_inflight,
        )
        self.route = self._runner(
            "route",
            lambda items: [
                r.to_json()
                for r in models.router.run(np.stack([e for e, _ in items]), [p for _, p in items])
            ],
            s.search_max_batch,
            s.search_max_wait_ms,
            s.search_inflight,
        )
        self.search = self._runner(
            "search",
            lambda items: [
                r.to_json(models.retrieval)
                for r in models.retrieval.run(
                    np.stack([e for e, _ in items]), [q for _, q in items]
                )
            ],
            s.search_max_batch,
            s.search_max_wait_ms,
            s.search_inflight,
        )
        self.quant = self._runner(
            "quantize",
            lambda params: [r.to_json() for r in models.quantizer.run(list(params))],
            1,
            0.0,
            s.quantize_threads,
        )
        self.runners: tuple[Runner, ...] = (self.embed, self.route, self.search, self.quant)

    def _runner(
        self,
        name: str,
        fn: Callable[[Sequence[Any]], Sequence[Any]],
        max_batch: int,
        max_wait_ms: float,
        inflight: int,
    ) -> Runner:
        s = self.settings
        budget = s.budget_ms if s.admission_control else math.inf
        if s.inference_mode == "inline":
            return InlineRunner(name, fn)
        if s.inference_mode == "threadpool":
            max_batch, max_wait_ms, inflight = 1, 0.0, s.threadpool_workers

        def observe(batcher: str, info: BatchInfo) -> None:
            self.metrics.batch_size.labels(batcher).observe(info.batch_size)
            self.metrics.batch_seconds.labels(batcher).observe(info.compute_ms / 1000.0)

        return MicroBatcher(
            name,
            fn,
            max_batch=max_batch,
            max_wait_ms=max_wait_ms,
            max_inflight=inflight,
            budget_ms=budget,
            on_batch=observe,
        )

    # ------------------------------------------------------------------ lifecycle

    async def start(self, warm: bool = True) -> None:
        for r in self.runners:
            r.start()
        if warm:
            await self.warm()

    async def stop(self) -> None:
        await asyncio.gather(*(r.stop() for r in self.runners))

    async def warm(self) -> None:
        """Compute every example once, so the first click on an example is a cache hit."""
        timeout = 60.0
        for prompt in ROUTER_EXAMPLES:
            await self.router(prompt, timeout_s=timeout)
        for query in self.models.retrieval_examples:
            await self.retrieval(query, timeout_s=timeout)
        for params in QUANTIZE_EXAMPLES:
            if params.matrix in self.models.quantizer.matrices:
                await self.quantize(params, timeout_s=timeout)

    # ------------------------------------------------------------------ cache

    def _cached(self, key: tuple[Any, ...]) -> dict[str, Any] | None:
        hit = self._cache.get(key)
        self.metrics.cache.labels(key[0], "true" if hit is not None else "false").inc()
        if hit is not None:
            self._cache.move_to_end(key)
        return hit

    def _store(self, key: tuple[Any, ...], value: dict[str, Any]) -> None:
        self._cache[key] = value
        while len(self._cache) > self.settings.cache_entries:
            self._cache.popitem(last=False)

    # ------------------------------------------------------------------ demos

    async def _two_stage(
        self, key: tuple[Any, ...], text: str, stage2: Runner, timeout_s: float
    ) -> Outcome:
        """Embed, then run the demo stage.

        Admission control applies at the first stage only: once a request has been embedded, the
        work is sunk, so the second stage serves it unless its deadline passes.
        """
        cached = self._cached(key)
        if cached is not None:
            return Outcome(cached, True, 0.0, 0.0, 1)
        started = time.perf_counter()
        emb, first = await self.embed.submit(text, timeout_s=timeout_s)
        left_s = max(timeout_s - (time.perf_counter() - started), 0.001)
        result, second = await stage2.submit((emb, text), timeout_s=left_s, budget_ms=math.inf)
        self._store(key, result)
        return Outcome(
            result,
            False,
            first.queue_ms + second.queue_ms,
            first.compute_ms + second.compute_ms,
            first.batch_size,
        )

    async def router(self, prompt: str, *, timeout_s: float | None = None) -> Outcome:
        text = normalize_text(prompt, MAX_PROMPT_CHARS)
        return await self._two_stage(
            ("router", text), text, self.route, timeout_s or self.settings.request_timeout_s
        )

    async def retrieval(self, query: str, *, timeout_s: float | None = None) -> Outcome:
        text = normalize_text(query, MAX_QUERY_CHARS)
        return await self._two_stage(
            ("retrieval", text), text, self.search, timeout_s or self.settings.request_timeout_s
        )

    async def quantize(self, params: QuantParams, *, timeout_s: float | None = None) -> Outcome:
        try:
            params.validate(self.models.quantizer.matrices)
        except ValueError as exc:
            raise InvalidInput(str(exc)) from exc
        key = ("quantize", params)
        cached = self._cached(key)
        if cached is not None:
            return Outcome(cached, True, 0.0, 0.0, 1)
        result, info = await self.quant.submit(
            params, timeout_s=timeout_s or self.settings.request_timeout_s
        )
        self._store(key, result)
        return Outcome(result, False, info.queue_ms, info.compute_ms, info.batch_size)

    # ------------------------------------------------------------------ catalog

    def catalog(self) -> dict[str, Any]:
        q = self.models.quantizer
        return {
            "router": {
                "examples": list(ROUTER_EXAMPLES),
                "presets": PRESETS,
                "max_chars": MAX_PROMPT_CHARS,
            },
            "retrieval": {
                "examples": self.models.retrieval_examples,
                "max_chars": MAX_QUERY_CHARS,
                **self.models.info.get("retrieval", {}),
            },
            "quantize": {
                "source": q.source,
                "matrices": [
                    {"name": n, "shape": list(w.shape), "description": q.descriptions[n]}
                    for n, w in q.matrices.items()
                ],
                "bits": [2, 3, 4, 8],
                "group_sizes": list(GROUP_SIZES),
                "granularities": ["group", "channel", "tensor"],
                "examples": [
                    {
                        "matrix": p.matrix,
                        "bits": p.bits,
                        "granularity": p.granularity,
                        "group_size": p.group_size,
                        "symmetric": p.symmetric,
                    }
                    for p in QUANTIZE_EXAMPLES
                ],
            },
        }
