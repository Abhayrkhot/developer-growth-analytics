# Development image: Node 24 + pnpm, Python 3.12 via uv, Chromium for Lighthouse and Playwright,
# k6 for load tests, dbmate for migrations. Dependencies live in the bind-mounted repo
# (node_modules, .venv), so dependency changes do not need an image rebuild.
FROM node:24-bookworm-slim

ARG UV_VERSION=0.13.7
ARG PNPM_VERSION=12.20.0
ARG K6_VERSION=v2.3.0
ARG DBMATE_VERSION=v2.37.0

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git build-essential jq \
      chromium fonts-liberation postgresql-client \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g "pnpm@${PNPM_VERSION}" \
 && curl -fsSL "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-x86_64-unknown-linux-gnu.tar.gz" \
      | tar -xz --strip-components=1 -C /usr/local/bin \
 && curl -fsSL "https://github.com/grafana/k6/releases/download/${K6_VERSION}/k6-${K6_VERSION}-linux-amd64.tar.gz" \
      | tar -xz --strip-components=1 -C /usr/local/bin \
 && curl -fsSL -o /usr/local/bin/dbmate \
      "https://github.com/amacneil/dbmate/releases/download/${DBMATE_VERSION}/dbmate-linux-amd64" \
 && chmod +x /usr/local/bin/dbmate

ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
RUN uv python install 3.12 && chmod -R a+rX /opt/uv-python

ENV UV_LINK_MODE=copy \
    UV_CACHE_DIR=/cache/uv \
    UV_PROJECT_ENVIRONMENT=/src/.venv \
    UV_PYTHON_DOWNLOADS=never \
    npm_config_store_dir=/cache/pnpm-store \
    COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    CHROME_PATH=/usr/bin/chromium \
    NEXT_TELEMETRY_DISABLED=1 \
    PYTHONUNBUFFERED=1

WORKDIR /src
