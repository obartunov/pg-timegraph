#!/usr/bin/env python3
"""Merge runtime cases without identifying machine blocks across builds."""
import hashlib
import json
import pathlib
import sys
from collections import defaultdict


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'runtime')
    output_path = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else root / 'graph.json')
    builds, functions, blocks, edges, transitions, case_refs = [], {}, {}, {}, [], []
    for optimization in ('O0', 'O2'):
        traces = []
        for index in range(4):
            path = root / optimization / f'case{index}-runtime.json'
            traces.append(json.loads(path.read_text()))
            case_refs.append({
                'optimization': optimization, 'case': f'case{index}',
                'path': str(path), 'sha256': sha256(path)
            })
        build_id = traces[0]['build']['binarySha256']
        assert all(t['build']['binarySha256'] == build_id for t in traces)
        prefix = build_id[:16]
        builds.append({
            'id': prefix, 'optimization': optimization, **traces[0]['build'],
            'staticProvenance': traces[0]['staticProvenance'],
            'fridaVersion': traces[0]['runtime']['fridaVersion']
        })
        static_graph = json.loads(pathlib.Path(
            traces[0]['staticProvenance']['graph']).read_text())

        def function_node(name, rva=None):
            key = (build_id, name)
            if key not in functions:
                matches = [f for f in static_graph['functions'] if f['name'] == name]
                relation = {'status': 'unmapped', 'sourceFunction': None}
                if len(matches) == 1:
                    relation = {'status': 'candidate-by-source-hash-and-unique-name',
                                'sourceFunction': matches[0]['id'],
                                'pgkgJoinKey': matches[0]['pgkg_join_key']}
                functions[key] = {
                    'id': f'{prefix}:function:{name}', 'kind': 'runtime-function',
                    'build': prefix, 'name': name, 'symbolRva': rva,
                    'observedCases': set(), 'blockCount': 0,
                    'sourceRelation': relation
                }
            elif rva is not None:
                old = functions[key]['symbolRva']
                assert old is None or old == rva
                functions[key]['symbolRva'] = rva
            return functions[key]

        for trace in traces:
            case = trace['case']
            for call in trace['calls']:
                if call['caller']:
                    function_node(call['caller'])['observedCases'].add(case)
                if call['target']:
                    function_node(call['target'], call['targetRva'])['observedCases'].add(case)
                if not call['caller'] or not call['target']:
                    continue
                key = (build_id, call['caller'], call['target'])
                edge = edges.setdefault(key, {
                    'kind': 'OBSERVED_CALL', 'build': prefix,
                    'caller': f'{prefix}:function:{call["caller"]}',
                    'target': f'{prefix}:function:{call["target"]}',
                    'count': 0, 'cases': set(), 'callSites': set()
                })
                edge['count'] += 1
                edge['cases'].add(case)
                edge['callSites'].add((call['locationRva'],
                                       json.dumps(call['callerSource'], sort_keys=True)))

            previous = None
            for block in trace['blocks']:
                function_node(block['symbol'])['observedCases'].add(case)
                key = (build_id, block['startRva'])
                node = blocks.setdefault(key, {
                    'id': f'{prefix}:block:{block["startRva"]:x}',
                    'kind': 'runtime-machine-block', 'build': prefix,
                    'startRva': block['startRva'], 'endRva': block['endRva'],
                    'function': f'{prefix}:function:{block["symbol"]}',
                    'startSource': block['startSource'],
                    'sourceLocations': {}, 'cases': set(),
                    'predicateRelations': defaultdict(set),
                    'conditionRelations': defaultdict(set)
                })
                assert node['endRva'] == block['endRva']
                node['cases'].add(case)
                for location in block['sourceLocations']:
                    key_location = json.dumps(location, sort_keys=True)
                    node['sourceLocations'][key_location] = location
                relation = block['predicateRelation']
                for predicate_id in ([relation['predicateId']] if relation.get('predicateId')
                                     else relation.get('candidatePredicateIds', [])):
                    node['predicateRelations'][relation['status']].add(predicate_id)
                relation = block['conditionRelation']
                for group_id in ([relation['conditionGroup']] if relation.get('conditionGroup')
                                 else relation.get('candidateConditionGroups', [])):
                    node['conditionRelations'][relation['status']].add(group_id)
                if previous is not None:
                    transitions.append({
                        'kind': 'NEXT_OBSERVED_IN_MODULE', 'build': prefix,
                        'case': case, 'from': previous, 'to': node['id'],
                        'directMachineEdge': None,
                        'reason': 'non-module execution and return events are outside the exported trace'
                    })
                previous = node['id']

    for function in functions.values():
        function['observedCases'] = sorted(function['observedCases'])
        function['blockCount'] = sum(block['function'] == function['id']
                                     for block in blocks.values())
    clean_blocks = []
    for block in blocks.values():
        block['cases'] = sorted(block['cases'])
        block['sourceLocations'] = list(block['sourceLocations'].values())
        block['predicateRelations'] = {status: sorted(ids) for status, ids in
                                       block['predicateRelations'].items()}
        block['conditionRelations'] = {status: sorted(ids) for status, ids in
                                       block['conditionRelations'].items()}
        clean_blocks.append(block)
    clean_edges = []
    for edge in edges.values():
        edge['cases'] = sorted(edge['cases'])
        edge['callSites'] = [{'locationRva': rva, 'source': json.loads(source)}
                             for rva, source in sorted(edge['callSites'],
                                                       key=lambda item: item[0])]
        clean_edges.append(edge)
    output = {
        'schema': 'pgkg-b01-runtime-graph',
        'builds': builds,
        'nodes': list(functions.values()) + clean_blocks,
        'callEdges': clean_edges,
        'orderedTransitions': transitions,
        'cases': case_refs,
        'limitations': [
            'Function and block node IDs are build-specific',
            'Source function relations are candidates, not verified joins to original PGKG IDs',
            'OBSERVED_CALL comes from execution call events',
            'NEXT_OBSERVED_IN_MODULE is ordering, not a proven direct CFG edge',
            'Coverage predicates remain an independent source-level control'
        ]
    }
    output_path.write_text(json.dumps(output, indent=2) + '\n')
    print(f'PASS: merged {len(builds)} builds, {len(case_refs)} cases, '
          f'{len(functions)} function nodes, {len(clean_blocks)} block nodes, '
          f'{len(clean_edges)} observed call edges')


if __name__ == '__main__':
    main()
