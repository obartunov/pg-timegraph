#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
for opt in 0 2; do
  dir="O$opt"; mkdir -p "$dir"
  clang -O"$opt" -g -fprofile-instr-generate -fcoverage-mapping fixture.c -o "$dir/fixture"
  for i in 0 1 2 3; do
    args=(); for ((j=0;j<i;j++)); do args+=(x); done
    LLVM_PROFILE_FILE="$dir/case$i.profraw" "$dir/fixture" "${args[@]}"
    llvm-profdata merge -sparse "$dir/case$i.profraw" -o "$dir/case$i.profdata"
    llvm-cov export "$dir/fixture" -instr-profile="$dir/case$i.profdata" > "$dir/case$i.json"
  done
  python3 extract.py fixture.c --coverage "$dir"/case{0,1,2,3}.json --out "$dir/graph.json"
  python3 verify.py "$dir/graph.json"
done

if [[ "${PGKG_WITH_FRIDA:-0}" == "1" ]]; then
  bash reproduce_runtime.sh
fi
