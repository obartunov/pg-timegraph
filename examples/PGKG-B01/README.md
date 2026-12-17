# PGKG-B01 — Conditional Structural Knowledge

Status: LIMITED PASS for the static prototype; RUNTIME FIXTURE PASS for the owned Frida sidecar. Static evidence: 2026-12-14; runtime evidence: 2026-12-15. No PostgreSQL execution is claimed.

## Goal and provenance

Extend the existing PGKG with explicit control-flow and source predicates, preserving the distinction between static possibility, runtime observation and semantic obligation. The original implementation was inspected at `obartunov/pg-timegraph/experiments/TG-003/index-calls.c` and `build_pgkg.py`. It exports F/C/M/B records; it has no predicate/CFG export. This prototype is a sidecar, not a patch to that repository.

Fixture is an independent, reduced model of the WAL-action condition in `obartunov/pg-genie` commit `9b9dfd0`, `src/backend/access/gin/gindatapage.c`, near line 1853. Enum names and structures are simplified; the call to `record_action` is synthetic. No PostgreSQL server or actual WAL is exercised.

## Reproduction

Static reproduction requires clang, llvm-profdata, llvm-cov (matching versions), Python 3 and bash. Run `bash reproduce.sh` in this directory. The supplied static evidence was generated with Clang 17.0.0. Two builds (-O0 and -O2), four independent executions per build. All eight executions and both verification runs passed.

Runtime reproduction additionally requires a native Linux C compiler, objdump and the packages in `requirements-runtime.txt`. Install them into the selected Python environment, then run `bash reproduce_runtime.sh`. `PGKG_WITH_FRIDA=1 bash reproduce.sh` runs both contours. `PGKG_BUILD_DIR` can select a separate executable build directory; `PGKG_RUNTIME_OUT` selects the evidence output directory.

The supplied runtime evidence was collected with GCC 12.2.0, Frida 17.31.1 and pyelftools 0.33. Runtime builds use `-g -fPIE -pie -fno-inline -fno-omit-frame-pointer`. `-fno-inline` deliberately preserves a function boundary for the observation scope. An unconstrained GCC `-O2` probe reduced `main` to `xor eax,eax; ret`; that binary cannot provide an equivalent source-path observation and is not silently substituted for the recorded runtime builds.

* `fixture.c`: controlled program with one three-atom short-circuit IF.
* `extract.py`: AST JSON source predicate extractor and raw analyzer CFG parser. Joins LLVM source coverage by exact predicate range and function name. Unmatched/ambiguous observations are null, not zero.
* `verify.py`: checks expected per-case true/false counts, three conditional CFG blocks, one call site in decide, and graph inventory.
* `O0/graph.json`, `O2/graph.json`: exported graph and per-case observations.
* `O0/case*.json`, `O2/case*.json`: raw LLVM coverage export.
* `cfg.txt`: raw Clang CFG dump.
* `frida_agent.js`: Stalker execution `block`/`call` capture on the main thread; `compile` events are not used.
* `runtime_trace.py`: one-case runtime sidecar with executable SHA-256, ELF build-id, ordered events, dynamic calls and DWARF relations.
* `runtime_merge.py`: merged build-specific function/block graph with per-case provenance.
* `verify_runtime.py`, `reproduce_runtime.sh`: runtime checks and reproduction.
* `runtime/O*/case*-runtime.json`: eight actual runtime traces; `runtime/graph.json`: merged runtime graph.
* `verification.log`, `frida-install.log`: original static-era command outputs; `runtime-verification.log`: actual runtime verification output.

## Findings

The selected function contains 7 CFG blocks including entry/exit, 3 conditional blocks, 1 call site. Three predicate atoms all map to LLVM branch counters. Four cases distinguish true, false and not evaluated (0/0). Results match at O0 and O2; this is **source** coverage, not machine branch equivalence. The complete fixture includes 3 functions, 5 call sites, 6 predicate atoms. Coverage does not establish a general execution ordering; ordering in this one-call fixture follows from its short-circuit semantics and known inputs.

Frida adds actual ordered execution observations. All eight runs contain one observed `main -> decide` call and four distinct `decide` machine-block paths per optimization. GCC O0 additionally observes `decide -> record_action` in all four cases; GCC O2 removes that empty static call. The merged graph has 2 build identities, 5 build-specific function nodes, 33 machine-block nodes and 3 observed call edges. `NEXT_OBSERVED_IN_MODULE` records ordering only: it is not asserted to be a direct machine CFG edge, because non-module execution and returns are not exported as a whole-system trace.

DWARF line/column information provides source relations, not automatic branch truth values. At O0 some blocks map uniquely to predicate atoms. At O2 the observed conditional blocks map to the enclosing condition group through locations at `&&`; individual atom assignment remains unmapped. The first atom can also share a block whose DWARF start is the function declaration. These are retained as limits rather than repaired by fuzzy matching. LLVM source coverage remains the independent atom-level control.

## Integration design and limits

PGKG node IDs must remain unchanged. Production sidecar should join the original function records using exact normalized repository path, USR, function source location, source hash and selected compile configuration. This prototype provides a candidate file/location/name key, not a verified join to existing node IDs. Do not equate CFG block IDs across builds. Source predicates and CFG are emitted separately; automatic predicate-to-CFG-edge binding remains open. Predicate dependencies are syntactic references, not alias-aware dataflow or inferred invariants. Non-IF constructs are reported as unsupported by the predicate exporter, and raw CFG is retained. Macro conditions are not resolved. No full PostgreSQL translation units were parsed.

The original Frida installation failure is retained in `frida-install.log`; the current runtime contour was actually executed with Frida 17.31.1. Stalker `block` and `call` are execution events. Compilation/translation events are not enabled or treated as execution evidence. Runtime sidecars preserve executable SHA-256, ELF build-id, module load base, per-case ordered events and static-graph/source hashes. Runtime observations and LLVM coverage are independent evidence layers; neither is used to fabricate the other.

The Frida prototype covers one owned fixture process, its main thread from `main` entry to return, and blocks in the main module plus calls touching that module. It does not yet cover PostgreSQL workers, threads, signals, forked backends, shared libraries or a whole-system event stream. JavaScript-side parsed event batches are adequate for this small fixture but are not a proven high-throughput PostgreSQL transport. Machine block IDs are local to an exact build and are not Clang analyzer CFG IDs. DWARF predicate relations can be unique, line-only, group-only, ambiguous or unmapped; optimized code may merge or eliminate source branches. No changes were made to GitHub or PostgreSQL.

## Gate

R0 PARTIAL: existing exporter inspected, full exact-build reconstruction not done.
R1/R2 PASS (fixture): distinguishes short-circuit outcomes with a static call graph.
R3 PARTIAL: standalone prototype, not integrated.
R4/R6 PARTIAL: Frida machine-block and call observations pass on the owned fixture; independent external review and actual PostgreSQL execution remain open.
R8 LOCAL: reproducible static and runtime packages with evidence.

Next gate: real PGKG sidecar on a selected PostgreSQL translation unit and precise AST-to-CFG join, followed by Frida on a separately identified PostgreSQL build. That step needs explicit worker/thread scope, a bounded high-throughput event transport, exact build/DWARF alignment and runtime-to-source provenance. Keep Genie optimization HOLD; this experiment does not close COG.
