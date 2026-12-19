CREATE TEXT SEARCH CONFIGURATION xsyn_demo (COPY = pg_catalog.simple);
ALTER TEXT SEARCH CONFIGURATION xsyn_demo ALTER MAPPING FOR asciiword WITH xsyn, pg_catalog.simple;
ALTER TEXT SEARCH DICTIONARY xsyn (RULES='xsyn_sample', MATCHORIG=true, MATCHSYNONYMS=false, KEEPORIG=false, KEEPSYNONYMS=false);
SELECT to_tsvector('xsyn_demo','sn grb') AS pipeline;
ALTER TEXT SEARCH DICTIONARY xsyn (RULES='xsyn_sample', MATCHORIG=true, MATCHSYNONYMS=true, KEEPORIG=false, KEEPSYNONYMS=false);
SELECT to_tsvector('xsyn_demo','sn grb') AS pipeline;
ALTER TEXT SEARCH DICTIONARY xsyn (RULES='xsyn_sample', MATCHORIG=true, MATCHSYNONYMS=true, KEEPORIG=true, KEEPSYNONYMS=true);
SELECT to_tsvector('xsyn_demo','sn grb') AS pipeline;
