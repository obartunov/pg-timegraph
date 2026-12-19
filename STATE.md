# TG-009a — paired libpq binary transport

Date: 2026-12-03. Scoped SUCCESS for transport parity and transfer latency. Exact statement scope, worker and transaction identity, chunked persistence, broader instrumentation and native semantic probes remain OPEN. No index work or production patch.

## R0/R1

Same existing TG-008 instrumented build, SHA256 `a94f634ee06a9ef8a07d760df3bc6db53b77c93284bb641f30c3307b16b48ff0`, control module `88c5b980078ce15c531566bfee35cbbb8707710ee98ce7cf66c2ffebba6494ed`; verified against TG-008 manifest. Fresh non-root isolated synthetic cluster, private Unix socket, TCP off, autovacuum/JIT/parallel gather off. No rebuild or external download. Existing recorder unchanged. Uses TG-007 independently expected SQL results and TG-008 numeric/big SUM fixtures.

## R2/R3

`transport.py` uses synchronous PQexecParams with resultFormat=0/1 and length-aware copying. Freeze one capture with tg008_stop, export same unchanged buffer twice in randomized order; verify exact byte equality, header, loss/error counts, timestamp order, event kinds and LIFO nesting. Seven query families, 5 warmup + 50 measured pairs per family, 385 exact equality checks and 700 measured exports. SQL results checked independently; overflow test retains 5, loses 24607, binary and text equal; restart capture succeeds. Preserve 8 raw example buffers, SHA256, timing samples and run logs. Warm single connection; export measurement includes stop SQL, transfer/copy, hex decode for text, excludes separate validation. Both modes use same libpq API; second fetch may be warmer, randomized order. No wire capture; value_bytes excludes protocol framing. Explicit capture boundary remains TG-008's, not exact statement scope. No concurrent or cold measurements, no Frida rerun. No claim of production TPS.

| case | events | binary value bytes | text export us | binary export us | binary validation us |
|---|---:|---:|---:|---:|---:|
| point | 16 | 568 | 57.482 | 55.309 | 3.581 |
| seq_aggregate | 132 | 4280 | 99.991 | 62.234 | 19.230 |
| group_sort | 484 | 15544 | 173.012 | 113.041 | 65.354 |
| hash_join | 420 | 13496 | 169.351 | 118.023 | 57.222 |
| native_sum_null | 66 | 2168 | 79.906 | 59.000 | 10.091 |
| numeric | 3030 | 97016 | 819.258 | 400.356 | 427.742 |
| big_sum | 24612 | 787640 | 3099.228 | 1104.845 | 3306.136 |

Large SUM median query wall time 1143.583 us; transfer speedup 2.805x; validation is now the largest of these separately timed steps. Do not equate ratio of medians to median whole cycle. End-to-end storage/graph join not measured. Server stopped normally. `run.sh` executed; requires TG-008 build/control and a new lab directory. Raw timings, controls and SHA256 manifest in results/ and SHA256SUMS.

## NEXT

TG-009b: exact lifecycle and statement/transaction/worker identity, explicit completion/error/loss semantics; then bounded chunks, versioned IDs, native validation, append-only persistence and cached graph join. Verify expanded probe frontier against separate Frida runs; native semantic contrasts, historical releases and learning gates remain OPEN. Index selection stays deferred.

## Continuity

Previous completed TG-008 checkpoint: local commit `d1748669bbb0bb7c1a1b1c678dda0f25af46a1b8`, see `experiments/TG-008/STATE.md`. TG-001–007 preserved. Direct network Git operation from container currently fails DNS lookup for github.com. GitHub connector can read main; full data transfer not yet verified. Preserve exact local history until publication confirmed. Publication rule: `docs/GIT-WORKFLOW.md`.

## 2026-12-05 — TG-009b gate A
Scoped SUCCESS: independent per-backend append-only transaction-terminal journal on original f03a0f8 server. See experiments/TG-009b/STATE.md, raw results, code and SHA256SUMS. Local gate commit 243ffa34c51e598204056577aacb68103472f409. COMMIT, ROLLBACK, runtime ERROR 22012, overflow, next capture, torn tail and immediate cluster stop/recovery tested. 300 measured journal-mode SQL outcome+phase observations, 1800 hook events, zero loss for that corpus, separate same-build Frida 6-event reference. 1750.58 observations/s query-only, 1353.98/s conservative serial estimate incl validation+graph join. TG-009b overall OPEN: actual TG-008 native compiler recorder integration, exact statement and worker identity, completeness, crash durability, semantic probes. No libpq optimization/index work. Remote at R0 c1abcef89d70e15d19e6a61562ef5bf10b3263f0; exact local history diverges, direct DNS unavailable. Publication remains PARTIAL unless verified separately; no force push. Prior HOLD unchanged.

