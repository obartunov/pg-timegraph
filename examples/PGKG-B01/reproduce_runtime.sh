#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
CC="${CC:-cc}"
BUILD_ROOT="${PGKG_BUILD_DIR:-runtime}"
OUT_ROOT="${PGKG_RUNTIME_OUT:-runtime}"
"$PYTHON" -c 'import frida; import elftools'
for opt in 0 2; do
  build_dir="$BUILD_ROOT/O$opt"
  out_dir="$OUT_ROOT/O$opt"
  mkdir -p "$build_dir" "$out_dir"
  binary="$build_dir/fixture"
  build_command="$CC -O$opt -g -fPIE -pie -fno-inline -fno-omit-frame-pointer fixture.c -o $binary"
  "$CC" "-O$opt" -g -fPIE -pie -fno-inline -fno-omit-frame-pointer fixture.c -o "$binary"
  for i in 0 1 2 3; do
    args=()
    for ((j=0; j<i; j++)); do args+=(x); done
    "$PYTHON" runtime_trace.py \
      --binary "$binary" --source fixture.c --graph "O$opt/graph.json" \
      --case "case$i" --out "$out_dir/case$i-runtime.json" \
      --build-command "$build_command" -- "${args[@]}"
  done
done
"$PYTHON" runtime_merge.py "$OUT_ROOT" "$OUT_ROOT/graph.json"
"$PYTHON" verify.py O0/graph.json
"$PYTHON" verify.py O2/graph.json
"$PYTHON" verify_runtime.py "$OUT_ROOT"
