#!/usr/bin/env bash
# Capacity sweep: for each execution strategy, start the demo service on a fixed CPU budget and
# step the number of concurrent sessions, one k6 run per step.
#
#   loadtest/run_capacity.sh                      # defaults below
#   MODES="batched" STEPS="200 400 800" loadtest/run_capacity.sh
#
# The API is pinned to API_CPUS (default: both hyperthreads of one P-core, the usual meaning of
# "2 vCPU"), k6 and Postgres to other cores, so the load generator does not steal the
# service's CPU. Results: results/loadtest/<label>/<mode>-<sessions>.json.
# Runs on the box host (needs docker); k6 runs in the dgadev image.
set -euo pipefail
cd "$(dirname "$0")/.."

MODES=${MODES:-"inline threadpool batched pipelined"}
STEPS=${STEPS:-"200 300 400 500 600 700 800 1000"}
API_CPUS=${API_CPUS:-10,11}
K6_CPUS=${K6_CPUS:-16-19}
PG_CPUS=${PG_CPUS:-14,15}
RAMP_S=${RAMP_S:-60}
HOLD_S=${HOLD_S:-180}
LABEL=${LABEL:-box-2vcpu}
PORT=${PORT:-26810}
NET=dga-loadtest
OUT=results/loadtest/$LABEL
mkdir -p "$OUT"

cleanup() { docker rm -f dga-lt-api dga-lt-pg >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
# Build from the working tree, so the results match the git sha recorded below.
docker build -q -f services/demo-api/Dockerfile -t dga-demo-api:local . >/dev/null
docker network inspect $NET >/dev/null 2>&1 || docker network create $NET >/dev/null

# Postgres with the migrations applied: the run log is part of the request path's cost.
docker run -d --name dga-lt-pg --network $NET --cpuset-cpus "$PG_CPUS" \
  -e POSTGRES_USER=dga -e POSTGRES_PASSWORD=loadtest -e POSTGRES_DB=dga \
  postgres:18.1-alpine >/dev/null
until docker exec dga-lt-pg pg_isready -U dga -d dga >/dev/null 2>&1; do sleep 1; done
docker run --rm --network $NET -v "$PWD/db:/db:ro" \
  -e DATABASE_URL="postgres://dga:loadtest@dga-lt-pg:5432/dga?sslmode=disable" \
  -e DBMATE_MIGRATIONS_DIR=/db/migrations ghcr.io/amacneil/dbmate:2.37.0 --wait --no-dump-schema up >/dev/null

host_info=$(lscpu | sed -n 's/^Model name: *//p')
git_sha=$(git rev-parse --short=7 HEAD)$(git status --porcelain -- services packages/events-py loadtest db | grep -q . && echo -dirty || true)

n_cpus=$(echo "$API_CPUS" | tr ',' '\n' | wc -l)
for mode in $MODES; do
  # Each strategy gets the same cores, configured sensibly for them:
  #   inline      one call at a time on the loop, ONNX Runtime using every core
  #   threadpool  one worker per core, one ONNX thread each (no oversubscription)
  #   batched     one batch in flight, ONNX Runtime using every core, 2 ms to fill a batch
  #   pipelined   one batch in flight per core, one ONNX thread each, no waiting: a batch is
  #               whatever queued while the previous one ran
  inflight=1; wait_ms=2; service_mode=$mode
  case $mode in
    threadpool) embed_threads=1; workers=$n_cpus ;;
    pipelined) embed_threads=1; workers=$n_cpus; inflight=$n_cpus; wait_ms=0; service_mode=batched ;;
    *) embed_threads=$n_cpus; workers=$n_cpus ;;
  esac
  docker rm -f dga-lt-api >/dev/null 2>&1 || true
  docker run -d --name dga-lt-api --network $NET --cpuset-cpus "$API_CPUS" --memory 3g \
    -p "127.0.0.1:$PORT:26800" -v "$PWD/artifacts:/artifacts:ro" \
    -e DGA_INFERENCE_MODE="$service_mode" -e DGA_EMBED_THREADS="$embed_threads" \
    -e DGA_EMBED_INFLIGHT="$inflight" -e DGA_EMBED_MAX_WAIT_MS="$wait_ms" \
    -e DGA_SEARCH_INFLIGHT="$inflight" -e DGA_SEARCH_MAX_WAIT_MS="$wait_ms" \
    -e DGA_THREADPOOL_WORKERS="$workers" -e DGA_QUANTIZE_THREADS=1 \
    -e DGA_DATABASE_URL="postgres://dga:loadtest@dga-lt-pg:5432/dga" \
    -e DGA_SESSION_SECRET=loadtest-secret-not-for-production \
    -e DGA_SESSIONS_BURST=1000000 -e DGA_RUNS_BURST=1000 \
    -e DGA_SERVICE_VERSION="$git_sha" \
    dga-demo-api:local >/dev/null
  until curl -fs "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1; do
    if ! docker ps -q -f name=dga-lt-api | grep -q .; then docker logs dga-lt-api | tail -20; exit 1; fi
    sleep 1
  done
  for n in $STEPS; do
    echo "== $mode, $n sessions"
    docker run --rm --network host --cpuset-cpus "$K6_CPUS" -v "$PWD:/src" -w /src/loadtest \
      --user "$(id -u):$(id -g)" dgadev:1 \
      k6 run --quiet -e API_URL="http://127.0.0.1:$PORT" -e SESSIONS="$n" -e RAMP_S="$RAMP_S" \
        -e HOLD_S="$HOLD_S" -e LABEL="$mode" -e OUT="/src/$OUT/$mode-$n.json" sessions.js \
      || true  # a failed threshold is a result, not an error
    curl -fs "http://127.0.0.1:$PORT/metrics" > "$OUT/$mode-$n.metrics.txt" || true
    # Far past the SLO: larger steps cannot pass, so move on to the next mode.
    if python3 - "$OUT/$mode-$n.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
p95 = (d.get("ok_latency_ms") or d.get("run_latency_ms") or {}).get("p(95)", 1e9)
err = (d.get("run_errors") or {}).get("rate", 1.0)
sys.exit(0 if p95 > 5 * d["params"]["slo_ms"] or err > 0.2 else 1)
PY
    then echo "   $mode saturated at $n sessions, skipping larger steps"; break; fi
    sleep 10
  done
done

cat > "$OUT/env.json" <<JSON
{"host_cpu": "$host_info", "api_cpus": "$API_CPUS", "k6_cpus": "$K6_CPUS", "pg_cpus": "$PG_CPUS",
 "api_vcpus": $n_cpus, "threadpool": "one worker per vCPU, 1 ONNX thread each",
 "inline_and_batched": "ONNX Runtime with one thread per vCPU; batched waits up to 2 ms",
 "pipelined": "one batch in flight per vCPU, 1 ONNX thread each, no wait",
 "ramp_s": $RAMP_S, "hold_s": $HOLD_S, "git_sha": "$git_sha",
 "date": "$(date -u +%Y-%m-%dT%H:%M:%SZ)", "load_average": "$(cut -d' ' -f1-3 /proc/loadavg)"}
JSON
echo "results in $OUT"
