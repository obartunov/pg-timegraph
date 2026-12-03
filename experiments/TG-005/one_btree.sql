\set ON_ERROR_STOP on
\timing on
SET search_path=bench,public;
DROP INDEX members_vft;
SELECT pg_total_relation_size('members') AS total_bytes;
CREATE TABLE one_index_timings(scope text,probe int,matched bigint,idsum bigint,elapsed_us double precision);
DO $$ DECLARE i int; r int; vv int; ff int; n bigint; s bigint; a timestamptz; sc text; BEGIN
 FOR r IN 1..4 LOOP
  FOR i IN 1..100 LOOP
   vv:=101+(i*7%32);ff:=1+(i*71%4096);
   FOREACH sc IN ARRAY ARRAY['version','all'] LOOP
    a:=clock_timestamp();
    IF sc='version' THEN SELECT count(*),coalesce(sum(t),0) INTO n,s FROM members WHERE f=ff AND v=vv; ELSE SELECT count(*),coalesce(sum(t),0) INTO n,s FROM members WHERE f=ff; END IF;
    IF r>1 THEN INSERT INTO one_index_timings VALUES(sc,i,n,s,1e6*extract(epoch FROM clock_timestamp()-a)); END IF;
   END LOOP;
  END LOOP;
 END LOOP;
 IF EXISTS(SELECT 1 FROM one_index_timings a JOIN timings b ON a.scope=b.scope AND a.probe=b.probe WHERE a.matched<>b.matched OR a.idsum<>b.idsum) THEN RAISE EXCEPTION 'count/sum mismatch'; END IF;
END $$;
SELECT scope,count(*) probes,round(percentile_cont(.5) WITHIN GROUP(ORDER BY elapsed_us)::numeric,1) median_us,round(percentile_cont(.95) WITHIN GROUP(ORDER BY elapsed_us)::numeric,1) p95_us FROM one_index_timings GROUP BY 1 ORDER BY 1;
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*),sum(t) FROM members WHERE v=105 AND f=127;
\copy one_index_timings TO 'results/one_index_timings.tsv' WITH (FORMAT csv,HEADER,DELIMITER E'\t')
