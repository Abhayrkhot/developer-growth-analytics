#!/usr/bin/env bash
# Lighthouse CI server: the production build plus a stub analytics endpoint, so pages are
# measured with analytics enabled. The build must use the same settings (see `build:lighthouse`).
set -euo pipefail
cd "$(dirname "$0")/.."
node scripts/ingest-stub.mjs &
pids=$!
# CI has no demo service; locally, point Lighthouse at the real one instead.
if [ "${DEMO_API_STUB:-0}" = 1 ]; then
  node scripts/demo-api-stub.mjs &
  pids="$pids $!"
fi
trap 'kill $pids 2>/dev/null || true' EXIT
pnpm exec next start -p "${LHCI_PORT:-26310}"
