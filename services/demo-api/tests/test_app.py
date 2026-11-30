from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np
import pytest
from dga_demo.app import create_app
from dga_demo.config import Settings
from dga_demo.demos.quantize import QuantParams
from dga_demo.service import Models
from fastapi.testclient import TestClient


class FakeEmbedder:
    def __init__(self, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.calls: list[int] = []

    def embed(self, texts: Sequence[str]) -> np.ndarray[Any, Any]:
        self.calls.append(len(texts))
        if self.delay_s:
            time.sleep(self.delay_s)
        out = np.zeros((len(texts), 4), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, int(hashlib.md5(t.encode()).hexdigest(), 16) % 4] = 1.0
        return out


@dataclass
class Json:
    payload: dict[str, Any]

    def to_json(self, *_: Any) -> dict[str, Any]:
        return self.payload


class FakeRouter:
    def run(self, emb: Any, prompts: list[str]) -> list[Json]:
        return [Json({"choices": {"balanced": {"model": "yi-34b"}}, "n": len(p)}) for p in prompts]


class FakeRetrieval:
    def run(self, emb: Any, queries: list[str], k: int = 10) -> list[Json]:
        return [Json({"hits": [{"title": q}]}) for q in queries]


class FakeQuantizer:
    source = "fake"
    matrices: ClassVar[dict[str, Any]] = {
        "mlp.down_proj": np.zeros((4, 128), np.float32),
        "self_attn.q_proj": np.zeros((4, 128), np.float32),
    }
    descriptions: ClassVar[dict[str, str]] = {"mlp.down_proj": "down", "self_attn.q_proj": "q"}

    def run(self, params: list[QuantParams]) -> list[Json]:
        return [Json({"bits": p.bits}) for p in params]


def fake_models(delay_s: float = 0.0) -> Models:
    return Models(
        FakeEmbedder(delay_s),
        FakeRouter(),
        FakeRetrieval(),
        FakeQuantizer(),
        retrieval_examples=["Who wrote Hamlet?"],
    )


def settings(**kw: Any) -> Settings:
    return Settings(session_secret="test-secret-at-least-16", **kw)


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any], str]] = []

    def __call__(self, props: Any, *, distinct_id: str, ph_session_id: str | None) -> None:
        self.events.append((props.EVENT, props.model_dump(), distinct_id))


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app(settings(), load_models=lambda s: fake_models())
    with TestClient(app) as c:
        c.app.state.dga.events.emit = Recorder()  # type: ignore[attr-defined]
        yield c


def _token(c: TestClient, distinct_id: str = "visitor-1") -> str:
    r = c.post("/v1/sessions", json={"distinct_id": distinct_id})
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


def _run(c: TestClient, demo: str, inp: dict[str, Any], token: str | None, **extra: Any) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = {"run_id": str(uuid.uuid4()), "input_kind": "custom", "input": inp, **extra}
    return c.post(f"/v1/demos/{demo}/runs", json=body, headers=headers)


