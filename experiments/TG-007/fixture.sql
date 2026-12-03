CREATE SCHEMA tg007;
CREATE TABLE tg007.t(id int PRIMARY KEY, g int NOT NULL, amount int, doc jsonb, payload text);
ALTER TABLE tg007.t ALTER COLUMN payload SET STORAGE EXTERNAL;
INSERT INTO tg007.t SELECT i, i%4, CASE WHEN i%7=0 THEN NULL ELSE 3*i-20 END,
  jsonb_build_object('kind', CASE WHEN i%2=0 THEN 'a' ELSE 'b' END, 'value', i),
  CASE WHEN i=1 THEN repeat('abcdefgh',1024) ELSE 'short' END
FROM generate_series(1,64) AS i;
CREATE INDEX tg007_doc_gin ON tg007.t USING gin(doc);
CREATE TABLE tg007.d(g int PRIMARY KEY, label text NOT NULL);
INSERT INTO tg007.d SELECT i, 'g'||i FROM generate_series(0,3) AS i;
CREATE TABLE tg007.lockrow(id int PRIMARY KEY, balance int NOT NULL);
INSERT INTO tg007.lockrow VALUES(1,90);
ANALYZE tg007.t;
ANALYZE tg007.d;
ANALYZE tg007.lockrow;
