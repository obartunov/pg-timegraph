\set ON_ERROR_STOP on
SET search_path=tg,public;
-- Release / exact graph / build / mutation / obligation / positions in one query.
SELECT r.version_label,g.graph_id,t.postgres_sha256,t.module_sha256,t.variant,t.trace_id,f.first_pos,f.event_count
FROM version_ref r JOIN graph_revision g USING(source_id) JOIN trace t USING(graph_id) JOIN trace_feature f USING(graph_id,trace_id)
WHERE r.major=20 AND r.version_label='20devel' AND f.kind='obligation-fail' AND f.feature='SUM-I1' ORDER BY t.trace_id;
-- Distinguish no evidence in a release from evidence of no violation.
SELECT r.version_label, CASE WHEN count(t.trace_id)=0 THEN 'NO_OBSERVATIONS' ELSE 'HAS_OBSERVATIONS' END evidence_status,count(t.trace_id) traces
FROM version_ref r JOIN graph_revision g USING(source_id) LEFT JOIN trace t USING(graph_id) GROUP BY r.version_label ORDER BY r.version_label;
-- Inspect previous and current observations for the first failing transition, not just trace outcome.
SELECT e.trace_id,e.pos,e.t_ns,e.kind,e.evidence->'oracle' AS oracle
FROM trace_feature f JOIN trace_event e USING(trace_id,graph_id)
WHERE f.graph_id=2 AND f.trace_id='TG002:mutant_masked' AND f.kind='obligation-fail' AND f.feature='SUM-I1' AND e.pos BETWEEN f.first_pos-3 AND f.first_pos+1 ORDER BY e.pos;
-- Find candidate entity and resolve adjacency in each exact graph, never by global node number alone.
SELECT r.version_label,n.name,n.line,count(m.edge_id) direct_targets
FROM entity e JOIN node_version n USING(entity_id) JOIN graph_revision g USING(graph_id) JOIN version_ref r USING(source_id) LEFT JOIN edge_membership m ON (m.graph_id,m.source_node)=(n.graph_id,n.node_id)
WHERE e.name='int4_sum' GROUP BY r.version_label,n.name,n.line ORDER BY r.version_label;
-- A test of sparse membership on a branching history. These are artificial fixture revisions,
-- not Postgres releases or new observations. Run inside a rolled-back transaction.
BEGIN;
INSERT INTO source_revision VALUES ('fixture:A'),('fixture:B'),('fixture:C'),('fixture:D');
INSERT INTO version_ref VALUES (999,'fixture-A','snapshot','fixture:A'),(999,'fixture-B','snapshot','fixture:B'),(999,'fixture-C','snapshot','fixture:C'),(999,'fixture-D','snapshot','fixture:D');
INSERT INTO source_parent VALUES ('fixture:B','fixture:A'),('fixture:C','fixture:A'),('fixture:D','fixture:C');
INSERT INTO graph_revision VALUES (101,'fixture:A','fixture'),(102,'fixture:B','fixture'),(103,'fixture:C','fixture'),(104,'fixture:D','fixture');
INSERT INTO entity VALUES (900001,'fixture.c','fixture:F:A','A','version-local'),(900002,'fixture.c','fixture:F:B','B','version-local');
INSERT INTO node_version SELECT g,n,900000+n,'fixture.c',n,1,chr(64+n),'fixture:F:'||chr(64+n),'[]'::jsonb FROM generate_series(101,104) g CROSS JOIN generate_series(1,2) n;
INSERT INTO edge_catalog VALUES (900001,900001,900002,'static-direct');
-- A -> B absent in A, appears in B, absent in sibling C, appears in D.
INSERT INTO edge_membership VALUES (102,900001,1,2,1),(104,900001,1,2,1);
DO $$ BEGIN
 IF (SELECT array_agg(graph_id ORDER BY graph_id) FROM edge_membership WHERE edge_id=900001) IS DISTINCT FROM ARRAY[102,104] THEN RAISE EXCEPTION 'sparse membership'; END IF;
 RAISE NOTICE 'branch fixture PASS (synthetic, rolled back)';
END $$;
SELECT r.version_label, EXISTS(SELECT 1 FROM edge_membership m WHERE m.graph_id=g.graph_id AND m.edge_id=900001) edge_present FROM version_ref r JOIN graph_revision g USING(source_id) WHERE r.major=999 ORDER BY r.version_label;
ROLLBACK;
SELECT count(*) fixture_rows_remaining FROM version_ref WHERE major=999;
