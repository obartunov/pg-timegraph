\set ON_ERROR_STOP on
\timing on
CREATE SCHEMA bench;
SET search_path=bench,public;
CREATE TABLE postings(v int NOT NULL,f int NOT NULL,t int NOT NULL);
INSERT INTO postings SELECT 101+(i%32),1+((hashint8(i::bigint*3+k)::bigint+2147483648)%4096)::int,i FROM generate_series(1,1000000) i CROSS JOIN generate_series(0,2) k;
SELECT count(*) raw_postings,count(DISTINCT (v,f,t)) unique_postings FROM postings;
CREATE TABLE members AS SELECT DISTINCT v,f,t FROM postings;
DROP TABLE postings;
CREATE UNIQUE INDEX members_fvt ON members(f,v,t);
CREATE INDEX members_vft ON members(v,f,t);
VACUUM (ANALYZE) members;
\copy (SELECT v,f,t FROM members ORDER BY f,v,t) TO 'results/members.tsv'
CREATE TABLE arr(v int NOT NULL,t int NOT NULL, features int[] NOT NULL);
INSERT INTO arr SELECT v,t,array_agg(f ORDER BY f)||ARRAY[4096+v-100] FROM members GROUP BY v,t;
CREATE INDEX arr_gin ON arr USING gin(features);
VACUUM (ANALYZE) arr;
CREATE TABLE composite(t int NOT NULL, features int[] NOT NULL);
INSERT INTO composite SELECT t, features[1:cardinality(features)-1] || array_remove(ARRAY[8192+(v-101)*4096+features[1], CASE WHEN cardinality(features)>=3 THEN 8192+(v-101)*4096+features[2] END, CASE WHEN cardinality(features)=4 THEN 8192+(v-101)*4096+features[3] END],NULL) FROM arr;
CREATE INDEX composite_gin ON composite USING gin(features);
VACUUM (ANALYZE) composite;
SELECT relname,pg_relation_size(oid) bytes,pg_total_relation_size(oid) total_bytes FROM pg_class WHERE relnamespace='bench'::regnamespace AND relname IN('members','members_fvt','members_vft','arr','arr_gin','composite','composite_gin') ORDER BY relname;
\copy (SELECT relname,pg_relation_size(oid) bytes,pg_total_relation_size(oid) total_bytes FROM pg_class WHERE relnamespace='bench'::regnamespace AND relname IN('members','members_fvt','members_vft','arr','arr_gin','composite','composite_gin') ORDER BY relname) TO 'results/relation_sizes.tsv' WITH (FORMAT csv,HEADER,DELIMITER E'\t')
CREATE TABLE timings(method text,scope text,probe int,matched bigint,idsum bigint,elapsed_us double precision);
DO $$ DECLARE i int; r int; vv int; ff int; n bigint; s bigint; a timestamptz; m text; sc text; BEGIN
  FOR r IN 1..4 LOOP
    FOR i IN 1..100 LOOP
      vv:=101+(i*7%32);ff:=1+(i*71%4096);
      FOREACH m IN ARRAY (CASE WHEN r%2=0 THEN ARRAY['btree','gin_terms','gin_composite'] ELSE ARRAY['gin_composite','gin_terms','btree'] END) LOOP
        FOREACH sc IN ARRAY ARRAY['version','all'] LOOP
          a:=clock_timestamp();
          IF m='btree' THEN
            IF sc='version' THEN SELECT count(*),coalesce(sum(t),0) INTO n,s FROM members WHERE f=ff AND v=vv; ELSE SELECT count(*),coalesce(sum(t),0) INTO n,s FROM members WHERE f=ff; END IF;
          ELSIF m='gin_terms' THEN
            IF sc='version' THEN SELECT count(*),coalesce(sum(t),0) INTO n,s FROM arr WHERE features @> ARRAY[ff,4096+vv-100]; ELSE SELECT count(*),coalesce(sum(t),0) INTO n,s FROM arr WHERE features @> ARRAY[ff]; END IF;
          ELSE
            IF sc='version' THEN SELECT count(*),coalesce(sum(t),0) INTO n,s FROM composite WHERE features @> ARRAY[8192+(vv-101)*4096+ff]; ELSE SELECT count(*),coalesce(sum(t),0) INTO n,s FROM composite WHERE features @> ARRAY[ff]; END IF;
          END IF;
          IF r>1 THEN INSERT INTO timings VALUES(m,sc,i,n,s,1e6*extract(epoch FROM clock_timestamp()-a)); END IF;
        END LOOP;
      END LOOP;
    END LOOP;
  END LOOP;
  IF EXISTS(SELECT 1 FROM timings GROUP BY scope,probe HAVING count(DISTINCT (matched,idsum))<>1) THEN RAISE EXCEPTION 'membership mismatch'; END IF;
END $$;
DO $$ DECLARE i int; vv int; ff int; a int[];b int[];c int[]; BEGIN
 FOR i IN 1..100 LOOP
  vv:=101+(i*7%32);ff:=1+(i*71%4096);
  SELECT array_agg(t ORDER BY t) INTO a FROM members WHERE v=vv AND f=ff;
  SELECT array_agg(t ORDER BY t) INTO b FROM arr WHERE features @> ARRAY[ff,4096+vv-100];
  SELECT array_agg(t ORDER BY t) INTO c FROM composite WHERE features @> ARRAY[8192+(vv-101)*4096+ff];
  IF a IS DISTINCT FROM b OR a IS DISTINCT FROM c THEN RAISE EXCEPTION 'version sets differ'; END IF;
  SELECT array_agg(t ORDER BY t) INTO a FROM members WHERE f=ff;
  SELECT array_agg(t ORDER BY t) INTO b FROM arr WHERE features @> ARRAY[ff];
  SELECT array_agg(t ORDER BY t) INTO c FROM composite WHERE features @> ARRAY[ff];
  IF a IS DISTINCT FROM b OR a IS DISTINCT FROM c THEN RAISE EXCEPTION 'global sets differ'; END IF;
 END LOOP;
END $$;
SELECT 'SQL EXACT SET ORACLES PASS' AS oracle;
SELECT method,scope,count(*) probes,round(percentile_cont(.5) WITHIN GROUP(ORDER BY elapsed_us)::numeric,1) median_us,round(percentile_cont(.95) WITHIN GROUP(ORDER BY elapsed_us)::numeric,1) p95_us FROM timings GROUP BY 1,2 ORDER BY 1,2;
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*),sum(t) FROM members WHERE v=105 AND f=127;
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*),sum(t) FROM arr WHERE features @> ARRAY[127,4101];
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT count(*),sum(t) FROM composite WHERE features @> ARRAY[8192+4*4096+127];
\copy timings TO 'results/sql_timings.tsv' WITH (FORMAT csv,HEADER,DELIMITER E'\t')
