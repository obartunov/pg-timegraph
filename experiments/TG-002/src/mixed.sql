LOAD '/mnt/data/timegraph-002/pgtracekg.so';
SELECT sum(v ORDER BY n),tg_sum(v ORDER BY n) FROM fixture WHERE case_id='mixed';
SELECT tg_flush();
