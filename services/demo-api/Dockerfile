# Demo service image. Build from the repository root:
#   docker build -f services/demo-api/Dockerfile -t dga-demo-api .
# Model artifacts are mounted at /artifacts (see deploy/compose.yaml), so the image stays small
# and the same image serves any artifact build listed in artifacts/manifest.json.
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Every workspace member's metadata is needed to check the lockfile, even unbuilt ones.
COPY analytics/pyproject.toml analytics/pyproject.toml
COPY packages/events-py packages/events-py
COPY services/demo-api services/demo-api
RUN uv sync --locked --no-dev --package dga-demo-api --no-editable

FROM python:3.12-slim-bookworm
RUN useradd --system --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    DGA_ARTIFACTS_DIR=/artifacts \
    OMP_NUM_THREADS=1
USER app
EXPOSE 26800
HEALTHCHECK --interval=10s --timeout=3s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:26800/healthz', timeout=2)"
# Keep-alive longer than any client idle gap and than a load balancer's idle timeout (often 60 s);
# with uvicorn's 5 s default, a client reusing a connection the server just closed sees EOF.
CMD ["uvicorn", "dga_demo.main:app", "--host", "0.0.0.0", "--port", "26800", \
     "--loop", "uvloop", "--http", "httptools", "--no-access-log", \
     "--timeout-keep-alive", "75", "--timeout-graceful-shutdown", "10"]
