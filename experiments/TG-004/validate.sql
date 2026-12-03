\set ON_ERROR_STOP on
SET search_path=tg,public;
DO $$ DECLARE c int; BEGIN
  IF (SELECT count(*) FROM node_version WHERE graph_id=1)<>23973 OR (SELECT count(*) FROM node_version WHERE graph_id=2)<>22848 THEN RAISE EXCEPTION 'node counts'; END IF;
  IF (SELECT count(*) FROM edge_membership WHERE graph_id=1)<>124595 OR (SELECT count(*) FROM edge_membership WHERE graph_id=2)<>121172 THEN RAISE EXCEPTION 'edge counts'; END IF;
  IF (SELECT count(*) FROM ambiguous_old_edge)<>1662 THEN RAISE EXCEPTION 'ambiguous edges'; END IF;
  IF EXISTS(SELECT 1 FROM edge_membership m JOIN edge_catalog e USING(edge_id) JOIN node_version s ON (s.graph_id,s.node_id)=(m.graph_id,m.source_node) JOIN node_version t ON (t.graph_id,t.node_id)=(m.graph_id,m.target_node) WHERE e.source_entity<>s.entity_id OR e.target_entity<>t.entity_id) THEN RAISE EXCEPTION 'incorrect edge mapping'; END IF;
  IF EXISTS(SELECT 1 FROM edge_pair_comparison e LEFT JOIN (SELECT edge_id,sum(1<<(graph_id-1)) mask FROM edge_membership WHERE graph_id IN (1,2) GROUP BY edge_id) m USING(edge_id) WHERE e.left_graph=1 AND e.right_graph=2 AND e.version_mask IS DISTINCT FROM m.mask) THEN RAISE EXCEPTION 'mask mismatch'; END IF;
  IF EXISTS(SELECT 1 FROM trace_feature f LEFT JOIN (SELECT graph_id,kind,feature,trace_id,count(*) n,min(pos) lo,max(pos) hi FROM trace_feature_position GROUP BY 1,2,3,4) p USING(graph_id,kind,feature,trace_id) WHERE f.event_count IS DISTINCT FROM p.n OR f.first_pos IS DISTINCT FROM p.lo OR f.last_pos IS DISTINCT FROM p.hi) THEN RAISE EXCEPTION 'positions'; END IF;
  IF (SELECT array_agg(trace_id ORDER BY trace_id) FROM trace_feature WHERE graph_id=2 AND kind='obligation-fail' AND feature='SUM-I1') IS DISTINCT FROM ARRAY['TG002:mutant_all_null','TG002:mutant_masked','TG002:mutant_mixed'] THEN RAISE EXCEPTION 'semantic oracle'; END IF;
  IF EXISTS(SELECT 1 FROM trace WHERE graph_id=1) THEN RAISE EXCEPTION 'invented earlier trace'; END IF;
  IF (SELECT sum(event_count) FROM trace_feature WHERE graph_id=2 AND kind='observed-caller-entity')<>36 THEN RAISE EXCEPTION 'runtime edge counts'; END IF;
  IF (SELECT sum(event_count) FROM trace_feature WHERE graph_id=2 AND kind='wait-sample-resource' AND feature='transactionid')<>4 THEN RAISE EXCEPTION 'wait counts'; END IF;
  -- Deliberately try a wrong-version event. A matching local node number is not sufficient.
  BEGIN
    INSERT INTO trace_event VALUES('TG002:good_mixed',99999,1,'phase-association',0,NULL,NULL,NULL,'{}');
    RAISE EXCEPTION 'cross-version foreign key accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  RAISE NOTICE 'TG004 SQL ORACLES PASS';
END $$;
SELECT r.version_label, count(*) nodes FROM node_version n JOIN graph_revision g USING(graph_id) JOIN version_ref r USING(source_id) GROUP BY 1 ORDER BY 1;
SELECT version_mask,count(*) total,count(*) FILTER(WHERE common_configured_c_units) scoped_candidates FROM edge_pair_comparison WHERE left_graph=1 AND right_graph=2 GROUP BY 1 ORDER BY 1;
SELECT r.version_label,t.variant,t.trace_id,f.kind,f.feature,f.event_count FROM trace_feature f JOIN trace t USING(graph_id,trace_id) JOIN graph_revision g USING(graph_id) JOIN version_ref r USING(source_id) WHERE f.kind IN ('obligation-fail','wait-sample-resource') ORDER BY t.trace_id;
-- Historical trace lookup: no results means NO_OBSERVATIONS, not proof of no violation.
SELECT r.version_label,count(t.trace_id) real_traces FROM version_ref r JOIN graph_revision g USING(source_id) LEFT JOIN trace t USING(graph_id) GROUP BY 1 ORDER BY 1;
-- Example of a cross-version candidate identity, not proof of unchanged implementation.
SELECT r.version_label,n.name,n.file,n.line,e.entity_id,e.match_class FROM entity e JOIN node_version n USING(entity_id) JOIN graph_revision g USING(graph_id) JOIN version_ref r USING(source_id) WHERE e.name IN ('int4_sum','ExecAggPlainTransByVal') ORDER BY e.name,r.version_label;
-- Verify all static edges are distinct from runtime evidence and export an actual version-filtered adjacency plan.
EXPLAIN (ANALYZE,BUFFERS,TIMING OFF) SELECT m.target_node FROM edge_membership m WHERE graph_id=2 AND source_node=16541;
SELECT relname,pg_relation_size(oid) heap_bytes,pg_indexes_size(oid) index_bytes,pg_total_relation_size(oid) total_bytes FROM pg_class WHERE relnamespace='tg'::regnamespace AND relkind='r' ORDER BY relname;
