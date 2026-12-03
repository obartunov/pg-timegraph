#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
: "${PG_BIN:?Point PG_BIN to the verified f03a0f8 developer kit install/bin}"
PG_BIN=$(readlink -f "$PG_BIN")
printf '%s  %s\n' 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$PG_BIN/postgres" | sha256sum -c -
sha256sum -c SHA256SUMS
LAB=$(mktemp -d "${TMPDIR:-/tmp}/tg004-repro.XXXXXX")
PORT=${TG_PORT:-56404}
if [ "$(id -u)" = 0 ]; then
  OWNER=${TG_OWNER:-oai}
  chown "$OWNER" "$LAB"
  RUN=(runuser -u "$OWNER" --)
else
  OWNER=$(id -un); RUN=()
fi
"${RUN[@]}" mkdir "$LAB/socket"
chmod 700 "$LAB"
mkdir -p rerun
cleanup() { "${RUN[@]}" "$PG_BIN/pg_ctl" -D "$LAB/data" -m fast -w stop >rerun/stop.log 2>&1 || true; printf 'Lab retained at %s\n' "$LAB"; }
trap cleanup EXIT
"${RUN[@]}" "$PG_BIN/initdb" -D "$LAB/data" -A trust --no-locale -E UTF8 >rerun/initdb.log 2>&1
"${RUN[@]}" "$PG_BIN/pg_ctl" -D "$LAB/data" -l "$LAB/server.log" -o "-k $LAB/socket -p $PORT -h '' -c jit=off -c max_parallel_workers_per_gather=0 -c autovacuum=off -c shared_buffers=128MB" -w start >rerun/start.log 2>&1
PSQL=("$PG_BIN/psql" -X -h "$LAB/socket" -p "$PORT" -U "$OWNER" -d postgres -v ON_ERROR_STOP=1)
"${PSQL[@]}" -f schema.sql >rerun/load.log 2>&1
"${PSQL[@]}" -f validate.sql >rerun/validate.log 2>&1
"${PSQL[@]}" -f query_examples.sql >rerun/query_examples.log 2>&1
# Write regenerated timing samples to rerun, leaving original evidence untouched.
sed "s@results/bench_timings.tsv@rerun/bench_timings.tsv@" bench.sql >rerun/bench.sql
"${PSQL[@]}" -f rerun/bench.sql >rerun/bench.log 2>&1
grep 'TG004 SQL ORACLES PASS' rerun/validate.log
grep 'branch fixture PASS' rerun/query_examples.log
