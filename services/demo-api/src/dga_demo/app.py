"""HTTP API for the site's live demos.

    POST /v1/sessions                 {distinct_id}  -> signed session token
    POST /v1/demos/{demo}/runs        run a demo (Authorization: Bearer <token>)
    GET  /v1/demos                    catalog: examples, presets, limits
    GET  /healthz  /readyz  /metrics

Every run with a valid session is recorded in Postgres and emitted as a typed server event,
whether it succeeds or fails, so the funnel sees shed and failed runs too.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast, get_args

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field, ValidationError

from dga_demo.batcher import DeadlineExceeded, Overloaded
from dga_demo.config import Settings
from dga_demo.demos.quantize import QuantParams
from dga_demo.events import DemoRunFailed, DemoRunSucceeded, ServerEvents
from dga_demo.metrics import Metrics
from dga_demo.runlog import RunLog, RunRecord
from dga_demo.service import DemoService, InvalidInput, Models, Outcome
from dga_demo.sessions import InvalidToken, RateLimiter, Session, TokenSigner

log = logging.getLogger("dga_demo")

Demo = Literal["router", "retrieval", "quantize"]
ErrorKind = Literal["invalid_input", "rate_limited", "overloaded", "timeout", "internal"]


class SessionRequest(BaseModel):
    distinct_id: str = Field(min_length=1, max_length=128)


class RouterInput(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)


class RetrievalInput(BaseModel):
    query: str = Field(min_length=1, max_length=1000)


class QuantizeInput(BaseModel):
    matrix: str = Field(max_length=64)
    bits: int
    granularity: Literal["group", "channel", "tensor"]
    group_size: int | None = None
    symmetric: bool = False


INPUT_MODELS: dict[str, type[BaseModel]] = {
    "router": RouterInput,
    "retrieval": RetrievalInput,
    "quantize": QuantizeInput,
}


class RunRequest(BaseModel):
    run_id: uuid.UUID
    input_kind: Literal["example", "custom"]
    input: dict[str, Any]
    ph_session_id: str | None = Field(default=None, max_length=100)


class ApiError(Exception):
    def __init__(
        self, status: int, kind: ErrorKind | str, detail: str, retry_after: float | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.kind = kind
        self.detail = detail
        self.retry_after = retry_after


def _error_response(err: ApiError) -> JSONResponse:
    headers = {}
    if err.retry_after is not None:
        headers["Retry-After"] = str(max(1, round(err.retry_after)))
    return JSONResponse(
        {"error": err.kind, "detail": err.detail}, status_code=err.status, headers=headers
    )


class State:
    def __init__(self, settings: Settings, metrics: Metrics) -> None:
        self.settings = settings
        self.metrics = metrics
        self.signer = TokenSigner(settings.session_secret, settings.session_ttl_s)
        self.run_limits = RateLimiter(settings.runs_burst, settings.runs_per_s)
        self.session_limits = RateLimiter(settings.sessions_burst, settings.sessions_per_s)
        self.events = ServerEvents(
            settings.posthog_api_key, settings.posthog_host, settings.service_version
        )
        self.runlog: RunLog | None = (
            RunLog(settings.database_url) if settings.database_url else None
        )
        self.service: DemoService | None = None


def create_app(
    settings: Settings | None = None,
    *,
    load_models: Callable[[Settings], Models] | None = None,
    warm: bool = True,
) -> FastAPI:
    settings = settings or Settings()
    metrics = Metrics()
    state = State(settings, metrics)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if load_models is not None:
            models = await asyncio.to_thread(load_models, settings)
        else:
            from dga_demo.artifacts import load_models as load_from_artifacts

            models = await asyncio.to_thread(load_from_artifacts, settings)
        state.service = DemoService(settings, models, metrics)
        if state.runlog is not None:
            try:
                await state.runlog.start()
            except (OSError, TimeoutError) as exc:
                log.error("run log disabled, database unreachable: %s", exc)
                state.runlog = None
        await state.service.start(warm=warm)
        log.info("ready: mode=%s version=%s", settings.inference_mode, settings.service_version)
        yield
        await state.service.stop()
        if state.runlog is not None:
            await state.runlog.stop()
        state.events.shutdown()

    app = FastAPI(
        title="dga demo service",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.dga = state
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["authorization", "content-type"],
        expose_headers=["retry-after"],
        max_age=600,
    )

    @app.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        t0 = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        if path not in ("/metrics", "/healthz"):
            metrics.latency.labels(path).observe(time.perf_counter() - t0)
            metrics.requests.labels(path, str(response.status_code)).inc()
        return response

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def on_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        return _error_response(ApiError(422, "invalid_input", f"{where}: {first.get('msg', '')}"))

    def client_ip(request: Request) -> str:
        if settings.trust_proxy_headers:
            fwd = request.headers.get("x-forwarded-for")
            if fwd:
                return fwd.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def service() -> DemoService:
        if state.service is None:
            raise ApiError(503, "overloaded", "service is starting", retry_after=2)
        return state.service

    # ---------------------------------------------------------------- probes

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        db = await state.runlog.ping() if state.runlog is not None else None
        body = {
            "ready": state.service is not None,
            "mode": settings.inference_mode,
            "version": settings.service_version,
            "database": {True: "ok", False: "unreachable", None: "disabled"}[db],
            "analytics": "enabled" if state.events.enabled else "disabled",
        }
        return JSONResponse(body, status_code=200 if state.service is not None else 503)

    @app.get("/metrics")
    async def prometheus() -> Response:
        if state.service is not None:
            for r in state.service.runners:
                stats = getattr(r, "stats", None)
                if stats is not None:
                    metrics.queue_depth.labels(r.name).set(stats().queued)
        if state.runlog is not None:
            metrics.dropped.labels("postgres").set(state.runlog.dropped)
        metrics.dropped.labels("posthog").set(state.events.dropped)
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    # ---------------------------------------------------------------- API

    @app.get("/v1/demos")
    async def catalog() -> JSONResponse:
        return JSONResponse(service().catalog(), headers={"Cache-Control": "public, max-age=300"})

    @app.post("/v1/sessions", status_code=201)
    async def create_session(body: SessionRequest, request: Request) -> dict[str, Any]:
        allowed, wait = state.session_limits.allow(client_ip(request))
        if not allowed:
            raise ApiError(429, "rate_limited", "too many new sessions", retry_after=wait)
        try:
            token, session = state.signer.issue(body.distinct_id)
        except ValueError as exc:
            raise ApiError(422, "invalid_input", str(exc)) from exc
        return {"token": token, "session_id": session.session_id, "expires_at": session.expires_at}

    def authenticate(authorization: str | None) -> Session:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise ApiError(401, "unauthorized", "missing session token")
        try:
            return state.signer.verify(authorization[7:].strip())
        except InvalidToken as exc:
            raise ApiError(401, "unauthorized", str(exc)) from exc

    def record(
        session: Session,
        demo: Demo,
        req: RunRequest,
        *,
        latency_ms: float,
        outcome: Outcome | None,
        error: ErrorKind | None,
    ) -> None:
        run_id = str(req.run_id)
        metrics.runs.labels(demo, error or "succeeded").inc()
        if state.runlog is not None:
            state.runlog.record(
                RunRecord(
                    run_id=run_id,
                    session_id=session.session_id,
                    distinct_id=session.distinct_id,
                    demo=demo,
                    input_kind=req.input_kind,
                    status="failed" if error else "succeeded",
                    error_kind=error,
                    latency_ms=latency_ms,
                    queue_ms=outcome.queue_ms if outcome else None,
                    batch_size=outcome.batch_size if outcome else None,
                    cache_hit=outcome.cache_hit if outcome else False,
                    service_version=settings.service_version,
                    created_at=datetime.now(UTC),
                )
            )
        if error is None and outcome is not None:
            event: DemoRunSucceeded | DemoRunFailed = DemoRunSucceeded(
                demo=demo,
                run_id=run_id,
                input_kind=req.input_kind,
                latency_ms=round(latency_ms, 3),
                queue_ms=round(outcome.queue_ms, 3),
                batch_size=max(1, outcome.batch_size),
                cache_hit=outcome.cache_hit,
            )
        else:
            event = DemoRunFailed(
                demo=demo,
                run_id=run_id,
                input_kind=req.input_kind,
                error_kind=error or "internal",
                latency_ms=round(latency_ms, 3),
            )
        state.events.emit(event, distinct_id=session.distinct_id, ph_session_id=req.ph_session_id)

    @app.post("/v1/demos/{demo}/runs")
    async def run_demo(
        demo: Demo,
        req: RunRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        session = authenticate(authorization)
        started = time.perf_counter()
        svc = service()
        outcome: Outcome | None = None
        error: ErrorKind | None = None
        try:
            allowed, wait = state.run_limits.allow(session.session_id)
            if not allowed:
                raise ApiError(429, "rate_limited", "slow down", retry_after=wait)
            try:
                payload = INPUT_MODELS[demo].model_validate(req.input)
            except ValidationError as exc:
                first = exc.errors()[0]
                raise ApiError(
                    422, "invalid_input", f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
                ) from exc
            if isinstance(payload, RouterInput):
                outcome = await svc.router(payload.prompt)
            elif isinstance(payload, RetrievalInput):
                outcome = await svc.retrieval(payload.query)
            else:
                assert isinstance(payload, QuantizeInput)
                outcome = await svc.quantize(
                    QuantParams(
                        payload.matrix,
                        payload.bits,
                        payload.granularity,
                        payload.group_size,
                        payload.symmetric,
                    )
                )
        except ApiError as exc:
            error = cast(ErrorKind, exc.kind) if exc.kind in get_args(ErrorKind) else "internal"
            raise
        except InvalidInput as exc:
            error = "invalid_input"
            raise ApiError(422, "invalid_input", str(exc)) from exc
        except Overloaded as exc:
            error = "overloaded"
            metrics.shed.labels(exc.batcher).inc()
            raise ApiError(
                503, "overloaded", "busy, try again", retry_after=exc.retry_after_s
            ) from exc
        except DeadlineExceeded as exc:
            error = "timeout"
            raise ApiError(504, "timeout", "the demo took too long") from exc
        except Exception as exc:
            error = "internal"
            log.exception("run %s failed", req.run_id)
            raise ApiError(500, "internal", "internal error") from exc
        finally:
            latency_ms = (time.perf_counter() - started) * 1000.0
            record(session, demo, req, latency_ms=latency_ms, outcome=outcome, error=error)

        assert outcome is not None
        return {
            "run_id": str(req.run_id),
            "demo": demo,
            "result": outcome.result,
            "cache_hit": outcome.cache_hit,
            "timing": {
                "total_ms": round(latency_ms, 2),
                "queue_ms": round(outcome.queue_ms, 2),
                "compute_ms": round(outcome.compute_ms, 2),
                "batch_size": outcome.batch_size,
            },
        }

    return app
