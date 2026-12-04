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

## Publication and continuity — PARTIAL

Canonical remote parent 6d45c7c4ec8d1bcfd8bbbd594f58c0aa76d4ca15 contains TG-001–007. TG-008 local commit d1748669bbb0bb7c1a1b1c678dda0f25af46a1b8; TG-009a local commit 94a1135d358de7520edb072e73a0c12979079ff5. Full local history verified with git fsck and git bundle verify. Exact incremental backup `pg-timegraph-TG-009a-backup.gitbundle` SHA256 `4e6f173e11f4c4a2215f46f0435e84d82e2d5dc87a21350de09b985e2627f657`, prerequisite 6d45c7c. Direct git ls-remote fails DNS lookup for github.com in container; connector reads and supports individual Git objects but does not ingest local bundle paths. This remote checkpoint publishes reports and a subset of source, not the full original commit trees or raw results. Full raw evidence remains in the verified local bundle. Do not classify R8 full publication as complete until the missing objects are transferred and independently verified; preserve original local commits, no force push. Existing TG-008 HOLD/NEXT gates remain open. See docs/GIT-WORKFLOW.md.

## 2026-12-04 — superseding NEXT and session handoff

User confirmed independent server-side binary journal; libpq remains diagnostic only. Follow docs/HANDOFF-20261204.md for exact restoration, critical gates, and publication reconciliation. No new runtime results. Full local backup restored and git fsck passed; both bundles saved in Library. R8 remains PARTIAL.

## 2026-12-05 — TG-009b gate A

2026-12-05. Scoped SUCCESS, overall TG-009b OPEN. Original f03a0f8 PostgreSQL 20devel debug/assert executable SHA256 64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd. Module SHA256 c2bc3e17956185f6c0725d57774bfc07e4baee3594a9ac927cd906efe5fb8e56. PGKG SHA256 965a5582a9afc170df9329ad57183481465bf86ba4637f5a72bd8517737b3912. Local gate commit 243ffa34c51e598204056577aacb68103472f409; local checkpoint 2d501340b9f9cc84c7a59ffa4d59e00c31a11caf. Incremental bundle SHA256 3579444ec855948fc678c8216318a55ba1841d99b88a8f2fc16502b6e3cfd22d, prerequisite 94a1135. Exact full original history restored, fsck passed; no re-download. Direct container GitHub DNS fails, original local commit not on remote. Library upload returned container_session_unavailable. This checkpoint publishes selected exact local files plus this report, not all raw artifacts or original history.
 
Verified local private non-root test: commit/rollback/error 22012, overflow 16 retained + 8 dropped, next transaction complete, no invented exit on runtime error. SQL sum 1 before and after overflow. Three truncated tails rejected. Immediate private cluster stop/restart: 304 previously written bytes unchanged, in-flight transaction not present in journal, SQL recovered sum 11. No fsync/power-loss claim. Per-transaction terminal append, 24 bytes/event, 80-byte header; no statement identity, worker coverage, complete-file marker or CRC. 
   
Separate Frida 17.28.0 on same original executable (not TG-008 rebuilt server) registered three standard executor hooks; six ordered events matched the journal pattern for SUM 1..4096=8390656. Source phase associations to PGKG nodes 4641, 4643, 4647, not proven native call edges. Benchmark 900 measurements across 6 sessions sequentially, 300 per mode. Mode 0 median 523.315 us, mode 1 539.7745 us, mode 2 529.875 us. 300 verified journal query observations, 1800 hook events, zero lost; 71840 journal bytes including warmups. 1750.58 observations/s using summed measured journal-mode query latency; conservative serial estimate 1353.98/s including 4.527 ms validation and 45.670 ms cold graph join. Not sustained TPS, no CPU-only or storage-durability measure. No claim that raw phase events prove a semantic invariant.
 
NEXT: integrate existing TG-008 native compiler recorder with binary journal; exact statement/transaction/worker lifecycle, chunk completeness and losses; separate same-build Frida check, semantic obligations and concurrent tests. Prior HOLD unchanged, no libpq or index work. Simulated same-context review: clean EOF is insufficient to establish completeness; process crash can lose in-flight buffer; no independent human review. Preserve complete local history and raw evidence via verified bundle; remote synchronization remains PARTIAL.
