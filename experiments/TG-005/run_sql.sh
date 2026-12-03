#!/bin/bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
: "${PG_BIN:?Set PG_BIN to verified kit install/bin}"
PG_BIN=$(readlink -f "$PG_BIN")
printf '%s  %s\n' 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$PG_BIN/postgres" | sha256sum -c -
LAB=$(mktemp -d /tmp/tg005.XXXXXX); chown oai "$LAB"; chmod 700 "$LAB"; runuser -u oai -- mkdir "$LAB/socket"
cleanup(){ runuser -u oai -- "$PG_BIN/pg_ctl" -D "$LAB/data" -m fast -w stop >results/stop.log 2>&1 || true; echo "$LAB" >results/lab_path.txt; }
trap cleanup EXIT
runuser -u oai -- "$PG_BIN/initdb" -D "$LAB/data" -A trust --no-locale -E UTF8 >results/initdb.log 2>&1
runuser -u oai -- "$PG_BIN/pg_ctl" -D "$LAB/data" -l "$LAB/server.log" -o "-k $LAB/socket -p 56405 -h '' -c jit=off -c max_parallel_workers_per_gather=0 -c autovacuum=off -c shared_buffers=128MB" -w start >results/start.log 2>&1
"$PG_BIN/psql" -X -h "$LAB/socket" -p 56405 -U oai -d postgres -v ON_ERROR_STOP=1 -f bench.sql >results/bench.log 2>&1
