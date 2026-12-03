#!/usr/bin/env bash
# Read-only source indexing and saved trace join. No database server starts.
# Usage: bash reproduce.sh /path/pg-dev-kit-f03a0f8-full.tar.gz /path/TG-002.zip /path/old-Explorer.zip /empty/workdir
set -euo pipefail
KIT_ARCHIVE=$(realpath "$1"); TG=$(realpath "$2"); EXPLORER=$(realpath "$3"); W=$(realpath -m "$4"); HERE=$(cd "$(dirname "$0")" && pwd)
[[ ! -e "$W" ]] || { echo 'workdir must not exist'; exit 2; }
printf '%s  %s\n' 4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9 "$KIT_ARCHIVE" 90624711be26a31b777d0a1969ec1fe8dda78b2c2d709abf9f890219a82ab2e4 "$TG" 39ffe2cbc697b86c205e3f0a83a1cf172e50039c4740773cea6e688c15d0c8c1 "$EXPLORER" | sha256sum -c -
mkdir -p "$W"/{tools,tg002,explorer,result}; tar xzf "$KIT_ARCHIVE" -C "$W"; unzip -q "$TG" -d "$W/tg002"; unzip -q "$EXPLORER" -d "$W/explorer"; K="$W/pg-dev-kit"; R="$W/result"
(cd "$W/tg002"; sha256sum -c SHA256SUMS); (cd "$W/explorer"; sha256sum -c SHA256SUMS); (cd "$K"; sha256sum -c deb/SHA256SUMS; for f in deb/*.deb; do dpkg-deb -x "$f" "$W/tools"; done)
export BISON_PKGDATADIR="$W/tools/usr/share/bison"
opts=(BISON="$W/tools/usr/bin/bison" FLEX="$W/tools/usr/bin/flex" abs_top_builddir="$K/src" abs_top_srcdir="$K/src")
make -C "$K/src/src/backend" -j4 "${opts[@]}" generated-headers
for d in bootstrap parser replication utils/misc utils/adt; do case $d in bootstrap) targets='bootparse.c bootscanner.c';; parser) targets='scan.c';; replication) targets='repl_gram.c repl_scanner.c syncrep_gram.c syncrep_scanner.c';; utils/misc) targets='guc-file.c';; utils/adt) targets='jsonpath_scan.c';; esac; make -C "$K/src/src/backend/$d" -j4 "${opts[@]}" $targets; done
make -C "$K/src/src/pl/plpgsql/src" -j4 "${opts[@]}" pl_gram.c pl_reserved_kwlist_d.h pl_unreserved_kwlist_d.h plerrcodes.h
make -C "$K/src/src/common" "${opts[@]}" kwlist_d.h
make -C "$K/src/src/port" "${opts[@]}" pg_config_paths.h
cc -O2 -Wall "$HERE/index-calls.c" -L/usr/local/swift/usr/lib -Wl,-rpath,/usr/local/swift/usr/lib -lclang -o "$W/index-calls"
for start in 0 250 500 750 1000; do python "$HERE/scan.py" "$K" "$W/index-calls" "$W/scan" --jobs 4 --start "$start" --count 250; done
python "$HERE/build_pgkg.py" "$W/scan" "$K" "$R"
python "$HERE/join_traces.py" "$R" "$K" "$W/tg002"
cp "$HERE/pgkg-panel.html" "$HERE/pgkg-ui.js" "$R/"
python "$HERE/build_explorer.py" "$R" "$W/explorer/Query-Timegraph-Explorer.html" "$W/Query-Timegraph-PGKG.html"
node "$HERE/test_explorer.js" "$W/Query-Timegraph-PGKG.html"
