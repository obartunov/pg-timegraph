\timing on
SET search_path=bench,public;
TRUNCATE composite;
INSERT INTO composite SELECT t, features[1:cardinality(features)-1] || array_remove(ARRAY[8192+(v-101)*4096+features[1], CASE WHEN cardinality(features)>=3 THEN 8192+(v-101)*4096+features[2] END, CASE WHEN cardinality(features)=4 THEN 8192+(v-101)*4096+features[3] END],NULL) FROM arr;
CREATE INDEX composite_gin ON composite USING gin(features);
VACUUM (ANALYZE) composite;
