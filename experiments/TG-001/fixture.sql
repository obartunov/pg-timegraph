CREATE SCHEMA trace_lab;
CREATE TABLE trace_lab.items(id int PRIMARY KEY, g int NOT NULL, amount int NOT NULL);
INSERT INTO trace_lab.items SELECT i, i % 20, i % 1000 FROM generate_series(1,50000) AS s(i);
ANALYZE trace_lab.items;
CREATE FUNCTION trace_lab.lookup(k int) RETURNS int LANGUAGE plpgsql STABLE AS $$
DECLARE v int;
BEGIN
 SELECT amount INTO STRICT v FROM trace_lab.items WHERE id = k;
 RETURN v;
END $$;
