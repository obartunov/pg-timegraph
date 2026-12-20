#!/usr/bin/env bash
# Open reproduction. Always keep the output directory, including failures.
set -euo pipefail
cd "$(dirname "$0")/.."
dest=$(mktemp -d "${TMPDIR:-/tmp}/mw003a.XXXXXXXX")
dest=$(cd "$dest" && pwd)
echo "Results: $dest"
unset PYTHONOPTIMIZE
sha256sum --quiet -c work/MW-003/MW003-SHA256SUMS
sha256sum --quiet -c work/MW-003a/MW003a-SHA256SUMS
(
    cd work/MW-003a
    sha256sum --quiet -c runs/03/core.sha256
    (cd ../MW-003a-v1 && sha256sum --quiet -c ../MW-003a/runs/01/core.sha256)
    python3 -B derive.py "$dest/contracts.json"
    cmp runs/03/contracts.json "$dest/contracts.json"
    python3 -B audit.py "$dest/grid"
    for f in runs/04/*; do
        name=${f##*/}
        cmp "runs/02/$name" "$f"
        case "$name" in
            *.gz) gzip -dc "$dest/grid/$name" > "$dest/$name.raw"
                  gzip -dc "$f" | cmp - "$dest/$name.raw" ;;
            *) cmp "$dest/grid/$name" "$f" ;;
        esac
    done
    python3 -B replay.py "$dest/clients" --browser
    for f in runs/05/*.json; do cmp "$f" "$dest/clients/${f##*/}"; done
    for f in python cli web; do
        gzip -dc "runs/05/$f.json.gz" | cmp - "$dest/clients/$f.json"
    done
    echo 'PASS MW-003a grid, refinement and three clients'
)
(
    cd reviews/mw003a
    sha256sum --quiet -c SHA256SUMS
    python3 -I -B verify.py
    python3 -I -B wire.py
    python3 -I -B verify.py --fixed
    python3 -I -B wire.py --fixed
    cmp grid.json grid-fixed.json
)
echo 'PASS MW-003a replay and independent checks'
