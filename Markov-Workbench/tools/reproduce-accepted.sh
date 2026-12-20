#!/usr/bin/env bash
# Открытый повтор. Сохраняем также неполные результаты при ошибке.
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d "${TMPDIR:-/tmp}/mw-replay.XXXXXXXX")
out=$(cd "$out" && pwd)
echo "Results: $out"
unset PYTHONOPTIMIZE

replay_stage() (
    cd "work/$1"
    (cd runs/04 && sha256sum --quiet -c SHA256SUMS)
    python3 -B replay.py "$out/$1" --browser
    for result in runs/04/*.json; do
        cmp "$result" "$out/$1/${result##*/}"
    done
    echo "PASS $1 JSON"
)

sha256sum --quiet -c work/MW-002/runs/01/accepted.sha256
sha256sum --quiet -c work/MW-002/MW002-SHA256SUMS
echo 'PASS MW-001 and MW-002 manifests'

replay_stage MW-001
(cd work/MW-001 && python3 -B check_tour.py)
(
    cd reviews/control-01
    sha256sum --quiet -c SHA256SUMS
    python3 -I -B replay.py
    python3 -I -B compare.py
    python3 -I -B labels.py
)
(
    cd reviews/control-02
    sha256sum --quiet -c SHA256SUMS
    python3 -I -B repeat.py
    python3 -I -B labels.py
)
echo 'PASS MW-001 replay and controls'

replay_stage MW-002
(
    cd reviews/mw002
    sha256sum --quiet -c SHA256SUMS
    python3 -I -B audit.py
    python3 -I -B audit.py fixed.sha256
    python3 -I -B corroborate.py
)
echo 'PASS MW-002 replay and controls'
