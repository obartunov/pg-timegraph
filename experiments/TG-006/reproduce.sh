#!/usr/bin/env bash
set -euo pipefail
: "${PG_BIN:?Point to verified developer kit install/bin}"
: "${TG004:?Point to extracted TG004 archive}"
: "${TG002:?Point to TG002 ZIP}"
PG_BIN=$(readlink -f "$PG_BIN"); TG004=$(readlink -f "$TG004"); TG002=$(readlink -f "$TG002")
cd "$(dirname "$(readlink -f "$0")")"
HERE=$PWD
printf '%s  %s\n' 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$PG_BIN/postgres" | sha256sum -c -
printf '%s  %s\n' 90624711be26a31b777d0a1969ec1fe8dda78b2c2d709abf9f890219a82ab2e4 "$TG002" | sha256sum -c -
(cd "$TG004" && sha256sum -c SHA256SUMS)
python3 prepare.py "$TG002" "$TG004"
LAB=$(mktemp -d /tmp/tg006.XXXXXX)
PORT=${TG_PORT:-56406}
if [ "$(id -u)" = 0 ]; then OWNER=oai; chown "$OWNER" "$LAB"; RUN=(runuser -u "$OWNER" --); else OWNER=$(id -un); RUN=(); fi
chmod 700 "$LAB"
"${RUN[@]}" mkdir "$LAB/socket"
cleanup(){ "${RUN[@]}" "$PG_BIN/pg_ctl" -D "$LAB/data" -m fast -w stop >"$HERE/stop.log" 2>&1 || true; echo "lab retained: $LAB"; }
trap cleanup EXIT
"${RUN[@]}" "$PG_BIN/initdb" -D "$LAB/data" -A trust --no-locale -E UTF8 >initdb.log 2>&1
"${RUN[@]}" "$PG_BIN/pg_ctl" -D "$LAB/data" -l "$LAB/server.log" -o "-k $LAB/socket -p $PORT -h '' -c jit=off -c max_parallel_workers_per_gather=0 -c autovacuum=off -c shared_buffers=128MB" -w start >start.log 2>&1
PSQL=("$PG_BIN/psql" -X -h "$LAB/socket" -p "$PORT" -U "$OWNER" -d postgres -v ON_ERROR_STOP=1)
(cd "$TG004" && "${PSQL[@]}" -f schema.sql) >load.log 2>&1
"${PSQL[@]}" -qAt -f reference.sql >query-results.jsonl
python3 verify.py | tee verification.log
