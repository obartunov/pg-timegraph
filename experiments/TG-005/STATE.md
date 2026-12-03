# Query Timegraph — TG-005 / compact version-aware index

Date: 2026-12-03. Status: scoped SUCCESS for static adjacency compression and synthetic membership-index comparison. Separate observability project. No changes to PostgreSQL engine, JSONB/VR, or GitHub. Not a benchmark of full native tracing or real corpus generation.

## Inputs and comparison contract

- Previous TG-004 archive SHA256 `a3d6b336ee83b717663141f50e50d4f0064de12ea481f1cc077cbcd46dcfe2b1`; all files in prior SHA256SUMS verified. Static input: `edges-g1.bin` 124595 pairs, `edges-g2.bin` 121172, `edge-membership.bin` 131917 unique pairs with 2-bit membership masks, 25211 candidate entity IDs. These are version-normalized structural pairs from different extraction scopes, not semantic lineage. The 1662 ambiguous records are excluded here as in TG-004; original records retained there.
- Same PostgreSQL 20devel f03a0f8 debug/cassert executable SHA256 `64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd`. Fresh private local Unix-socket cluster, no TCP, oai, autovacuum/JIT/parallel gather off, 128MB shared_buffers. CPU quota 4, memory limit 4GiB. No new application-query traces. All runs are synthetic index workloads, not learning examples.
- SQL data from exactly the TG-004 generator: 1M dense synthetic trace IDs, 32 artificial version buckets, 4096 features, 3M postings. Deduplicate (version, feature, trace): 2,999,250 distinct memberships. Multiplicities and positions deliberately not tested. Input `results/members.tsv` (not included; regenerate using SQL) hash recorded in `results/members.sha256`. Each trace has one version. Both count and sum of returned IDs tested, exact lists for SQL control probes; full postings reconstructed in C++.

## Static graph: actual bytes (decimal)

| Method | Bytes | gzip level 6 bytes |
|---|---:|---:|
| Independent pairs (2 x uint32) | 1966136 | 625485 |
| Shared pairs + u8 mask | 1187253 | 352323 |
| Independent CSR uint32 | 1184772 | 331835 |
| Shared CSR uint32 + u8 mask | 760437 | 182546 |
| Independent CSR delta-varint | 580105 | 309079 |
| Shared CSR delta-varint | 332191 | 176127 |
| Shared reverse CSR delta-varint | 292585 | 146616 |

Forward/reverse shared CSR total 624776 bytes, including uint32 row/byte offsets over candidate ID domain. Delta-varint encodes `(neighbor_delta << 2) | version_mask` in shared representation; no duplicate source IDs per edge. Exact decode checks reproduce both input sets; reverse checked. gzip compares archive compression, not random-access lookup; no native CSR lookup timing yet. No source anchors, symbols, obligation graph, or semantic edge records in this size.

## SQL: measured size, build and query cost

| Layout | Heap bytes | Index bytes | Total bytes |
|---|---:|---:|---:|
| members + 2 covering B-trees | 133169152 | 189235200 | 322461696 |
| members + 1 feature-first B-tree | 133169152 | 94617600 | 227844096 |
| arr + GIN separate feature and version terms | 76562432 | 12820480 | 89440256 |
| composite + GIN global and (version,feature) terms | 84459520 | 33775616 | 118292480 |

`arr` stores one row per trace, global features plus unique version term. `composite` stores global features plus disjoint encoded compound terms. GIN index returns TIDs; SQL reads trace IDs from heap. B-tree covers trace_id (no heap fetches in examples). Both B-trees initially built; one-index trial actually dropped reverse order index and measured again. Original two-index build 1.772s + 2.429s; GIN separate 0.581s, compound 1.771s. These are index CREATE times only, not table preparation; GIN table insert 2.610s and optimized composite insert 2.095s. No sustained ingestion, update, WAL, crash or cache-cold benchmark.

| SQL | version median/p95 us | all median/p95 us |
|---|---:|---:|
| B-tree two indexes | 34.0 / 70.1 | 92.0 / 157.1 |
| B-tree one index | 12.0 / 19.0 | 73.0 / 97.1 |
| GIN separate terms | 371.5 / 507.9 | 1565.5 / 2099.3 |
| GIN compound terms | 202.0 / 293.3 | 1659.5 / 2336.0 |

