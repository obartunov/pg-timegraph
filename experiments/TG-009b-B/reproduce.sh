#!/bin/bash
# Local synthetic lab, normal owner, never reuse an existing cluster or journal directory.
set -euo pipefail
[ "$(id -u)" != 0 ]; [ "$#" = 3 ]; R=$(cd "$(dirname "$0")" && pwd); K=$(realpath "$1"); W=$(realpath "$2"); L=$(realpath -m "$3"); [ ! -e "$L" ]; umask 077
check(){ printf '%s  %s\n' "$1" "$2" | sha256sum -c -; }
check 4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9 "$K"
check 472d0d0c14632f96a3707fe535b411a5b16134d0943f9acec82a6eb15e1203a3 "$W"
mkdir -p "$L"; tar -xzf "$K" -C "$L"; D=$L/pg-dev-kit; G=$L/gateB; O=$G/results; mkdir -p "$L/tools" "$L/pylib" "$G/journal" "$G/socket" "$O"
(cd "$D"; sha256sum -c deb/SHA256SUMS; for p in deb/*.deb; do dpkg-deb -x "$p" "$L/tools"; done)
check 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$D/install/bin/postgres"
"$R/../TG-008/prepare-build.sh" "$D" "$L/tools"
export BISON_PKGDATADIR="$L/tools/usr/share/bison"
make -C "$D/src/src/backend" -j4 generated-headers > "$O/build.log" 2>&1
make -C "$D/src/src/backend" -j4 submake-libpgport >> "$O/build.log" 2>&1
make -C "$D/src/src/backend" -j4 all >> "$O/build.log" 2>&1
cp -a "$D/install" "$G/install"; cp "$D/src/src/backend/postgres" "$G/install/bin/postgres"; P=$G/install/bin
gcc -shared -fPIC -O2 -D_GNU_SOURCE -DTG_JOURNAL_DIR=\"$G/journal\" -I"$D/src/src/include" "$R/journal.c" -o "$G/journal.so"
gcc -shared -fPIC -O2 -D_GNU_SOURCE -I"$D/src/src/include" "$R/../TG-008/control.c" -o "$G/control.so"
sha256sum "$P/postgres" "$G/journal.so" "$G/control.so" "$R/../TG-003/pgkg.json" > "$O/build-sha256.txt"
python -m pip install --no-deps --no-index --target "$L/pylib" "$W" > "$O/frida-install.log" 2>&1
"$P/initdb" -D "$G/data" -A trust --no-locale -E UTF8 > "$O/initdb.log" 2>&1
trap 'if [ -f "$G/data/postmaster.pid" ]; then "$P/pg_ctl" -D "$G/data" -m fast -w stop > "$O/stop.log" 2>&1; fi' EXIT
"$P/pg_ctl" -D "$G/data" -l "$O/server.log" -o "-k $G/socket -p 55910 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0 -c shared_buffers=64MB" -w start
"$P/psql" -X -h "$G/socket" -p 55910 -d postgres -v ON_ERROR_STOP=1 -f "$R/../TG-007/fixture.sql" > "$O/fixture.log"
"$P/psql" -X -h "$G/socket" -p 55910 -d postgres -v ON_ERROR_STOP=1 -c "CREATE FUNCTION tg008_start(int,int) RETURNS void AS '$G/control.so','tg008_start' LANGUAGE C STRICT; CREATE FUNCTION tg008_stop() RETURNS bytea AS '$G/control.so','tg008_stop' LANGUAGE C;"
export PYTHONPATH="$L/pylib:$R/../TG-007/frida-diagnostic:$R/../TG-007:$R/../TG-008" PQLAB_LIBPQ="$G/install/lib/libpq.so" PQLAB_DSN="host=$G/socket port=55910 user=$(id -un) dbname=postgres connect_timeout=5" TG008_PG_BIN="$P/postgres" TG007_PG_BIN="$P/postgres" TG008_OUT="$O" TG009BB_LAB="$G"
for s in test bench scope_controls; do python "$R/$s.py" > "$O/$s.log" 2>&1; done
python "$R/verify_saved.py" "$O" > "$O/verify-saved.log"
