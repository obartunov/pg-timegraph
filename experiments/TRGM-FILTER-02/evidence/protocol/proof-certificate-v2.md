# TRGM-FILTER-02 — narrowed certificate and FILTER-01 refutation

## 1. FILTER-01 counterexample

FILTER-01 assumed that a true case-sensitive LIKE predicate implies literal byte containment. That implication is false when the active collation is nondeterministic.

Under the registered ICU nondeterministic collation, `ﬁle LIKE '%file%'` is true, while the stored trigram representation of `ﬁle` need not contain the ASCII trigram `fil`. Retaining `fil` and `ile` can therefore reject a true match before heap recheck.

Consequently, the general FILTER-01 `safe_ascii` certificate is refuted. Its runtime graph and predictions remain immutable history.

## 2. Narrowed claim

For row value `s`, query `q` and context `c`, let `P(s,q,c)` denote SQL TRUE and `T(s)` the unchanged stored trigram representation. The relaxed filter `F′` must satisfy:

`P(s,q,c)=TRUE ⇒ F′(q,T(s),c) admits the row to heap recheck`.

For a fresh main GIN with exact entries and nonempty required set `R(q,I,c)`, the equivalent candidate-generation obligation is:

`TID(s) ∈ ⋃k∈R(q,I,c) PostingsI(k)`.

Pending-list, lossy-page, composite-key and ALL-mode paths require their registered separate semantics.

## 3. Assumptions for selective retention

Selective ASCII retention is permitted only when all of the following hold:

1. Strategy is case-sensitive LIKE.
2. Database encoding is UTF8.
3. `PG_GET_COLLATION()` is either invalid (no collation) or denotes a deterministic collation according to `get_collation_isdeterministic`.
4. Pattern contains no uppercase ASCII, underscore or backslash.
5. Retained keys consist entirely of lowercase ASCII letters or digits and were emitted by `generate_wildcard_trgm` from mandatory literal fragments.
6. Stored transform and index bytes are unchanged; SQL heap recheck remains in place.

Any failed or unknown assumption forces full fallback. ILIKE, regex, regex-icase and equality do not use selective retention. Similarity and KNN are outside the change.

## 4. Necessity under the narrowed assumptions

Under deterministic, case-sensitive LIKE semantics, a true match contains each mandatory literal fragment in the required position. For a retained trigram `k=b0b1b2`:

- every byte belongs to `[a-z0-9]`;
- lowercasing does not replace, expand or reorder those bytes;
- the trigram lies wholly inside the literal and needs no word-boundary padding;
- baseline stored-key generation therefore includes `k` whenever the SQL predicate is true.

Every retained key is individually necessary. Deleting all other conjuncts weakens the filter and cannot remove a true match.

This argument does not assume correctness of discarded non-ASCII keys and does not generalize to nondeterministic LIKE, where literal byte containment itself fails.

## 5. GIN and GiST

For a nonempty retained set, GIN may organize any necessary key as a required posting stream. Since every such key is present for a true match, the row survives every required stream and the weakened consistency condition. Pending-list boolean conjunction is likewise weakened by key deletion; zero keys explicitly select `GIN_SEARCH_MODE_ALL`.

For nonempty retained keys, GiST applies its existing all-query-trigrams check to the smaller set. For zero keys or full fallback, it returns `true/recheck=true`. The GiST cache includes collation in addition to strategy, query and filter mode, preventing reuse across collation semantics.

Full fallback imposes no index-key obligation: GIN uses zero entries plus ALL mode and GiST is recheck-only. Completeness is purchased with a complete candidate stream, not improved selectivity.

## 6. Atomic evidence obligations

Correctness, relative selectivity, exact candidate prediction and trigram containment are separate claims. An aggregate prediction using AND is refuted when any component is refuted, but supported components remain independently visible.

`res-postgre` is a candidate/recheck control: it contains all six internal `postgres` trigrams but not the substring `postgres`. It tests loss of order and word-boundary information without repeating the erroneous `postgrres` oracle.

The sigma expression `οδο AND (δος OR δοσ)` is evaluated over `show_trgm` arrays. It is not tested by a case-sensitive LIKE conjunction over original text. An unknown conjunct may be removed; an unknown OR branch may not simply be deleted.

## 7. Falsification and scope

The narrowed certificate is falsified if a deterministic UTF8 SQL match loses a retained key, if nondeterministic LIKE retains any selective entry instead of falling back, or if a true row disappears before heap recheck.

A successful fixed run is `supported_in` only for its exact loaded images and workloads. `proved_under` applies only to the algebra and assumptions above. Neither status asserts universal Unicode correctness, arbitrary collation coverage, similarity/KNN semantics or production performance.
