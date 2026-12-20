-- A fresh test database. Each sequence starts at (42, true) after the first call.
CREATE SEQUENCE s0 START WITH 42 CACHE 1;
CREATE SEQUENCE s1 START WITH 42 CACHE 1;
CREATE SEQUENCE s2 START WITH 42 CACHE 1;
CREATE SEQUENCE s3 START WITH 42 CACHE 1;
SELECT nextval('s0'), nextval('s1'), nextval('s2'), nextval('s3');
CREATE TABLE prior AS SELECT name, pg_relation_filenode(name::regclass) AS f FROM (VALUES ('s0'), ('s1'), ('s2'), ('s3')) s(name);
ALTER SEQUENCE s1 CACHE 1;
ALTER SEQUENCE s2 RESTART WITH 42;
SELECT setval('s3', 42, false);
SELECT name, f, pg_relation_filenode(name::regclass) AS f_new, last_value, is_called FROM prior JOIN (SELECT 's0' AS name,last_value,is_called FROM s0 UNION ALL SELECT 's1',last_value,is_called FROM s1 UNION ALL SELECT 's2',last_value,is_called FROM s2 UNION ALL SELECT 's3',last_value,is_called FROM s3) v USING (name) ORDER BY name;
SELECT nextval('s0') AS control, nextval('s1') AS cache, nextval('s2') AS restart, nextval('s3') AS setval_test;
