CREATE EXTENSION hstore;
CREATE TABLE pair(id int,h hstore);
INSERT INTO pair VALUES(1,'a=>1,b=>2'),(2,'a=>2,b=>1');
CREATE INDEX pair_gin ON pair USING gin (h gin_hstore_ops) WITH (fastupdate=off);
CREATE TABLE audit(ticket bigint, matched int[]);
CREATE SEQUENCE tickets START WITH 42 CACHE 1;
CREATE FUNCTION observe_storage(point text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE v bigint; used boolean;
BEGIN
  SELECT last_value, is_called INTO v,used FROM tickets;
  RAISE LOG 'META % % % % %',point,'tickets'::regclass::oid,pg_relation_filenode('tickets'),v,used;
END $$;
CREATE FUNCTION shared_work(fail_midway boolean) RETURNS void LANGUAGE plpgsql AS $$
DECLARE ids int[]; n bigint;
BEGIN
  RAISE LOG 'OBS W_ENTER';
  SELECT array_agg(id ORDER BY id) INTO ids FROM pair WHERE h @> 'a=>1'::hstore;
  IF ids IS DISTINCT FROM ARRAY[1] THEN RAISE EXCEPTION 'wrong GIN result'; END IF;
  PERFORM observe_storage('before_next');
  n := nextval('tickets');
  RAISE LOG 'OBS NEXT %',n;
  PERFORM observe_storage('after_next');
  IF fail_midway THEN RAISE EXCEPTION USING ERRCODE='P7002', MESSAGE='stop W before INSERT'; END IF;
  INSERT INTO audit VALUES(n,ids);
  RAISE LOG 'OBS INSERT % %',n,ids;
  RAISE LOG 'OBS W_LEAVE';
END $$;
CREATE FUNCTION run_case(scenario text, change_at text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  RAISE LOG 'OBS A_ENTER';
  PERFORM observe_storage('initial');
  IF change_at='A' THEN ALTER SEQUENCE tickets CACHE 1; END IF;
  PERFORM observe_storage('in_A');
  BEGIN
    RAISE LOG 'OBS B_ENTER';
    IF change_at='B' THEN ALTER SEQUENCE tickets CACHE 1; END IF;
    PERFORM observe_storage('in_B');
    IF scenario<>'after' THEN PERFORM shared_work(scenario='partial'); END IF;
    IF scenario IN ('before','after') THEN
      RAISE EXCEPTION USING ERRCODE='P7001', MESSAGE='abort B';
    END IF;
  EXCEPTION WHEN SQLSTATE 'P7001' OR SQLSTATE 'P7002' THEN
    RAISE LOG 'OBS B_ABORT %',SQLSTATE;
  END;
  IF scenario='release' THEN RAISE LOG 'OBS B_RELEASE'; END IF;
  PERFORM observe_storage('back_in_A');
  IF scenario='after' THEN PERFORM shared_work(false); END IF;
  RAISE LOG 'OBS A_LEAVE';
END $$;
