-- Run once in a fresh test database. Two separate sequences start at 42.
-- Both already have CACHE 1. No RESTART or setval is used.
CREATE SEQUENCE trf_outer_seq START WITH 42 CACHE 1;
CREATE SEQUENCE trf_inner_seq START WITH 42 CACHE 1;
CREATE TABLE trf_audit (ticket bigint);

-- A creates the new sequence file, B allocates the number.
BEGIN;
ALTER SEQUENCE trf_outer_seq CACHE 1;
SAVEPOINT b;
INSERT INTO trf_audit VALUES (nextval('trf_outer_seq')) RETURNING ticket AS outer_ticket;
ROLLBACK TO SAVEPOINT b;
COMMIT;
SELECT count(*) AS outer_rows FROM trf_audit;
SELECT currval('trf_outer_seq') AS outer_curr, last_value, is_called AS outer_used FROM trf_outer_seq;
SELECT nextval('trf_outer_seq') AS outer_next;

-- B both creates the new sequence file and allocates the number.
BEGIN;
SAVEPOINT b;
ALTER SEQUENCE trf_inner_seq CACHE 1;
INSERT INTO trf_audit VALUES (nextval('trf_inner_seq')) RETURNING ticket AS inner_ticket;
ROLLBACK TO SAVEPOINT b;
COMMIT;
SELECT count(*) AS inner_rows FROM trf_audit;
SELECT currval('trf_inner_seq') AS inner_curr, last_value, is_called AS inner_used FROM trf_inner_seq;
SELECT nextval('trf_inner_seq') AS inner_next;
