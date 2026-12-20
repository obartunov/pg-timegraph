-- Specification only. No connection or SQL execution needed.
CREATE EXTENSION hstore;
CREATE TABLE t(id integer, h hstore NOT NULL);
INSERT INTO t VALUES
  (1, 'a=>1,b=>2'::hstore),
  (2, 'a=>2,b=>1'::hstore);
CREATE INDEX t_h ON t USING gin (h gin_hstore_ops) WITH (fastupdate=off);
SELECT id FROM t WHERE h @> 'a=>2'::hstore;
