#!/usr/bin/env bash
# Start an image next to PostgreSQL and Redis and wait for /healthz.
#
# Usage: smoke-test-image.sh <image ref> <expected arch: amd64|arm64>
#
# The web role only starts serving after the entrypoint has connected to
# PostgreSQL, migrated and generated its secret keys, so a 200 from /healthz
# proves the whole start path works on this platform.
set -euo pipefail

image=$1
expected_arch=$2
network=smoke-$$

cleanup() {
  docker logs smoke-web 2>&1 | tail -n 50 || true
  docker rm --force smoke-web smoke-db smoke-redis > /dev/null 2>&1 || true
  docker network rm "$network" > /dev/null 2>&1 || true
}
trap cleanup EXIT

actual_arch=$(docker image inspect --format '{{.Architecture}}' "$image")
if [ "$actual_arch" != "$expected_arch" ]; then
  echo "image architecture is $actual_arch, expected $expected_arch" >&2
  exit 1
fi

docker network create "$network" > /dev/null
docker run --detach --name smoke-db --network "$network" \
  --env POSTGRES_PASSWORD=smoke --env POSTGRES_DB=cfb postgres:16 > /dev/null
docker run --detach --name smoke-redis --network "$network" redis:7 > /dev/null
docker run --detach --name smoke-web --network "$network" --publish 8000:8000 \
  --env APP_BASE_URL=http://localhost:8000 \
  --env DATABASE_URL=postgres://postgres:smoke@smoke-db:5432/cfb \
  --env REDIS_URL=redis://smoke-redis:6379/0 \
  "$image" > /dev/null

machine=$(docker exec smoke-web python -c 'import platform; print(platform.machine())')
echo "container reports machine $machine"

for _ in $(seq 1 60); do
  if curl --silent --fail http://127.0.0.1:8000/healthz; then
    echo
    echo "web role is up on $expected_arch"
    exit 0
  fi
  if [ "$(docker inspect --format '{{.State.Running}}' smoke-web)" != true ]; then
    echo "web container exited" >&2
    exit 1
  fi
  sleep 2
done

echo "web role did not answer /healthz within 120 s" >&2
exit 1