def test_probes_and_catalog(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    ready = client.get("/readyz").json()
    assert ready["ready"] and ready["database"] == "disabled"
    cat = client.get("/v1/demos")
    assert cat.headers["cache-control"].startswith("public")
    assert cat.json()["retrieval"]["examples"] == ["Who wrote Hamlet?"]
    assert "dga_requests_total" in client.get("/metrics").text


def test_runs_each_demo_and_records_success(client: TestClient) -> None:
    token = _token(client)
    r = _run(client, "router", {"prompt": "  hello   world "}, token, ph_session_id="ph-1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"]["choices"]["balanced"]["model"] == "yi-34b"
    assert body["timing"]["batch_size"] >= 1 and not body["cache_hit"]
    again = _run(client, "router", {"prompt": "hello world"}, token)
    assert again.json()["cache_hit"]  # whitespace-normalised cache key
    assert _run(client, "retrieval", {"query": "who"}, token).status_code == 200
    q = {"matrix": "mlp.down_proj", "bits": 4, "granularity": "group", "group_size": 128}
    assert _run(client, "quantize", q, token).json()["result"] == {"bits": 4}
    events = client.app.state.dga.events.emit.events  # type: ignore[attr-defined]
    assert [e[0] for e in events] == ["demo_run_succeeded"] * 4
    assert events[1][1]["cache_hit"] is True
    assert all(e[2] == "visitor-1" for e in events)


def test_examples_are_warm_at_startup(client: TestClient) -> None:
    token = _token(client)
    r = _run(client, "retrieval", {"query": "Who wrote Hamlet?"}, token)
    assert r.json()["cache_hit"]


@pytest.mark.parametrize(
    ("demo", "inp"),
    [
        ("router", {"prompt": "   "}),
        ("router", {"text": "wrong field"}),
        ("retrieval", {"query": "x" * 301}),
        ("quantize", {"matrix": "nope", "bits": 4, "granularity": "group", "group_size": 128}),
        ("quantize", {"matrix": "mlp.down_proj", "bits": 5, "granularity": "tensor"}),
    ],
)
def test_invalid_input_is_422_and_recorded(
    client: TestClient, demo: str, inp: dict[str, Any]
) -> None:
    r = _run(client, demo, inp, _token(client))
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_input"
    events = client.app.state.dga.events.emit.events  # type: ignore[attr-defined]
    assert events[-1][0] == "demo_run_failed"
    assert events[-1][1]["error_kind"] == "invalid_input"


def test_auth_is_required(client: TestClient) -> None:
    assert _run(client, "router", {"prompt": "hi"}, None).status_code == 401
    assert _run(client, "router", {"prompt": "hi"}, "forged.token").status_code == 401
    bad = client.post("/v1/demos/chat/runs", json={})
    assert bad.status_code == 422


def test_run_rate_limit() -> None:
    app = create_app(settings(runs_burst=2, runs_per_s=0.01), load_models=lambda s: fake_models())
    with TestClient(app) as c:
        token = _token(c)
        codes = [_run(c, "router", {"prompt": f"p{i}"}, token).status_code for i in range(3)]
        assert codes == [200, 200, 429]
        r = _run(c, "router", {"prompt": "p9"}, token)
        assert int(r.headers["retry-after"]) >= 1


def test_session_creation_is_rate_limited_per_client() -> None:
    app = create_app(
        settings(sessions_burst=1, sessions_per_s=0.01), load_models=lambda s: fake_models()
    )
    with TestClient(app) as c:
        assert c.post("/v1/sessions", json={"distinct_id": "a"}).status_code == 201
        assert c.post("/v1/sessions", json={"distinct_id": "b"}).status_code == 429


def test_overload_is_shed_with_retry_after() -> None:
    """A request that would queue behind a batch slower than the budget is shed."""
    app = create_app(
        settings(budget_ms=1.0, runs_burst=100, inference_mode="batched", embed_inflight=1),
        load_models=lambda s: fake_models(delay_s=0.3),
        warm=False,
    )
    with TestClient(app) as c, ThreadPoolExecutor(1) as pool:
        token = _token(c)
        assert _run(c, "router", {"prompt": "seed the estimate"}, token).status_code == 200
        busy = pool.submit(_run, c, "router", {"prompt": "occupies the worker"}, token)
        time.sleep(0.1)
        r = _run(c, "router", {"prompt": "now shed"}, token)
        assert busy.result().status_code == 200  # a free worker always admits
        assert r.status_code == 503
        assert r.json()["error"] == "overloaded" and "retry-after" in r.headers
        assert 'dga_shed_total{batcher="embed"} 1.0' in c.get("/metrics").text


@pytest.mark.parametrize("mode", ["threadpool", "inline"])
def test_alternative_execution_modes_serve_the_same_results(mode: str) -> None:
    app = create_app(settings(inference_mode=mode), load_models=lambda s: fake_models())
    with TestClient(app) as c:
        r = _run(c, "router", {"prompt": "hello"}, _token(c))
        assert r.status_code == 200
        assert r.json()["timing"]["batch_size"] == 1
