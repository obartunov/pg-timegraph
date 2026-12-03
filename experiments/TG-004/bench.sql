\set ON_ERROR_STOP on
\timing on
CREATE SCHEMA bench;
SET search_path=bench,public;
-- Synthetic scale-only dataset: 1M synthetic IDs, 32 artificial version buckets,
-- 3 postings per ID. These are NOT generated SQL executions or learning evidence.
CREATE TABLE postings(version_bucket int NOT NULL,feature_id int NOT NULL,synthetic_trace_id int NOT NULL);
INSERT INTO postings
SELECT 101+(i%32), 1+((hashint8(i::bigint*3+k)::bigint+2147483648)%4096)::int, i
FROM generate_series(1,1000000) i CROSS JOIN generate_series(0,2) k;
CREATE INDEX postings_version_first ON postings(version_bucket,feature_id,synthetic_trace_id);
CREATE INDEX postings_feature_first ON postings(feature_id,version_bucket,synthetic_trace_id);
VACUUM (ANALYZE) postings;
SELECT count(*) postings,count(DISTINCT synthetic_trace_id) synthetic_ids,min(version_bucket),max(version_bucket) FROM postings;
SELECT pg_relation_size('postings') heap_bytes,pg_relation_size('postings_version_first') version_index_bytes,pg_relation_size('postings_feature_first') feature_index_bytes,pg_total_relation_size('postings') total_bytes;
-- Warm SQL-engine only; same query and result with index vs sequential scan.
SELECT count(*) FROM postings WHERE version_bucket=105 AND feature_id=127;
SELECT count(*) FROM postings WHERE feature_id=127;
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*) FROM postings WHERE version_bucket=105 AND feature_id=127;
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*) FROM postings WHERE feature_id=127;
-- Batch multiple deterministic probes, verify equal results and report server-side wall times.
CREATE TABLE timing_results(method text,probe int,matched bigint,elapsed_ms double precision);
DO $$ DECLARE i int; v int; f int; n bigint; a timestamptz; BEGIN
  FOR i IN 1..100 LOOP
    v:=101+(i*7%32);f:=1+(i*71%4096);
    a:=clock_timestamp();SELECT count(*) INTO n FROM postings WHERE version_bucket=v AND feature_id=f;
    INSERT INTO timing_results VALUES('index',i,n,1000*extract(epoch FROM clock_timestamp()-a));
  END LOOP;
  PERFORM set_config('enable_indexscan','off',true); PERFORM set_config('enable_indexonlyscan','off',true); PERFORM set_config('enable_bitmapscan','off',true);
  FOR i IN 1..10 LOOP
    v:=101+(i*7%32);f:=1+(i*71%4096);
    a:=clock_timestamp();SELECT count(*) INTO n FROM postings WHERE version_bucket=v AND feature_id=f;
    INSERT INTO timing_results VALUES('seq',i,n,1000*extract(epoch FROM clock_timestamp()-a));
  END LOOP;
  IF EXISTS(SELECT 1 FROM timing_results a JOIN timing_results b USING(probe) WHERE a.method='index' AND b.method='seq' AND a.matched<>b.matched) THEN RAISE EXCEPTION 'count mismatch'; END IF;
END $$;
SELECT method,count(*) probes,round(avg(elapsed_ms)::numeric,4) mean_ms,round(percentile_cont(.5) WITHIN GROUP (ORDER BY elapsed_ms)::numeric,4) median_ms,round(percentile_cont(.95) WITHIN GROUP (ORDER BY elapsed_ms)::numeric,4) p95_ms,sum(matched) matched_total FROM timing_results GROUP BY method ORDER BY method;
SET enable_indexscan=off;SET enable_indexonlyscan=off;SET enable_bitmapscan=off;
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*) FROM postings WHERE version_bucket=105 AND feature_id=127;
RESET enable_indexscan; RESET enable_indexonlyscan; RESET enable_bitmapscan;
\copy timing_results TO 'results/bench_timings.tsv' WITH (FORMAT csv, HEADER, DELIMITER E'\t')
