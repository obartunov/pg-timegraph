#!/usr/bin/env python3
"""Verify B01 runtime evidence without equating machine and source CFGs."""
import hashlib
import json
import pathlib
import sys


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edge_count(trace, caller, target):
    return sum(edge['count'] for edge in trace['dynamicCallEdges']
               if edge['caller'] == caller and edge['target'] == target)


def decide_path(trace):
    return [(block['startRva'],
             (block['startSource'] or {}).get('line'),
             (block['startSource'] or {}).get('column'),
             block['conditionRelation'].get('conditionGroup'))
            for block in trace['blocks'] if block['symbol'] == 'decide']


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'runtime')
    summaries = []
    for optimization in ('O0', 'O2'):
        graph_path = pathlib.Path(optimization) / 'graph.json'
        graph = json.loads(graph_path.read_text())
        static_predicates = [p for p in graph['predicates']
                             if p['function'].endswith(':decide')]
        evaluated = [sum(p['observations'][f'case{i}']['true'] +
                         p['observations'][f'case{i}']['false'] > 0
                         for p in static_predicates) for i in range(4)]
        assert evaluated == [3, 2, 1, 3], evaluated

        traces = []
        for case in range(4):
            path = root / optimization / f'case{case}-runtime.json'
            trace = json.loads(path.read_text())
            traces.append(trace)
            assert trace['schema'] == 'pgkg-b01-runtime'
            assert trace['case'] == f'case{case}'
            assert trace['runtime']['mainEntries'] == 1
            assert trace['runtime']['mainLeaves'] == 1
            assert trace['runtime']['mainReturnValues'] == ['0x0']
            assert not trace['runtime']['agentErrors']
            assert not trace['observation']['compileEventsUsed']
            assert trace['observation']['blockCount'] > 0
            assert trace['staticProvenance']['graphSha256'] == sha256(graph_path)
            assert trace['staticProvenance']['sourceSha256'] == graph['sha256']
            assert '-fno-inline' in trace['build']['buildCommand']
            assert edge_count(trace, 'main', 'decide') == 1
            expected_record = 1 if optimization == 'O0' else 0
            assert edge_count(trace, 'decide', 'record_action') == expected_record
            sequences = [event['sequence'] for event in trace['executionTrace']]
            assert sequences == sorted(set(sequences)) and len(sequences) > 0
            assert all(block['mappingStatus'] == 'mapped' for block in trace['blocks'])
            assert all(call['relationStatus'] == 'resolved' for call in trace['calls'])
            binary = pathlib.Path(trace['build']['binary'])
            if binary.exists():
                assert sha256(binary) == trace['build']['binarySha256']

        assert len({trace['build']['binarySha256'] for trace in traces}) == 1
        assert len({trace['build']['buildId'] for trace in traces}) == 1
        paths = [decide_path(trace) for trace in traces]
        assert len({tuple(path) for path in paths}) == 4
        group_counts = [sum(block['conditionRelation']['status'] == 'mapped-group'
                            and block['conditionRelation'].get('conditionGroup', '').endswith(':decide:if:8:9')
                            for block in trace['blocks'] if block['symbol'] == 'decide')
                        for trace in traces]
        assert group_counts[0] > 0 and group_counts[1] > 0
        assert group_counts[2] == 0 and group_counts[3] > 0
        summaries.append((optimization, traces[0]['build']['binarySha256'],
                          group_counts, [trace['observation']['blockCount'] for trace in traces]))

    merged_path = root / 'graph.json'
    merged = json.loads(merged_path.read_text())
    assert merged['schema'] == 'pgkg-b01-runtime-graph'
    for case in merged['cases']:
        assert sha256(pathlib.Path(case['path'])) == case['sha256']
    for optimization, digest, groups, blocks in summaries:
        prefix = digest[:16]
        call_edges = [edge for edge in merged['callEdges'] if edge['build'] == prefix]
        main_decide = [edge for edge in call_edges
                       if edge['caller'].endswith(':main') and edge['target'].endswith(':decide')]
        assert len(main_decide) == 1 and main_decide[0]['count'] == 4
        record = [edge for edge in call_edges if edge['target'].endswith(':record_action')]
        assert len(record) == (1 if optimization == 'O0' else 0)
        if record:
            assert record[0]['count'] == 4
        print(f'PASS {optimization}: ordered execution, main->decide, distinct short-circuit paths; '
              f'sha256={digest}; conditionBlocks={groups}; totalBlocks={blocks}')
    print('PASS: merged graph preserves build identity and per-case provenance')
    print('PASS: O0 observes record_action; O2 removes it; source coverage remains an independent atom-level control')


if __name__ == '__main__':
    main()
