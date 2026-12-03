#!/bin/bash
# Start a fresh cluster using the verified TG-008 executable and control.so.
set -euo pipefail
[ "$(id -u)" != 0 ] || exit 2
[ "$#" = 2 ] || { echo 'Usage: run.sh TG008_LAB NEW_LAB' >&2; exit 2; }
R=$(cd "$(dirname "$0")" && pwd); L=$(realpath "$1"); N=$(realpath -m "$2")
[ ! -e "$N" ] || exit 2
P=$L/instrumented/bin; SO=$L/run/control.so
mkdir -p "$N/socket" "$N/results"
sha256sum "$P/postgres" "$SO" > "$N/results/build-sha256.txt"
"$P/initdb" -D "$N/data" -A trust --no-locale -E UTF8 > "$N/results/initdb.log" 2>&1
trap 'if [ -f "$N/data/postmaster.pid" ]; then "$P/pg_ctl" -D "$N/data" -m fast -w stop > "$N/results/stop.log" 2>&1; fi' EXIT
"$P/pg_ctl" -D "$N/data" -l "$N/results/server.log" -o "-k $N/socket -p 55819 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0 -c shared_buffers=64MB" -w start
"$P/psql" -X -h "$N/socket" -p 55819 -d postgres -v ON_ERROR_STOP=1 -f "$R/../TG-007/fixture.sql" > "$N/results/fixture.log"
"$P/psql" -X -h "$N/socket" -p 55819 -d postgres -v ON_ERROR_STOP=1 -c "CREATE FUNCTION tg008_start(int,int) RETURNS void AS '$SO','tg008_start' LANGUAGE C STRICT; CREATE FUNCTION tg008_stop() RETURNS bytea AS '$SO','tg008_stop' LANGUAGE C;"
export PYTHONPATH="$R/../TG-007/frida-diagnostic:$R/../TG-007" PQLAB_LIBPQ="$L/instrumented/lib/libpq.so" PQLAB_DSN="host=$N/socket port=55819 user=$(id -un) dbname=postgres connect_timeout=5" TG009_OUT="$N/results"
python "$R/transport.py" > "$N/results/transport.log"
