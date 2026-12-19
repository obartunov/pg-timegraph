# TRGM-FILTER-01 — bounded conservative-filter certificate

## 1. Claim and notation

For a row value `s`, covered query `q`, and fixed execution context `c` (database encoding, collation, operator class, strategy and filter mode), let `P(s,q,c)` mean that the SQL predicate evaluates to `TRUE`. Let `T(s)` be the stored trigram representation already present in the baseline-built index, and let `F′(q,T(s))` be the relaxed index filter introduced by the patch.

The required implication is:

`P(s,q,c) = TRUE ⇒ F′(q,T(s)) admits the row to heap recheck`.

This is a **no-false-negative obligation before heap recheck**. It does not say that every admitted row satisfies `P`, that every index callback is invoked for every row, or that a bounded run proves arbitrary open-world correctness.

## 2. Assumptions

1. The stored transform `T(s)`, index format and operator-class storage semantics are unchanged. The patch receives an index built by the unmodified `pg_trgm.so`; no `REINDEX` or insert is part of the patched runs.
2. The original SQL predicate remains above the index in the executor. LIKE, ILIKE, regex and equality are inexact index conditions and are rechecked against the heap row.
3. GIN exact-entry semantics are the ones established in PGKG-T02/T03: required entries organize posting streams, additional entries participate in consistency evaluation, and the pending-list path is a separate heap-row boolean check. `GIN_MAYBE` is not document presence.
4. GiST signatures may produce false positives. The patch does not alter signature generation or stored keys.
5. The selective certificate applies only to case-sensitive LIKE (`LikeStrategyNumber`). ILIKE, regex, regex-icase and equality use full fallback in `safe_ascii`; similarity, word similarity, strict word similarity and KNN are outside the change.
6. The retained-byte alphabet is exactly `[a-z0-9]`. Uppercase ASCII, `_` and backslash anywhere in the LIKE pattern force full fallback. Non-ASCII trigrams are not retained.

## 3. Necessity of a retained ASCII trigram

Consider any retained trigram `k = b0 b1 b2`. By construction, each `bi` is a lowercase ASCII letter or digit and `k` was emitted by `generate_wildcard_trgm` from a literal fragment of the case-sensitive LIKE pattern.

If `P(s,q,c)` is true, that literal fragment occurs in `s` at a position required by the pattern. The occurrence contains the three consecutive bytes `b0 b1 b2`. For this restricted alphabet:

- lowercasing does not replace, expand or reorder these bytes;
- the three bytes are wholly inside the matched literal, so word-boundary padding cannot be required to form `k`;
- baseline stored-key generation therefore includes `k` in `T(s)` whenever the corresponding row value contains the required literal fragment.

Thus every retained key is individually necessary for every SQL match. This statement deliberately does **not** assert that the original full Unicode filter is necessary: final sigma, Turkish casing and nondeterministic equality are disclosed counterexamples to such a generalization.

## 4. Conservative deletion of conjuncts

For ordinary LIKE/equality evaluation, the trigram filter is a conjunction of required key-presence tests. Replacing the original key set `K` by `K′ ⊆ K` changes

`∧k∈K present(k,T(s))`

to

`∧k∈K′ present(k,T(s))`.

For a fixed row, truth of the original conjunction implies truth of the subset conjunction. More importantly for this patch, Section 3 proves each member of `K′` necessary directly, without assuming correctness of the discarded Unicode keys.

Deleting keys can therefore enlarge the candidate set but cannot discard a row satisfying the certified literal obligation. The patch does not replace an AND by an OR and does not reinterpret a boolean `check` array as a per-document ternary verdict.

### GIN main index

For `K′ ≠ ∅`, `gin_extract_query_trgm` returns exactly the retained keys. GIN may choose a subset as required entries for stream organization and use the others as additional entries. That choice affects how candidates are found, not the necessity of the retained keys. A true match has every retained key, so it belongs to every required posting stream and passes the weakened consistency condition. Existing recheck behavior removes false positives after the TID reaches the heap.

### GIN pending list

No pending rows exist in the registered old-index matrix. The proof obligation nevertheless includes the path: pending-list evaluation collects entry presence for a heap row and invokes boolean consistency over the extracted query keys. Removing keys weakens that boolean conjunction. With zero keys, `GIN_SEARCH_MODE_ALL` explicitly requests the complete scan rather than relying on a vacuous callback result.

### GiST

For nonempty `K′`, `gtrgm_consistent` applies its existing all-query-trigrams test to the smaller set, on leaf values or signatures. Signature false positives remain permitted. For empty `K′`, and for every covered strategy in full-fallback mode, the function returns `true` with `recheck=true`; this is recheck-only admission, not a claim that the SQL predicate is true.

## 5. Full fallback

In `fallback` mode, covered GIN extraction returns `nentries=0` and `searchMode=GIN_SEARCH_MODE_ALL`. GiST returns `true/recheck=true` for the same covered strategies. Consequently, index filtering imposes no key-presence obligation. Every heap row visible to the scan is a candidate and the unchanged SQL recheck determines the final result.

This repairs completeness at the price of selectivity. It is not asserted to be faster or cheaper.

## 6. Cost and witness boundaries

- Candidate cost is measured by exact `scanGetItem` TIDs, not inferred from final SQL IDs.
- Heap work is measured by `Rows Removed by Index Recheck`; planner cost, buffers and execution time are descriptive observations on the fixed small data set.
- `%POSTGRES%`, `%post_res%` and `%post\_res%` must fall back because their syntax/case treatment is outside this certificate.
- The sigma Boolean expression is a case-specific alternative constructed from known lowercase variants. It is a valid experiment witness only if its SQL predicate and candidate union match the preregistered oracle and its plan contains `BitmapOr`; it is not a universal Unicode closure algorithm.

## 7. Falsification conditions

The certificate or its implementation is falsified within the registered scope if any of the following occurs:

1. A sequential SQL match is absent from fallback GIN/GiST results or from selective-mode results.
2. A retained safe-ASCII key is shown not to be present in `T(s)` for a string satisfying the corresponding LIKE predicate.
3. GIN fallback does not produce `nentries=0/GIN_SEARCH_MODE_ALL`, or its exact candidate union omits a registered row.
4. GiST fallback can return `false` or `recheck=false` for a covered strategy.
5. Uppercase, underscore or escape syntax retains entries instead of falling back.
6. Similarity/KNN extraction or bounds are changed by the patch.
7. Patched execution modifies index identity/bytes or requires `REINDEX`.

A runtime failure of a prediction is recorded as `refuted_in`; missing instrumentation is `unknown_in` or an invalid run, never semantic refutation.

## 8. Scope of the final status

Even when all runtime checks pass, the appropriate mathematical status is `proved_under` only for the explicit source-level assumptions and filter algebra above, and `supported_in` for the fixed binary/workload observations. Neither status is a universal proof for arbitrary collations, Unicode versions, pattern syntax, stored transforms, similarity searches or future PostgreSQL revisions.
