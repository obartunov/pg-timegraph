#!/bin/bash
# Reproduce in a NEW private, non-root, local lab, without changing system permissions or downloading dependencies.
set -euo pipefail
if [ "$#" -ne 4 ]; then echo "Usage: $0 PG_INSTALL PGKG_DIR FRIDA_WHEEL NEW_RUN_DIRECTORY" >&2; exit 2; fi
[ "$(id -u)" != 0 ] || { echo 'Run as the normal owner of the dedicated test backend, not root.' >&2; exit 2; }
BASE=$(cd "$(dirname "$0")" && pwd)
P=$(realpath "$1"); G=$(realpath "$2"); F=$(realpath "$3"); RUN=$(realpath -m "$4")
[ ! -e "$RUN" ] || { echo 'Run directory must not exist.' >&2; exit 2; }
check() { printf '%s  %s\n' "$1" "$2" | sha256sum -c -; }
check 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$P/bin/postgres"
check 472d0d0c14632f96a3707fe535b411a5b16134d0943f9acec82a6eb15e1203a3 "$F"
check da4c36b4cc7338186505cfe2fdad0cd09cfa66f47e37fc6ce13eddbe572ee17e "$G/functions.tsv"
check 6c14662a244d076e7d269415cb484908538ed7b3c200402a947bc0dd6a3c24a6 "$G/calls.tsv"
check 806ab7b763bc1d52be28789316df2024d0b008d7f87430999e6155a2e121c28b "$G/resolved-edges.tsv"
check 33824262fb081ed90109affec076dbb90b395d70554bc98b5a7a11c36f7bacc2 "$G/compiled-symbols.tsv"
umask 077
mkdir -p "$RUN/results" "$RUN/socket"
cp "$BASE"/{fixture.sql,capture.py,capture.js,query_cases.py,analyze.py,lock_case.py,validate_export.py} "$RUN/"
cp -r "$BASE/frida-diagnostic" "$RUN/"
python -m pip install --no-deps --no-index --target "$RUN/pylib" "$F" > "$RUN/results/frida-install.log" 2>&1
export TG007_PGKG_DIR="$G" TG007_PG_BIN="$P/bin/postgres"
export PYTHONPATH="$RUN/pylib:$RUN/frida-diagnostic:$RUN"
export PQLAB_LIBPQ="$P/lib/libpq.so" PQLAB_DSN="host=$RUN/socket port=55707 user=$(id -un) dbname=postgres connect_timeout=5"
"$P/bin/initdb" -D "$RUN/data" -A trust --no-locale -E UTF8 > "$RUN/results/initdb.log" 2>&1
trap '"$P/bin/pg_ctl" -D "$RUN/data" -m fast -w stop > "$RUN/results/stop.log" 2>&1 || true' EXIT
"$P/bin/pg_ctl" -D "$RUN/data" -l "$RUN/results/server.log" -o "-k $RUN/socket -p 55707 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0 -c shared_buffers=64MB" -w start > "$RUN/results/start.log" 2>&1
"$P/bin/psql" -X -h "$RUN/socket" -p 55707 -d postgres -v ON_ERROR_STOP=1 -f "$RUN/fixture.sql" > "$RUN/results/fixture.log"
python "$RUN/frida-diagnostic/check.py" 2>&1 | tee "$RUN/results/diagnostic.log"
grep -q 'observed calls: 3' "$RUN/results/diagnostic.log"
grep -q 'SQL after: PASS' "$RUN/results/diagnostic.log"
python "$RUN/capture.py" 2>&1 | tee "$RUN/results/seed.log"
python "$RUN/analyze.py" seed --out analysis-seed | tee "$RUN/results/analysis-seed.log"
python "$RUN/capture.py" --wave expanded --extra "$RUN/results/analysis-seed/frontier.json" 2>&1 | tee "$RUN/results/expanded.log"
python "$RUN/analyze.py" seed expanded --out analysis-combined | tee "$RUN/results/analysis-combined.log"
mkdir -p "$RUN/results/lock_waiter" "$RUN/results/lock_owner"
python "$RUN/lock_case.py" 2>&1 | tee "$RUN/results/lock.log"
python "$RUN/analyze.py" seed expanded lock_waiter lock_owner --out analysis-all | tee "$RUN/results/analysis-all.log"
python "$RUN/validate_export.py" --fresh | tee "$RUN/results/verification.log"
