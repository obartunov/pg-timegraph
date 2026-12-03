#!/usr/bin/env bash
# Replay in a fresh, isolated lab using the already verified developer kit.
# Assembled from executed commands; complete replay of this script not performed.
set -euo pipefail
LAB=/mnt/data/timegraph-002
KIT=/tmp/pg-dev-kit
BIN=$KIT/install/bin
RUN=/tmp/timegraph-002-run
[[ $(pwd) = "$LAB" ]] || { echo "Run from $LAB"; exit 1; }
[[ ! -e "$RUN" && ! -e "$LAB/evidence/server.log" ]] || { echo 'Protect existing lab/evidence; use a fresh isolated copy/session.'; exit 1; }
[[ $(sha256sum "$BIN/postgres" | cut -d' ' -f1) = 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd ]]
[[ $(sha256sum "$KIT/src/src/backend/utils/adt/numeric.c" | cut -d' ' -f1) = 270d733aa8e7e0d9df1a143bfef9c892fdedcd9e843138a98854faf6f4d130b1 ]]
mkdir -p evidence patches
cd src; python generate.py
I=$KIT/install/include/postgresql/server
for v in good mutant; do
  gcc -D_GNU_SOURCE -Wall -Wextra -Wno-unused-parameter -O2 -g -fPIC -fno-inline -finstrument-functions -finstrument-functions-exclude-file-list=/tmp/pg-dev-kit/install/include -I"$I" -c "$v.c" -o "$v.o"
  gcc -D_GNU_SOURCE -Wall -Wextra -Wno-unused-parameter -O2 -g -fPIC -I"$I" -c recorder.c -o recorder.o
  gcc -shared -Wl,-Bsymbolic-functions "$v.o" recorder.o -o "$LAB/$v.so" -ldl
done > "$LAB/evidence/build-extension.log" 2>&1
gcc -Wall -Wextra -Wno-unused-parameter -O2 -g -shared -fPIC -I"$I" -I"$KIT/install/include/postgresql" pgtracekg.c -o "$LAB/pgtracekg.so" >> "$LAB/evidence/build-extension.log" 2>&1
cd "$LAB"
install -d -m 700 -o oai -g oai "$RUN" "$RUN/socket"
runuser -u oai -- "$BIN/initdb" -D "$RUN/data" --no-locale -E UTF8 --auth=trust > evidence/initdb.log 2>&1
cat >> "$RUN/data/postgresql.conf" <<CONF
listen_addresses = ''
port = 55483
unix_socket_directories = '$RUN/socket'
unix_socket_permissions = 0700
compute_query_id = on
track_io_timing = on
max_parallel_workers_per_gather = 0
jit = off
autovacuum = off
log_line_prefix = '%p [%a] '
log_min_messages = log
CONF
runuser -u oai -- "$BIN/pg_ctl" -D "$RUN/data" -l "$RUN/server.log" -w start > evidence/start.log 2>&1
cleanup() { runuser -u oai -- "$BIN/pg_ctl" -D "$RUN/data" -m fast -w stop > evidence/stop.log 2>&1 || true; cp "$RUN/server.log" evidence/server.log; }
trap cleanup EXIT
export PGHOST="$RUN/socket" PGPORT=55483 PGUSER=oai PGDATABASE=postgres
"$BIN/psql" -XAt -v ON_ERROR_STOP=1 -c 'SELECT version(); SHOW debug_assertions;' > evidence/version.txt
"$BIN/psql" -X -v ON_ERROR_STOP=1 -f "$KIT/smoke.sql" > evidence/smoke.log 2>&1
for v in good mutant; do
  "$BIN/createdb" "tg_$v"
  "$BIN/psql" -X -v ON_ERROR_STOP=1 -d "tg_$v" -f "src/setup-$v.sql" > "evidence/setup-$v.log" 2>&1
  for c in mixed non_null all_null; do
    PGAPPNAME="${v}_${c}" "$BIN/psql" -XAt -P null=NULL -v ON_ERROR_STOP=1 -d "tg_$v" -f "src/$c.sql" > "evidence/${v}_${c}.out" 2> "evidence/${v}_${c}.err"
  done
done
python src/wait_experiment.py > evidence/wait.log 2>&1
for v in good mutant; do
  "$BIN/psql" -Xq -v ON_ERROR_STOP=1 -d "tg_$v" -c "INSERT INTO fixture VALUES ('masked',1,10),('masked',2,NULL),('masked',3,-10),('masked',4,NULL),('masked',5,7),('same_state',1,10),('same_state',2,-10),('same_state',3,NULL),('same_state',4,7);" > "evidence/setup-extra-$v.log" 2>&1
  for c in masked same_state; do
    PGAPPNAME="${v}_${c}" "$BIN/psql" -XAt -P null=NULL -v ON_ERROR_STOP=1 -d "tg_$v" -f "src/$c.sql" > "evidence/${v}_${c}.out" 2> "evidence/${v}_${c}.err"
  done
done
cp "$RUN/server.log" evidence/server.log
python src/validate.py | tee evidence/validation.log
clang++ -O2 -g -fxray-instrument -fxray-instruction-threshold=1 -rdynamic src/xray_probe.cc -o xray_probe -ldl > evidence/xray-build.log 2>&1
XRAY_OPTIONS=patch_premain=false ./xray_probe > evidence/xray.log 2>&1
