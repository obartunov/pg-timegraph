# PGKG-B01 — Conditional Structural Knowledge

Status: LIMITED PASS, standalone prototype. 2026-12-14.

## Goal and provenance

Extend the existing PGKG with explicit control-flow and source predicates, preserving the distinction between static possibility, runtime observation and semantic obligation. The original implementation was inspected at `obartunov/pg-timegraph/experiments/TG-003/index-calls.c` and `build_pgkg.py`. It exports F/C/M/B records; it has no predicate/CFG export. This prototype is a sidecar, not a patch to that repository.

Fixture is an independent, reduced model of the WAL-action condition in `obartunov/pg-genie` commit `9b9dfd0`, `src/backend/access/gin/gindatapage.c`, near line 1853. Enum names and structures are simplified; the call to `record_action` is synthetic. No PostgreSQL server or actual WAL is exercised.

## Reproduction

Requires clang, llvm-profdata, llvm-cov (matching versions), Python 3 and bash. Run `./reproduce.sh` in this directory. The supplied evidence was generated with Clang 17.0.0. Two builds (-O0 and -O2), four independent executions per build. All eight executions and both verification runs passed.

* `fixture.c`: controlled program with one three-atom short-circuit IF.
* `extract.py`: AST JSON source predicate extractor and raw analyzer CFG parser. Joins LLVM source coverage by exact predicate range and function name. Unmatched/ambiguous observations are null, not zero.
* `verify.py`: checks expected per-case true/false counts, three conditional CFG blocks, one call site in decide, and graph inventory.
* `O0/graph.json`, `O2/graph.json`: exported graph and per-case observations.
* `O0/case*.json`, `O2/case*.json`: raw LLVM coverage export.
* `cfg.txt`: raw Clang CFG dump.
* `verification.log`, `frida-install.log`: actual command outputs.

## Findings

The selected function contains 7 CFG blocks including entry/exit, 3 conditional blocks, 1 call site. Three predicate atoms all map to LLVM branch counters. Four cases distinguish true, false and not evaluated (0/0). Results match at O0 and O2; this is **source** coverage, not machine branch equivalence. The complete fixture includes 3 functions, 5 call sites, 6 predicate atoms. Coverage does not establish a general execution ordering; ordering in this one-call fixture follows from its short-circuit semantics and known inputs.

## Integration design and limits

PGKG node IDs must remain unchanged. Production sidecar should join the original function records using exact normalized repository path, USR, function source location, source hash and selected compile configuration. This prototype provides a candidate file/location/name key, not a verified join to existing node IDs. Do not equate CFG block IDs across builds. Source predicates and CFG are emitted separately; automatic predicate-to-CFG-edge binding remains open. Predicate dependencies are syntactic references, not alias-aware dataflow or inferred invariants. Non-IF constructs are reported as unsupported by the predicate exporter, and raw CFG is retained. Macro conditions are not resolved. No full PostgreSQL translation units were parsed.

Frida Python module absent; pip download returned no matching distribution in this environment. No Stalker run, dynamic basic-block trace or DWARF alignment is claimed. LLVM coverage is an independent source-level control, not a Frida replacement. Stalker experiment should use the same local owned fixture first, preserve executable build identity and ordered block observations, compare to independently measured source coverage, and report unmapped or ambiguous relations. Do not treat compilation/translation events as evidence of actual execution. Optimized code may merge or eliminate source branches. No changes were made to GitHub or PostgreSQL.

## Gate

R0 PARTIAL: existing exporter inspected, full exact-build reconstruction not done.
R1/R2 PASS (fixture): distinguishes short-circuit outcomes with a static call graph.
R3 PARTIAL: standalone prototype, not integrated.
R4/R6 OPEN: no independent external review; Frida unavailable.
R8 LOCAL: reproducible package and evidence.

Next gate: real PGKG sidecar on a selected PostgreSQL translation unit, precise AST-to-CFG join, then Frida machine-block observations with DWARF mapping. Keep Genie optimization HOLD; this experiment does not close COG.
