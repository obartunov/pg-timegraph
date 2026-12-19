CREATE EXTENSION hstore;
CREATE TABLE pair(id int,h hstore);
INSERT INTO pair VALUES (1,'a=>1,b=>2'),(2,'a=>2,b=>1');
CREATE INDEX pair_gin ON pair USING gin (h gin_hstore_ops) WITH (fastupdate=off);
CREATE TABLE audit(label text);
CREATE FUNCTION shared_work() RETURNS void LANGUAGE plpgsql AS $$
DECLARE ids int[];
BEGIN
  RAISE LOG 'OBS W 3 enter';
  SELECT array_agg(id ORDER BY id) INTO ids FROM pair WHERE h @> 'a=>1'::hstore;
  IF ids IS DISTINCT FROM ARRAY[1] THEN RAISE EXCEPTION 'wrong result'; END IF;
  INSERT INTO audit VALUES ('hit');
  RAISE LOG 'OBS W 3 hit %',ids;
  RAISE LOG 'OBS W 3 leave';
END $$;
CREATE FUNCTION run_case(hit_before boolean) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  RAISE LOG 'OBS A 1 enter';
  BEGIN
    RAISE LOG 'OBS B 2 enter';
    IF hit_before THEN PERFORM shared_work(); END IF;
    RAISE EXCEPTION USING ERRCODE='P7001', MESSAGE='expected test error';
  EXCEPTION WHEN SQLSTATE 'P7001' THEN
    RAISE LOG 'OBS X 2 abort 2';
  END;
  IF NOT hit_before THEN PERFORM shared_work(); END IF;
  RAISE LOG 'OBS A 1 leave';
END $$;
