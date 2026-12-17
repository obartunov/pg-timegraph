#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p demo

python3 -m unittest discover -s tests -v 2>&1 | tee demo/test.log
(
  cd examples/PGKG-B01
  python3 verify.py O0/graph.json
  python3 verify.py O2/graph.json
  cmp O0/graph.json O2/graph.json
  printf 'O0/O2 exported graphs identical (source-level observations)\n'
) 2>&1 | tee demo/pgkg-static-verification.log
(
  cd examples/PGKG-B01
  python3 verify_runtime.py
) 2>&1 | tee demo/pgkg-runtime-verification.log
(
  cd experiments/PGKG-B02
  python3 verify.py
) 2>&1 | tee demo/pgkg-b02-verification.log

python3 examples/build_demo.py
python3 examples/build_b02_demo.py
python3 -m timegraph verify demo/timegraph.db \
  --evidence-root examples/PGKG-B01 > demo/verification.json
python3 -m timegraph summary demo/timegraph.db > demo/summary.json
python3 -m timegraph recheck demo/timegraph.db \
  change:demo:patch-without-restart > demo/recheck.json
python3 -m timegraph diff-config demo/timegraph.db \
  config:demo:provenance:a config:demo:provenance:b > demo/config-diff.json
python3 -m timegraph why demo/timegraph.db \
  assessment:runtime-o0-case0-main-decide:initial > demo/why-runtime.json
python3 -m timegraph verify demo/b02-timegraph.db \
  --b02-evidence-root experiments/PGKG-B02/evidence > demo/b02-verification.json
python3 -m timegraph summary demo/b02-timegraph.db > demo/b02-summary.json
python3 -m timegraph recheck demo/b02-timegraph.db \
  change:pgkg-b02:synthetic-target-patch-without-rebuild > demo/b02-recheck.json
python3 -m timegraph why demo/b02-timegraph.db \
  assessment:pgkg-b02:additems-recompress:observed:k0 > demo/b02-why-runtime.json
(
  cd experiments/PGKG-B03
  python3 verify.py
) 2>&1 | tee demo/b03-independent-verification.log
python3 -m timegraph summary demo/b03-timegraph.db > demo/b03-summary.json
for experiment in PGKG-D01 PGKG-D02 PGKG-D03 PGKG-D04 PGKG-D05; do
  lower=$(printf '%s' "$experiment" | tr 'A-Z' 'a-z' | cut -d- -f2)
  (
    cd "experiments/$experiment"
    python3 verify.py
  ) 2>&1 | tee "demo/${lower}-independent-verification.log"
  python3 -m timegraph summary "demo/${lower}-timegraph.db" > "demo/${lower}-summary.json"
done
(
  cd experiments/PGKG-D05
  python3 verify_violation.py
) 2>&1 | tee demo/d05-violation-independent-verification.log

printf 'TimeGraph reproduction passed. B01: demo/report.json; B02: demo/b02-report.json; B03: demo/b03-report.json; Discovery: demo/d05-violation-report.json\n'
