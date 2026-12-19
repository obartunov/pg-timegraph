CREATE EXTENSION hstore;
CREATE TABLE pair(id int,h hstore);
INSERT INTO pair VALUES(1,'a=>1,b=>2'),(2,'a=>2,b=>1');
CREATE INDEX pair_gin ON pair USING gin (h gin_hstore_ops) WITH (fastupdate=off);
SET enable_seqscan=off;
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF, BUFFERS OFF) SELECT id FROM pair WHERE h @> 'a=>1';
COPY (SELECT array_agg(id order by id) FROM pair WHERE h @> 'a=>1') TO STDOUT;
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF, BUFFERS OFF) SELECT id FROM pair WHERE h ?& ARRAY['a','b'];
COPY (SELECT array_agg(id order by id) FROM pair WHERE h ?& ARRAY['a','b']) TO STDOUT;
