-- Run in an empty test database with autocommit on.
CREATE SEQUENCE trf_probe START WITH 42 CACHE 1;
SELECT pg_relation_filenode('trf_probe') AS original_file;
BEGIN;
SELECT nextval('trf_probe');
ROLLBACK;
SELECT currval('trf_probe'), last_value, is_called FROM trf_probe;
SELECT nextval('trf_probe') AS ordinary_next;
-- Restore the state before the next independent trial.
SELECT setval('trf_probe', 42, false);
BEGIN;
ALTER SEQUENCE trf_probe CACHE 1;
SELECT pg_relation_filenode('trf_probe') AS changed_file;
SELECT nextval('trf_probe');
ROLLBACK;
SELECT pg_relation_filenode('trf_probe') AS restored_file;
SELECT currval('trf_probe'), last_value, is_called FROM trf_probe;
SELECT nextval('trf_probe') AS next_after_rewrite;
