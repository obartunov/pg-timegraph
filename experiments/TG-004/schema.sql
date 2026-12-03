\set ON_ERROR_STOP on
CREATE SCHEMA tg;
SET search_path=tg,public;
CREATE TABLE source_revision(source_id text PRIMARY KEY);
-- Multiple labels can point to the same exact source revision; a development label is not a release tag.
CREATE TABLE version_ref(major int NOT NULL,version_label text NOT NULL,stage text NOT NULL CHECK(stage IN ('beta','development','release','rc','snapshot')),source_id text NOT NULL REFERENCES source_revision,PRIMARY KEY(major,version_label,source_id));
-- Commit ancestry is a DAG; version labels never define parentage.
CREATE TABLE source_parent(child_id text REFERENCES source_revision, parent_id text REFERENCES source_revision, PRIMARY KEY(child_id,parent_id), CHECK(child_id<>parent_id));
CREATE INDEX source_release_idx ON version_ref(version_label,source_id);
CREATE TABLE graph_revision(graph_id int PRIMARY KEY,source_id text NOT NULL REFERENCES source_revision,extraction_manifest_sha256 text NOT NULL, UNIQUE(source_id,extraction_manifest_sha256));
CREATE TABLE graph_load(graph_id int, major int, version_label text, stage text, source_id text, extraction_manifest_sha256 text);
\copy graph_load FROM 'input/graph_revision.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
INSERT INTO source_revision SELECT DISTINCT source_id FROM graph_load;
INSERT INTO version_ref SELECT DISTINCT major,version_label,stage,source_id FROM graph_load;
INSERT INTO graph_revision SELECT graph_id,source_id,extraction_manifest_sha256 FROM graph_load;
DROP TABLE graph_load;
CREATE TABLE entity(entity_id int PRIMARY KEY,file text NOT NULL,usr text NOT NULL,name text NOT NULL,match_class text NOT NULL CHECK(match_class IN ('candidate-path-usr-name','version-local')));
CREATE INDEX entity_name_idx ON entity(name,entity_id);
CREATE TABLE node_version(graph_id int REFERENCES graph_revision, node_id int, entity_id int REFERENCES entity, file text NOT NULL,line int NOT NULL,col int NOT NULL,name text NOT NULL,usr text NOT NULL,variants jsonb NOT NULL, PRIMARY KEY(graph_id,node_id), UNIQUE(graph_id,entity_id));
CREATE INDEX node_entity_versions ON node_version(entity_id,graph_id);
CREATE TABLE coverage(graph_id int REFERENCES graph_revision,file text,status text NOT NULL,configured boolean NOT NULL,flags jsonb NOT NULL,PRIMARY KEY(graph_id,file));
CREATE TABLE edge_catalog(edge_id int PRIMARY KEY,source_entity int REFERENCES entity,target_entity int REFERENCES entity,kind text NOT NULL, UNIQUE(source_entity,target_entity,kind));
-- Optional pair-specific comparison, never the canonical version-membership index.
CREATE TABLE edge_pair_comparison(left_graph int REFERENCES graph_revision,right_graph int REFERENCES graph_revision,edge_id int REFERENCES edge_catalog,version_mask int NOT NULL CHECK(version_mask BETWEEN 1 AND 3),common_configured_c_units boolean NOT NULL,PRIMARY KEY(left_graph,right_graph,edge_id),CHECK(left_graph<>right_graph));
CREATE TABLE edge_load(edge_id int,source_entity int,target_entity int,kind text,version_mask int,common_configured_c_units boolean);
CREATE TABLE edge_membership(graph_id int REFERENCES graph_revision,edge_id int REFERENCES edge_catalog,source_node int NOT NULL,target_node int NOT NULL,static_site_count int,PRIMARY KEY(graph_id,edge_id),FOREIGN KEY(graph_id,source_node) REFERENCES node_version(graph_id,node_id),FOREIGN KEY(graph_id,target_node) REFERENCES node_version(graph_id,node_id),UNIQUE(graph_id,source_node,target_node));
CREATE INDEX edge_membership_reverse ON edge_membership(graph_id,target_node,source_node);
CREATE INDEX edge_versions ON edge_membership(edge_id,graph_id);
CREATE TABLE ambiguous_old_edge(raw_index int PRIMARY KEY,source_file text,source_usr text,source_name text,target_file text,target_usr text,target_name text,source_candidates int,target_candidates int);
CREATE TABLE trace(trace_id text PRIMARY KEY,graph_id int REFERENCES graph_revision,postgres_sha256 text NOT NULL,module_sha256 text,variant text NOT NULL,metadata jsonb NOT NULL, UNIQUE(graph_id,trace_id));
CREATE INDEX trace_version_variant ON trace(graph_id,variant,trace_id);
CREATE TABLE trace_event(trace_id text,pos int,graph_id int NOT NULL,kind text NOT NULL,t_ns bigint NOT NULL,end_ns bigint,node_id int,candidate_node_id int,evidence jsonb NOT NULL,PRIMARY KEY(trace_id,pos),FOREIGN KEY(graph_id,trace_id) REFERENCES trace(graph_id,trace_id),FOREIGN KEY(graph_id,node_id) REFERENCES node_version(graph_id,node_id),FOREIGN KEY(graph_id,candidate_node_id) REFERENCES node_version(graph_id,node_id));
CREATE TABLE trace_feature(graph_id int,kind text,feature text,trace_id text,event_count int NOT NULL CHECK(event_count>0),first_pos int NOT NULL,last_pos int NOT NULL,PRIMARY KEY(graph_id,kind,feature,trace_id),FOREIGN KEY(graph_id,trace_id) REFERENCES trace(graph_id,trace_id));
CREATE INDEX trace_feature_across_versions ON trace_feature(kind,feature,graph_id,trace_id);
CREATE TABLE trace_feature_position(graph_id int,kind text,feature text,trace_id text,pos int,PRIMARY KEY(graph_id,kind,feature,trace_id,pos),FOREIGN KEY(graph_id,kind,feature,trace_id) REFERENCES trace_feature,FOREIGN KEY(trace_id,pos) REFERENCES trace_event);
\timing on
\copy entity FROM 'input/entity.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy node_version FROM 'input/node_version.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy coverage FROM 'input/coverage.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy edge_load FROM 'input/edge_catalog.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
INSERT INTO edge_catalog SELECT edge_id,source_entity,target_entity,kind FROM edge_load;
INSERT INTO edge_pair_comparison SELECT 1,2,edge_id,version_mask,common_configured_c_units FROM edge_load;
DROP TABLE edge_load;
\copy edge_membership FROM 'input/edge_membership.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy ambiguous_old_edge FROM 'input/ambiguous_old_edge.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy trace FROM 'input/trace.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy trace_event FROM 'input/trace_event.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy trace_feature FROM 'input/trace_feature.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
\copy trace_feature_position FROM 'input/trace_feature_position.tsv' WITH (FORMAT csv, DELIMITER E'\t', NULL '\N')
ANALYZE;
