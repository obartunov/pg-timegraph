DROP TABLE IF EXISTS tg_b03_hot;
DROP TABLE IF EXISTS tg_b03_churn;
CREATE TABLE tg_b03_hot(id integer PRIMARY KEY, counter bigint NOT NULL DEFAULT 0, payload text NOT NULL) WITH (fillfactor=50);
CREATE TABLE tg_b03_churn(id integer PRIMARY KEY, counter bigint NOT NULL DEFAULT 0, payload text NOT NULL) WITH (fillfactor=50);
INSERT INTO tg_b03_hot SELECT i, 0, repeat('x', 512) FROM generate_series(1, 10000) i;
INSERT INTO tg_b03_churn SELECT i, 0, repeat('x', 512) FROM generate_series(1, 400000) i;
VACUUM ANALYZE tg_b03_hot;
VACUUM ANALYZE tg_b03_churn;
CHECKPOINT;
