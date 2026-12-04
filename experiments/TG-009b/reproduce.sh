#!/bin/bash
# Gate A only. Run as ordinary owner, use original local kit and wheel, fresh path without whitespace.
set -euo pipefail
[ "$(id -u)" != 0 ]; [ "$#" = 3 ]; R=$(cd "$(dirname "$0")" && pwd); K=$(realpath "$1"); W=$(realpath "$2"); L=$(realpath -m "$3"); [ ! -e "$L" ]; umask 077
printf '%s  %s\n' 4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9 "$K" | sha256sum -c -
printf '%s  %s\n' 472d0d0c14632f96a3707fe535b411a5b16134d0943f9acec82a6eb15e1203a3 "$W" | sha256sum -c -
mkdir -p "$L"; tar -xzf "$K" -C "$L"; D=$L/pg-dev-kit; P=$D/install/bin; O=$L/results; mkdir -p "$L/"{socket,journal,tools,bench,pylib,results}
printf '%s  %s\n' 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$P/postgres" | sha256sum -c -
(cd "$D"; sha256sum -c deb/SHA256SUMS; for p in deb/*.deb; do dpkg-deb -x "$p" "$L/tools"; done)
sed -i "s@/tmp/pg-dev-kit/src@$D/src@g; s@^BISON = /usr/bin/bison@BISON = $L/tools/usr/bin/bison@; s@^FLEX = /usr/bin/flex@FLEX = $L/tools/usr/bin/flex@" "$D/src/src/Makefile.global"
BISON_PKGDATADIR="$L/tools/usr/share/bison" make -C "$D/src/src/backend" -j4 generated-headers > "$O/headers.log" 2>&1
gcc -shared -fPIC -O2 -D_GNU_SOURCE -DTG_JOURNAL_DIR=\""$L/journal"\" -I"$D/src/src/include" "$R/journal.c" -o "$L/journal.so"
sha256sum "$L/journal.so" "$P/postgres" "$R/../TG-003/pgkg.json" > "$O/build-sha256.txt"
"$P/initdb" -D "$L/data" -A trust --no-locale -E UTF8 > "$O/initdb.log" 2>&1
trap 'if [ -f "$L/data/postmaster.pid" ]; then "$P/pg_ctl" -D "$L/data" -m fast -w stop > "$O/stop.log" 2>&1; fi' EXIT
"$P/pg_ctl" -D "$L/data" -l "$O/server.log" -o "-k $L/socket -p 55909 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0" -w start
"$P/psql" -X -At -h "$L/socket" -p 55909 -d postgres -v module="$L/journal.so" -f "$R/workload.sql" > "$O/sql.log" 2>&1
export PYTHONPATH="$L/pylib:$R/../TG-007/frida-diagnostic:$R/../TG-007" PQLAB_LIBPQ="$D/install/lib/libpq.so" PQLAB_DSN="host=$L/socket port=55909 user=$(id -un) dbname=postgres connect_timeout=5" TG009B_OUT="$L/bench" TG009B_MODULE="$L/journal.so" TG009B_LAB="$L" TG007_PGKG_DIR="$R/../TG-003"
python "$R/bench.py"; cp "$L/bench/"* "$O/"; cp "$L/journal/"*.bin "$O/"
python -m pip install --no-index --no-deps --target "$L/pylib" "$W" > "$O/frida-install.log" 2>&1
python "$R/reference.py" > "$O/frida.json" 2> "$O/frida.stderr"
python "$R/crash.py" > "$O/crash.json"; cp "$L/bench/crash-journal.bin" "$O/"
# validate without modifying the committed original results
python "$R/validate.py" "$O" > "$O/summary.json"
