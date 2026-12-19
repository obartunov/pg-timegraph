SET enable_seqscan=off;
SET log_min_messages=debug1;
SET log_error_verbosity=terse;
TRUNCATE audit;
BEGIN;
SELECT run_case(true);
SELECT count(*) AS survived FROM audit;
COMMIT;
