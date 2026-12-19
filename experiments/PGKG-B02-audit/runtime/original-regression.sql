-- Proposed PGKG-B02 controls for the registered gin_extract_hstore K-only patch.
-- Status: designed, not executed. This file is not runtime Evidence.
-- A full old-index run must create b02_k_only_idx with the baseline library,
-- restart with the changed library, and only then execute the queries.
-- A fresh-index run must load the changed library before CREATE INDEX.

CREATE TEMP TABLE b02_k_only(id int PRIMARY KEY, h hstore);
INSERT INTO b02_k_only VALUES
  (1, 'a=>x'),
  (2, 'a=>x,b=>y'),
  (3, 'a=>"NULL"'),
  (4, 'a=>NULL,b=>x'),
  (5, '');

CREATE INDEX b02_k_only_idx ON b02_k_only USING gin(h);
SET enable_seqscan = off;

-- SQL truth and candidate/recheck controls for @>.
SELECT id, h @> 'a=>x'::hstore AS actual,
       id IN (1, 2, 4) AS expected
FROM b02_k_only ORDER BY id;

-- Cross-association: baseline and K-only may admit row 2; heap must reject it.
SELECT h @> 'a=>y'::hstore AS actual, false AS expected
FROM b02_k_only WHERE id = 2;

-- Wrong value: baseline can reject through V(y); K-only may admit through K(a).
SELECT h @> 'a=>y'::hstore AS actual, false AS expected
FROM b02_k_only WHERE id = 1;

-- SQL NULL is not the text "NULL".
SELECT h @> 'a=>NULL'::hstore AS actual, false AS expected
FROM b02_k_only WHERE id = 3;

-- Empty contains uses ALL and remains true, including for an empty stored hstore.
SELECT id, h @> ''::hstore AS actual, true AS expected
FROM b02_k_only ORDER BY id;

-- K operations retain their exact no-recheck semantics.
SELECT h ? 'a' AS actual, true AS expected FROM b02_k_only WHERE id = 4;
SELECT h ?| ARRAY['z','b'] AS actual, true AS expected FROM b02_k_only WHERE id = 4;
SELECT h ?& ARRAY['a','b'] AS actual, true AS expected FROM b02_k_only WHERE id = 4;
SELECT h ?& ARRAY[]::text[] AS actual, true AS expected FROM b02_k_only WHERE id = 5;
SELECT h ?| ARRAY[NULL]::text[] AS actual, false AS expected FROM b02_k_only WHERE id = 4;

RESET enable_seqscan;
