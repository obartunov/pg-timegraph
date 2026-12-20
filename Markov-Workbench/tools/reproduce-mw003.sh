#!/usr/bin/env bash
# Открытый контроль MW-003. Материалы прошлых этапов не переписываются.
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d "${TMPDIR:-/tmp}/mw003.XXXXXXXX")
out=$(cd "$out" && pwd)
echo "Results: $out"
unset PYTHONOPTIMIZE
sha256sum --quiet -c work/MW-002/runs/01/accepted.sha256
sha256sum --quiet -c work/MW-002/MW002-SHA256SUMS
sha256sum --quiet -c work/MW-003/MW003-SHA256SUMS
(
    cd work/MW-003
    sha256sum --quiet -c runs/01/before.sha256
    sha256sum --quiet -c ../../reviews/mw003/core.sha256
    python3 -B replay.py "$out/clients" --browser
    for result in runs/04/*.json; do
        cmp "$result" "$out/clients/${result##*/}"
    done
    echo 'PASS MW-003 Python CLI Web'
    python3 -B audit.py "$out/exhaust"
    cmp runs/02/matrix.json "$out/exhaust/matrix.json"
    cmp runs/02/sizes.json "$out/exhaust/sizes.json"
    echo 'PASS MW-003 matrix and sizes'
)
(
    cd reviews/mw003
    sha256sum --quiet -c SHA256SUMS
    python3 -I -B check.py
    python3 -B probe.py
    python3 -B horizon.py
)
echo 'PASS MW-003 replay and controls'
