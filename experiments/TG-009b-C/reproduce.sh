#!/bin/bash
# Fresh dedicated synthetic lab, normal non-root owner. Baseline binary must match TG-003.
set -euo pipefail
[ "$(id -u)" != 0 ]; [ "$#" = 3 ]
R=$(cd "$(dirname "$0")" && pwd); K=$(realpath "$1"); W=$(realpath "$2"); L=$(realpath -m "$3"); [ ! -e "$L" ]; umask 077
printf '%s  %s\n' 4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9 "$K" | sha256sum -c -
printf '%s  %s\n' 472d0d0c14632f96a3707fe535b411a5b16134d0943f9acec82a6eb15e1203a3 "$W" | sha256sum -c -
mkdir -p "$L"; tar -xzf "$K" -C "$L"; D=$L/pg-dev-kit; P=$D/install/bin
mkdir -p "$L/socket" "$L/results/return-values" "$L/pylib"
printf '%s  %s\n' 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd "$P/postgres" | sha256sum -c -
python -m pip install --no-deps --no-index --target "$L/pylib" "$W"
"$P/initdb" -D "$L/data" -A trust --no-locale -E UTF8 > "$L/results/initdb.log" 2>&1
trap 'if [ -f "$L/data/postmaster.pid" ]; then "$P/pg_ctl" -D "$L/data" -m fast -w stop; fi' EXIT
"$P/pg_ctl" -D "$L/data" -l "$L/results/server.log" -o "-k $L/socket -p 55911 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0 -c synchronous_commit=on -c unix_socket_permissions=0700" -w start
export PYTHONPATH="$L/pylib:$R/../TG-007/frida-diagnostic" PQLAB_LIBPQ="$D/install/lib/libpq.so" PQLAB_DSN="host=$L/socket port=55911 user=$(id -un) dbname=postgres connect_timeout=5" TG_C_BIN="$P" TG_C_DATA="$L/data" TG_C_OUT="$L/results"
python "$R/mvcc_wal.py" > "$L/results/run.log"
python "$R/frida_contrast.py" > "$L/results/frida-run.log"
TG_C_OUT="$L/results/return-values" TG_C_CAPTURE="$R/capture-bool.js" python "$R/frida_contrast.py" > "$L/results/return-values/run.log"
