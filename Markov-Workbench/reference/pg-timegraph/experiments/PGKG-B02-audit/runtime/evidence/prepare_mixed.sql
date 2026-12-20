LOAD '$libdir/hstore';
DROP TABLE t;
CREATE TABLE t(id int,h hstore);
INSERT INTO t SELECT id,h FROM seed;
CREATE INDEX t_gin ON t USING gin(h gin_hstore_ops) WITH (fastupdate=off);
SELECT ARRAY['t_gin'::regclass::oid,pg_relation_filenode('t_gin'::regclass), (SELECT count(*) FROM t)] AS answer;