Server-side count+sum, 100 deterministic probes per scope, 3 measured repetitions after one warm-up; initial trial interleaved methods. One-index trial later in a separate restart, cache conditions/order differ; do not conclude dropping an index alone caused latency improvement. Exact 200 result-set comparisons PASS. One covering index is sufficient for these two access patterns. Not a comparison of all query types.

## Native immutable posting blocks

C++17 g++ -O3. `global` lists keyed by feature, `compound` keyed by (feature,version). Every list has byte offsets; uint32 or delta-LEB128 payload. Version vector is explicit one byte per dense synthetic trace ID (1000001 bytes), not inferred from modulo arithmetic in lookup. Alternative 32 dense version bitsets 4000256 bytes. No external Roaring library. Compound key encoding itself retains version membership. In general sparse IDs require dense ordinal mapping, accounted separately.

| Layout | Bytes incl necessary version filter | Build ms (encoding only) | version median/p95 ns | all median/p95 ns |
|---|---:|---:|---:|---:|
| Global uint32 + vector | 13013389 | 18.630 | 1803 / 2043 | 831 / 901 |
| Global delta + vector | 6748129 | 12.140 | 2985 / 3345 | 1713 / 1833 |
| Compound uint32 | 12521292 | 25.812 | 70 / 90 | 921 / 1002 |
| Compound delta | 8545262 | 16.528 | 100 / 140 | 12729 / 13600 |
| Global delta + dense version bitsets | 9748384 | not separately timed | 3165 / 3725 | 1713 / 1843 |

10000 timed lookups per method/scope after warmup, count+sum; all inputs exact list-decoded and compound lists independently compared to partitioned global lists. 100000 native timing samples agree with 200 distinct SQL probe count/sum pairs. In-memory, single thread, clock overhead matters at 70–100ns; no network, SQL executor, disk I/O, MVCC, concurrent ingest, result materialization or sorting across version partitions. Encoding time excludes parsing/sorting and checks. Raw packed triple `(v,f,t)` reference size 35991000 bytes; not a measured physical file. Global delta/vector 2.25 bytes/posting. Dual global+compound delta is a possible 14293390-byte projection (sum of measured representations, no duplicate version vector needed for these queries), not separately benchmarked as integrated storage. RUM and actual Roaring unavailable and not benchmarked. Positional postings require different contract.

## R6 review and next

Same-context review, not independent. B-tree and GIN include heap storage and SQL visibility overhead; native blocks contain index memberships only, not trace payloads. Treat size and latency as scoped comparisons, not drop-in replacement claims. Synthetic 3 features/trace, uniform hash distribution and dense IDs differ substantially from real trace corpus; dense, skewed and positional cases need measurements. Two-version mask is pair-specific, not canonical storage for arbitrary release DAG. Need append/merge, sparse ID mappings, integrity, exact version/config provenance and snapshots. Keep PGKG and actual observations canonical; compact blocks are materialized projections, not the only evidence.

Interruption: session-mode command unavailable (no effects), synchronous initial SQL exceeded 120s during correlated composite insertion. Server stopped by cleanup, checked count(composite)=0; resumed in same isolated lab with equivalent direct array projection from `arr`, then exact set controls passed. Retain `bench-original-interrupted.sql`, `results/bench.log`, `resume_composite.sql`, `results/composite.log`, `search.sql`, `results/search.log`, one-index logs. Initial generated `search.sql` had malformed timing directive; corrected before execution. Fresh combined `bench.sql`/`reproduce.sh` assembled from executed steps and syntax checked, not rerun as one script. Server stopped at end, no other server modified.

NEXT: generate a small real corpus and characterize actual feature density, skew, version distribution and positions; test block layouts on measured distributions, incremental append/merge throughput, graph lookup and full trace generation. Compare RUM/Roaring only with verified implementations and equivalent contracts. Preserve open TG-004 source lineage, release coverage, actual instrumentation throughput and learning gates. Prefer direct shared CSR for static adjacency; immutable compressed postings for bulk projection, PostgreSQL B-tree/GIN as queryable catalog/baselines. No production architecture decision yet.
