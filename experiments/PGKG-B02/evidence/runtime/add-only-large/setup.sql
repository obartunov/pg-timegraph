
DROP TABLE IF EXISTS tg_gin_b02;
CREATE TABLE tg_gin_b02(id integer PRIMARY KEY, doc tsvector);
INSERT INTO tg_gin_b02
SELECT i, to_tsvector('simple', 'common k' || (i % 64)::text || ' k' || (i % 127)::text)
FROM generate_series(1, 3000) AS i;
CREATE INDEX tg_gin_b02_doc ON tg_gin_b02 USING gin(doc);