## 2026-12-05 — TG-009b/B
Scoped SUCCESS for server journal integration with unchanged TG-008 native recorder; full SQL coverage RED. New f03a0f8 selective build aa861c6f526f1549003c316f3a72d60e22021ebf700874ec917a95f7cb5963ea, module 48f771f7ad416e1476f724fa9ff8b191e0a0f767cd91ceda06c371ce67640c83. 12/12 executor suffixes exact vs separate native+Frida traces; 2 full SQL counterexamples (4 planner, 16 numeric-input prefix events). 100 oracle+PGKG observations, 94,720 events, 257.324/s measured dedicated serial cycle, 44/44 offsets mapped. CRC, rollback, 22012, overflow, nested/savepoint disqualification, two overlapping backends, open capture after immediate shutdown/recovery tested. Full lifecycle and semantic variant gates OPEN. See experiments/TG-009b-B/STATE.md and obligations.json. NEXT C: exact SQL lifecycle attribution (parse/bind/execute, cache, portals, utility/error), then independently verified semantic obligations. No libpq/index work; prior HOLD unchanged. R8 remote at R0 71c19b916d645cc330319063e8ebeddd932ad8f9; exact local history and raw evidence remain authoritative until remote completeness independently verified.

## R8 — content reconciliation verified, 2026-12-05
Canonical GitHub main advanced without force from 71c19b916d645cc330319063e8ebeddd932ad8f9 to f49073c56468bce49bc8a4c3afa4dfd071f5c7ed. All 218 local changed paths from common 6d45c7c4ec8d1bcfd8bbbd594f58c0aa76d4ca15 imported in 23 groups, each remote Git tree SHA exactly matched the independently computed local cumulative tree. Remote-only docs/HANDOFF-20261204.md preserved in group 24; verified union tree 0139512d3a3047cdfad58979eb6ca45922367bb5. Read-back confirmed exact 219 changed paths, no missing or extra paths, and exact SHA of all four experimental manifests and selected large raw journal/Frida blobs. Full raw evidence and source content now on GitHub; old PARTIAL content-publication status superseded. Original local commit ancestry (not reconstructed as identical commit objects by the supported API) is preserved in verified Library /pg-timegraph-TG-009b-B-full.gitbundle, local HEAD 64fdbac9bcca59ff3c27d308dff579f0f1d5a9c9, SHA256 cd7919d6d5ec9224e62c7b4cd6be4da535bec2d7279adb6e264af1dc649aca4d. Direct Git transport still fails DNS; the supported Git object API sufficed for exact content reconciliation. Local backup and canonical remote have different commit IDs; compare tree/content, do not force refs or redo experiments. For R0 next session use remote canonical STATE and the exact saved local bundle; preserve both histories. NEXT and HOLD unchanged.


## 2026-12-05 — scope clarification (conceptual, no new runtime)

Read [GOALS.md](GOALS.md) first. User reaffirmed that PostgreSQL-wide semantic obligations, including transactions, MVCC and WAL, are the goal for Slonik; planner/executor and SQL lifecycle are probes, not the scope. TG-009b/C should test semantic distinguishability of histories, including object versions and causal relations, across distinct subsystems. Existing B results, source/build baselines, evidence and HOLD remain unchanged. New model hypotheses OPEN; no environment restoration or runtime validation claimed in this documentation checkpoint. Next execution requires R0.

## 2026-12-05 — TG-009b/C1

Scoped SUCCESS on the exact original f03a0f8 binary (64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd, matching PGKG): 4 independent SQL/WAL cases and 8 separately traced cases, 16 complete capture windows. RC commit/rollback reader projections collide even including normalized continuation offsets and entry-pairs (26 events), but SQL values differ (20 vs 10). Adding three boolean function outcomes resolves RC contrast, not RR commit/rollback (16 events, same values and outcomes, different writer status). WAL insertion/flush distinction observed: 112 bytes inserted for all four cases; flush covers both commits but not the two aborts at observation time. Explicit checkpoint enables decoding. Initial overly strong abort oracle refuted and preserved. Read-only reader has no ordinary xid. See experiments/TG-009b-C/STATE.md, code, raw traces, WAL and manifest. Existing HOLD unchanged. Original runtime restored; old selective compiler build restoration is incomplete (171 backend objects, no active build). No unified native journal/causal graph or new performance claim. NEXT C2: test semantic object/occurrence identity and cross-backend relations for a correlated MVCC history, followed by WAL page-write and recovery; complete recorder rebuild before native-journal parity. No libpq/index work.


## 2026-12-05 — TG-009b/C2 (R8 PARTIAL, checkpoint only)

