#!/bin/sh
# Start the packaged jar against the benchmark schema, Redis DB 2 and ports 18080/18081.
# Knobs (environment): POOL_SIZE (default 16), HEAP (default 1g), JFR (optional .jfr output path).
# Extra arguments are passed to Spring, e.g. sh bench/run-app.sh --server.tomcat.threads.max=400
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
JAR=target/campuslife-1.0.0.jar
if [ ! -f "$JAR" ]; then
  echo "Build the jar first: ./mvnw -B -ntp package" >&2
  exit 1
fi
if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi
# Set after .env so a dev DB_URL or REDIS_DATABASE there can never redirect a benchmark run.
DB_URL='jdbc:mysql://127.0.0.1:3306/campuslife_bench?useUnicode=true&characterEncoding=UTF-8&connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&allowPublicKeyRetrieval=true&sslMode=DISABLED'
REDIS_DATABASE=2
SERVER_PORT=18080
MANAGEMENT_PORT=18081
export DB_URL REDIS_DATABASE SERVER_PORT MANAGEMENT_PORT
POOL_SIZE=${POOL_SIZE:-16}
HEAP=${HEAP:-1g}
JFR=${JFR:-}
# The dev profile keeps the demo login codes; the overrides isolate everything it would share with dev.
exec java -Xms"$HEAP" -Xmx"$HEAP" ${JFR:+"-XX:StartFlightRecording=filename=$JFR,settings=profile"} \
  -jar "$JAR" \
  --spring.profiles.active=dev \
  --app.redis-prefix=campuslife:bench: \
  --app.auth.session-ttl-seconds=86400 \
  --app.auth.code-cooldown-seconds=0 \
  --spring.datasource.hikari.maximum-pool-size="$POOL_SIZE" \
  --management.metrics.distribution.percentiles-histogram.http.server.requests=true \
  --server.tomcat.mbeanregistry.enabled=true \
  "$@"
