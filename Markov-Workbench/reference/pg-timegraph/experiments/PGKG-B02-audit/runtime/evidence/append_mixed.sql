LOAD '$libdir/hstore';
INSERT INTO t SELECT id+10000,h FROM seed;
ANALYZE t;
