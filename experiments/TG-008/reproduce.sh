#!/bin/bash
# Local, isolated synthetic PostgreSQL laboratory. Run as a non-root normal owner.
# Inputs: original verified developer kit, saved local Frida wheel, new work dir.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo 'Run as the normal lab user (not root)' >&2; exit 2; }
[ "$#" = 3 ] || { echo "Usage: $0 KIT_TAR_GZ FRIDA_WHEEL NEW_LAB" >&2; exit 2; }
R=$(cd "$(dirname "$0")" && pwd); K=$(realpath "$1"); W=$(realpath "$2"); LAB=$(realpath -m "$3")
[ ! -e "$LAB" ] || { echo 'New lab directory required' >&2; exit 2; }
check(){ printf '%s  %s\n' "$1" "$2" | sha256sum -c -; }
check 4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9 "$K"
check 472d0d0c14632f96a3707fe535b411a5b16134d0943f9acec82a6eb15e1203a3 "$W"
umask 077; mkdir -p "$LAB"; tar -xzf "$K" -C "$LAB"
D=$LAB/pg-dev-kit; O=$LAB/run/results; mkdir -p "$LAB/tools" "$LAB/run/socket" "$LAB/original/socket" "$O"
(cd "$D"; sha256sum -c deb/SHA256SUMS; for p in deb/*.deb; do dpkg-deb -x "$p" "$LAB/tools"; done)
check 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$D/install/bin/postgres"
"$R/prepare-build.sh" "$D" "$LAB/tools"
export BISON_PKGDATADIR="$LAB/tools/usr/share/bison"
make -C "$D/src/src/backend" -j"${JOBS:-4}" generated-headers > "$O/headers.log" 2>&1
make -C "$D/src/src/backend" -j"${JOBS:-4}" submake-libpgport > "$O/build.log" 2>&1
make -C "$D/src/src/backend" -j"${JOBS:-4}" all >> "$O/build.log" 2>&1
cp -a "$D/install" "$LAB/instrumented"; cp "$D/src/src/backend/postgres" "$LAB/instrumented/bin/postgres"
gcc -shared -fPIC -O2 -D_GNU_SOURCE -I"$D/src/src/include" "$R/control.c" -o "$LAB/run/control.so"
P=$LAB/instrumented/bin; B=$D/install/bin
sha256sum "$P/postgres" "$B/postgres" "$LAB/run/control.so" > "$O/build-sha256.txt"
cleanup(){ if [ -f "$LAB/run/data/postmaster.pid" ]; then "$P/pg_ctl" -D "$LAB/run/data" -m fast -w stop > "$O/stop-instrumented.log" 2>&1 || true; fi; if [ -f "$LAB/original/data/postmaster.pid" ]; then "$B/pg_ctl" -D "$LAB/original/data" -m fast -w stop > "$O/stop-original.log" 2>&1 || true; fi; }
trap cleanup EXIT
for entry in run original; do
 if [ "$entry" = run ]; then bin=$P; port=55808; else bin=$B; port=55809; fi
 "$bin/initdb" -D "$LAB/$entry/data" -A trust --no-locale -E UTF8 > "$O/$entry-initdb.log" 2>&1
 "$bin/pg_ctl" -D "$LAB/$entry/data" -l "$O/$entry-server.log" -o "-k $LAB/$entry/socket -p $port -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0 -c shared_buffers=64MB" -w start
 "$bin/psql" -X -h "$LAB/$entry/socket" -p "$port" -d postgres -v ON_ERROR_STOP=1 -f "$R/../TG-007/fixture.sql" > "$O/$entry-fixture.log"
done
"$P/psql" -X -h "$LAB/run/socket" -p 55808 -d postgres -v ON_ERROR_STOP=1 -c "CREATE FUNCTION tg008_start(int,int) RETURNS void AS '$LAB/run/control.so','tg008_start' LANGUAGE C STRICT; CREATE FUNCTION tg008_stop() RETURNS bytea AS '$LAB/run/control.so','tg008_stop' LANGUAGE C;"
python -m pip install --no-deps --no-index --target "$LAB/run/pylib" "$W" > "$O/frida-install.log" 2>&1
export PYTHONPATH="$LAB/run/pylib:$R/../TG-007/frida-diagnostic:$R/../TG-007" PQLAB_LIBPQ="$LAB/instrumented/lib/libpq.so" PQLAB_DSN="host=$LAB/run/socket port=55808 user=$(id -un) dbname=postgres connect_timeout=5" TG008_ORIGINAL_DSN="host=$LAB/original/socket port=55809 user=$(id -un) dbname=postgres connect_timeout=5" TG008_PG_BIN="$P/postgres" TG008_OUT="$O"
for script in compare compare_separate join_graph bench; do python "$R/$script.py" > "$O/$script.log" 2>&1; done
# Fresh builds may produce different address offsets/counts; inspect and compare results rather than require saved counts.
python - "$O" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1]);a=json.loads((p/'comparison-separate.json').read_text()); assert len(a)==12 and all(x['ordered_equal'] and x['return_pairs_equal'] for x in a), a
PY
