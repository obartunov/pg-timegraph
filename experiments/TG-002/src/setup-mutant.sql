CREATE TABLE fixture(case_id text, n int, v int);
INSERT INTO fixture VALUES ('mixed',1,10),('mixed',2,NULL),('mixed',3,7),('mixed',4,-2),('non_null',1,10),('non_null',2,7),('non_null',3,-2),('all_null',1,NULL),('all_null',2,NULL);
CREATE FUNCTION tg_step(bigint,int) RETURNS bigint AS '/mnt/data/timegraph-002/mutant.so','tg_step' LANGUAGE C;
CREATE FUNCTION tg_flush() RETURNS void AS '/mnt/data/timegraph-002/mutant.so','tg_flush' LANGUAGE C;
CREATE AGGREGATE tg_sum(int) (sfunc=tg_step, stype=bigint);