Scoped SUCCESS for restricted SQL/page/WAL correlation, 24/24 histories, 600 completed commands, 1016 relation instances (observed/derived/client-order distinguished), 21 evidence mutation controls; corrected clean reproduction PASS. Exact f03a0f8 baseline binary SHA256 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd. UPDATE 10->10 distinguishes physical version from payload. Original model RED: same-XID order does not imply global WAL adjacency. First fresh run has HOT_UPDATE XID 668 LSN 0/01803620, four Heap2 PRUNE_ON_ACCESS records XID=0 at 0/01803668, 0/018036A0, 0/018036F0, 0/01803728, COMMIT XID 668 LSN 0/01803760 with prev 0/01803728. Source xlogrecord.h:45 defines xl_prev as previous record in log. Corrected model validates unfiltered chain separately from writer membership. Same contrast reproduced on third fresh cluster. No new native trace or instrumented build restoration claimed. No physical snapshot identity, internal visibility decision, page-write, power-loss, or general MVCC proof. Existing HOLD unchanged. NEXT page-modification/WAL-insert/flush/page-write distinction, then VACUUM/recovery. GOALS.md governs scope.

Publication: direct Git DNS unavailable; Library upload failed twice with container_session_expired. Exact local commit c26e825abb43b78a65985071ae254229ef98f6f8, tree e79133d03f37ac580d09d4be1a9d0b81161a8fe1, full bundle pg-timegraph-TG-009b-C2-full.gitbundle SHA256 72de55a9d9be19bd9ce1816aca3b5acfa865b94d375909969a4afa4a3335e795, verified locally. Full evidence (128 changed paths) NOT published or confirmed in Library. This text checkpoint does not replace raw evidence. Recover exact bundle and reconcile with remote checkpoint without force; only after read-back and manifest validation classify full publication SUCCESS. Do not silently repeat settled runtime cases as substitutes for missing evidence.

## 2026-12-19 — C2 evidence recovered, PGKG-B01 and TREFOR-000a–h imported

This entry supersedes the publication gap recorded above. The full C2 bundle was recovered with SHA-256 72de55a9d9be19bd9ce1816aca3b5acfa865b94d375909969a4afa4a3335e795. Its parent experiments tree matches the one in GitHub checkpoint 1a569a6c13b102c67b7b923d6553eac25eaa7f45. The [127-file C2 directory](experiments/TG-009b-C2/) is the exact subtree c050e1dcedf7ff06a17c8c482f620883f7e6e9fb of local c26e825abb43b78a65985071ae254229ef98f6f8. The GitHub checkpoint and its history are retained. The collection imports the evidence, without representing the local commit as upstream history. Verified all 126 C2 manifest entries, 24 saved histories and 21 negative controls. The verifier regenerates formatted JSON, compared by value in isolated copies. Original bytes remain unchanged.

[PGKG-B01](experiments/PGKG-B01/) is a separate fixture with O0/O2 coverage checks. [TREFOR-000](experiments/TREFOR-000/) contains ten original packages with extracted sources and evidence. See [the collection verifier](experiments/verify_20261219.py) for offline replay. These are research snapshots, not a production patch. Existing HOLD and TG-009b research priorities are unchanged. No Slonik model comparison has been run.

## 2026-12-19 — preserve the Trefor compiler used for the experiments

[OpenStella/trefor](third_party/OpenStella/) is a complete, unmodified upstream directory from 6c6ad649a9987595da7fc57e735f640c5375e329 with its root license alongside. The original 39-file subtree has Git ID 999915e2820819f2a46ac451508f23b086213dcb. Built C Trefor 5.2.3 on Linux with GCC 14.2 and checked 22 inputs (10 distinct contents). All 72 deterministic output files matched byte for byte, including C and node maps. This verifies regeneration, not identity of the historical executable. Original experiment archives remain unchanged. See [the standalone regeneration check](experiments/verify_trefor.py).

## 2026-12-19 — TimeGraph MVP integration and PGKG-B02 rollback

The integrated tree combines main at 109b879 with the three original commits ending at e370a45. All 3863 paths survived, with only .gitignore combined. The original [semantic snapshot](experiments/PGKG-B02-Semantic/) retains its original static assessment. The [runtime audit](experiments/PGKG-B02-audit/) adds independent measurements from PostgreSQL 20devel f03a0f8 with two PGXS builds of hstore. No core rebuild or new native probes.

The K-only reader matched Seq Scan across all 318 cases on each of the original, mixed and rebuilt indexes. Reverting the reader lost matches in 132 queries on each of the mixed and K-only rebuilt indexes, all for @>. Rebuilding with the original library restored agreement. [Rollback witness and recovery](experiments/PGKG-B02-audit/ROLLBACK.md) and [machine-readable results](experiments/PGKG-B02-audit/rollback.json). Check both directions after writes and after REINDEX. Preserve prior HOLD entries and research priorities.
