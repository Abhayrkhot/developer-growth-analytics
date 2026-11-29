#!/usr/bin/env bash
# Lighthouse CI server: the production build plus a stub analytics endpoint, so pages are
# measured with analytics enabled. The build must use the same settings (see `build:lighthouse`).
set -euo pipefail
cd "$(dirname "$0")/.."
node scripts/ingest-stub.mjs &
stub=$!
trap 'kill $stub 2>/dev/null || true' EXIT
pnpm exec next start -p "${LHCI_PORT:-26310}"
