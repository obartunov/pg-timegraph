#!/bin/bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
: "${TG004_INPUT:?Path to extracted TG-004 input directory}"
: "${PG_BIN:?Path to verified f03a0f8 developer kit install/bin}"
# Work on a copy of this bundle to preserve original results.
mkdir -p results
python graph.py "$TG004_INPUT" >results/graph.log
PG_BIN="$PG_BIN" ./run_sql.sh
# One-index check was executed in the original lab, after restarting it.
PG_BIN=$(readlink -f "$PG_BIN"); LAB=$(cat results/lab_path.txt)
runuser -u oai -- "$PG_BIN/pg_ctl" -D "$LAB/data" -l "$LAB/server.log" -o "-k $LAB/socket -p 56405 -h '' -c jit=off -c max_parallel_workers_per_gather=0 -c autovacuum=off -c shared_buffers=128MB" -w start
trap 'runuser -u oai -- "$PG_BIN/pg_ctl" -D "$LAB/data" -m fast -w stop' EXIT
"$PG_BIN/psql" -X -h "$LAB/socket" -p 56405 -U oai -d postgres -v ON_ERROR_STOP=1 -f one_btree.sql >results/one_btree.log 2>&1
runuser -u oai -- "$PG_BIN/pg_ctl" -D "$LAB/data" -m fast -w stop
trap - EXIT
g++ -std=c++17 -O3 -Wall -Wextra -o postings postings.cpp
./postings >results/postings.log
sha256sum results/members.tsv
