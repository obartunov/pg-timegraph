# Research goals and scope

2026-12-05 — scope clarification following TG-009b/B.

## GOAL (user direction)

Generate scalable, reproducible, independently verified knowledge of PostgreSQL behavior, semantic obligations, their preconditions, limits and counterexamples for Slonik. PostgreSQL as a DBMS is the object of study; SQL planning and execution are experimental domains, not scope boundaries. Transactions, MVCC, concurrency/locking, WAL, durability, recovery, VACUUM, replication, and resource management have equal standing. Cross-subsystem and cross-process histories are essential. Preserve versioned source and build provenance, static PGKG, runtime evidence, independent reference observations and semantic oracles as distinct layers.

## NON-GOALS

Do not optimize libpq, optimize the planner/executor, select indexes, or turn any individual subsystem into a production engineering project merely because it offers convenient measurements. No new implementation scope or change to existing HOLD boundaries is implied. Query identity is optional context, not a universal graph key.

## Working research hypotheses (OPEN, not established results)

1. Distinguish code identity (version-local source/compiled location), occurrence identity (run, process incarnation, local sequence), object identity/version, and semantic equivalence. A classification or summary must not erase individual occurrence identity or multiplicity in the evidence.
2. The relevant distinction can lie in a relation between events and objects, not in an isolated vertex. Reads/decisions and observations of unchanged state count as well as mutations.
3. Let H be a history, P(H) its recorded projection, and O an obligation over an explicitly defined scope. A sufficient projection cannot collapse histories with different O outcomes. Test by finding histories with the same projection and different independently established semantic outcomes, including applicability. Partial/lost evidence yields UNKNOWN where the obligation cannot be decided. Do not equate missing evidence with absence.
4. There need not be a unique minimal projection. Distinguish identity from semantic granularity; prefer reusable, independently checkable evidence over a circular recorded verdict. Compare candidate projections by distinguishability, cost, and transfer across workloads and releases.
5. Temporal order alone does not establish cross-process causality. Preserve typed relations, source anchors, evidence provenance, and the difference between observed and inferred edges.

## Next conceptual gate

TG-009b/C should study minimum sufficient distinctions using diverse obligations, not just Parse/Bind/Execute. Candidate independent contrasts: MVCC snapshots across commit/rollback (RC versus RR), WAL flush versus page write, and transaction recovery. SQL lifecycle is a useful contrast for object/occurrence identity. Choose smallest discriminating tests after R0 restore; establish oracles and applicability before instrumenting. No new runtime experiment has been performed in this scope clarification. Existing TG-009b/B evidence and status, R0–R8, RCP and HOLD remain unchanged.

Primary throughput metric: independently validated useful observations/sec, with obligation, scope, coverage and UNKNOWN/loss reported separately. A matching function trace is not a verified semantic obligation.
