#!/usr/bin/env bash
# Run a command in the dev container with the repo mounted at /src.
#   scripts/dev.sh 'uv run pytest -q'
# Env: DGA_CPUS (docker --cpus), DGA_CPUSET (docker --cpuset-cpus), DGA_NET (default host),
#      DGA_DOCKER=1 mounts the docker socket, DGA_MOUNTS="host:container ..." adds read-only mounts.
set -euo pipefail
cd "$(dirname "$0")/.."
image=dgadev:1
if ! docker image inspect "$image" >/dev/null 2>&1; then
  docker build -q -t "$image" -f docker/dev.Dockerfile docker >/dev/null
fi
mkdir -p "$HOME/.cache/dgadev"
args=(--rm -i -v "$PWD:/src" -v "$HOME/.cache/dgadev:/cache" -w /src
      --user "$(id -u):$(id -g)" -e HOME=/cache --network "${DGA_NET:-host}" --shm-size 1g)
[ -n "${DGA_CPUS:-}" ] && args+=(--cpus "$DGA_CPUS")
[ -n "${DGA_CPUSET:-}" ] && args+=(--cpuset-cpus "$DGA_CPUSET")
for m in ${DGA_MOUNTS:-}; do args+=(-v "$m:ro"); done
# Pass connection settings through (for the warehouse timer); nothing else leaks in.
for v in $(compgen -e | grep -E '^DGA_(DATABASE_URL|PG_[A-Z]+|POSTHOG_[A-Z_]+)$' || true); do
  args+=(-e "$v")
done
if [ "${DGA_DOCKER:-0}" = 1 ]; then
  args+=(-v /var/run/docker.sock:/var/run/docker.sock --group-add "$(stat -c %g /var/run/docker.sock)")
fi
exec docker run "${args[@]}" "$image" bash -lc "$*"
