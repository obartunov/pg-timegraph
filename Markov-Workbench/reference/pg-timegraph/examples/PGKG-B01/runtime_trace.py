#!/usr/bin/env python3
"""Collect ordered Frida execution events and join them to DWARF/source evidence.

Scope: one owned native fixture, one process, its main thread and one main-module.
No PostgreSQL execution or exact source-predicate reconstruction is implied.
"""
import argparse
import hashlib
import json
import os
import pathlib
import platform
import re
import subprocess
import sys
import threading
from collections import Counter

import frida
from elftools.elf.elffile import ELFFile


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def text(value):
    return value.decode('utf-8', 'replace') if isinstance(value, bytes) else str(value)


def address(value):
    return int(value, 0) if isinstance(value, str) else int(value)


class NativeImage:
    def __init__(self, path):
        self.path = path.resolve()
        self.handle = open(self.path, 'rb')
        self.elf = ELFFile(self.handle)
        self.elf_type = self.elf.header['e_type']
        if self.elf_type != 'ET_DYN':
            raise ValueError('runtime prototype requires a PIE executable (ET_DYN)')
        self.symbols = self._symbols()
        self.build_id = self._build_id()
        self.compiler_comment = self._compiler_comment()
        self.line_intervals = self._line_intervals()
        self.instructions = self._instructions()

    def close(self):
        self.handle.close()

    def _symbols(self):
        found = {}
        for section in self.elf.iter_sections():
            if section.header['sh_type'] not in ('SHT_SYMTAB', 'SHT_DYNSYM'):
                continue
            for symbol in section.iter_symbols():
                if symbol['st_info']['type'] != 'STT_FUNC':
                    continue
                if symbol['st_shndx'] == 'SHN_UNDEF' or not symbol.name:
                    continue
                start = int(symbol['st_value'])
                size = int(symbol['st_size'])
                item = {'name': symbol.name, 'rva': start, 'size': size,
                        'table': section.name}
                old = found.get(symbol.name)
                if old is None or (old['size'] == 0 and size > 0):
                    found[symbol.name] = item
        return found

    def symbol_at(self, rva):
        candidates = []
        for symbol in self.symbols.values():
            extent = max(symbol['size'], 1)
            if symbol['rva'] <= rva < symbol['rva'] + extent:
                candidates.append(symbol)
        if not candidates:
            return None
        candidates.sort(key=lambda s: (s['rva'] != rva, s['size'] or 1 << 60,
                                       s['name']))
        return dict(candidates[0])

    def _build_id(self):
        section = self.elf.get_section_by_name('.note.gnu.build-id')
        if section is None:
            return None
        for note in section.iter_notes():
            if note['n_type'] == 'NT_GNU_BUILD_ID':
                value = note['n_desc']
                return value.hex() if isinstance(value, bytes) else str(value)
        return None

    def _compiler_comment(self):
        section = self.elf.get_section_by_name('.comment')
        if section is None:
            return None
        return [s for s in text(section.data()).split('\0') if s]

    def _line_intervals(self):
        dwarf = self.elf.get_dwarf_info()
        intervals = []
        for cu in dwarf.iter_CUs():
            program = dwarf.line_program_for_CU(cu)
            if program is None:
                continue
            comp_dir = text(cu.get_top_DIE().attributes.get(
                'DW_AT_comp_dir').value) if cu.get_top_DIE().attributes.get(
                    'DW_AT_comp_dir') else ''
            entries = [e for e in program.get_entries() if e.state is not None]
            for index, entry in enumerate(entries):
                state = entry.state
                if state.end_sequence:
                    continue
                end = None
                for following in entries[index + 1:]:
                    candidate = int(following.state.address)
                    if candidate > int(state.address):
                        end = candidate
                        break
                    if following.state.end_sequence:
                        break
                if end is None:
                    continue
                file_entry = program['file_entry'][state.file - 1]
                name = text(file_entry.name)
                directory = comp_dir
                if file_entry.dir_index:
                    directory = text(program['include_directory'][
                        file_entry.dir_index - 1])
                full = name if os.path.isabs(name) else os.path.normpath(
                    os.path.join(directory, name))
                intervals.append({
                    'start': int(state.address), 'end': end,
                    'file': full, 'line': int(state.line),
                    'column': int(state.column),
                    'is_stmt': bool(state.is_stmt),
                    'basic_block': bool(state.basic_block),
                    'prologue_end': bool(state.prologue_end),
                    'epilogue_begin': bool(state.epilogue_begin),
                    'discriminator': int(getattr(state, 'discriminator', 0))
                })
        return intervals

    def source_at(self, rva):
        candidates = [dict(row) for row in self.line_intervals
                      if row['start'] <= rva < row['end']]
        if not candidates:
            return None
        latest = max(row['start'] for row in candidates)
        candidates = [row for row in candidates if row['start'] == latest]
        unique = {(r['file'], r['line'], r['column'], r['discriminator']): r
                  for r in candidates}
        rows = list(unique.values())
        result = rows[0]
        if len(rows) > 1:
            result['ambiguous_rows'] = rows
        return result

    def _instructions(self):
        output = subprocess.check_output([
            'objdump', '-d', '--no-show-raw-insn', '-w', str(self.path)
        ], text=True)
        result = []
        for line in output.splitlines():
            match = re.match(r'^\s*([0-9a-fA-F]+):\s+(\S.*)$', line)
            if match:
                result.append((int(match.group(1), 16), match.group(2)))
        return result

    def block_instructions(self, start, end):
        return [(pc, op) for pc, op in self.instructions if start <= pc < end]


def source_name_matches(observed, expected):
    return observed == expected or pathlib.PurePath(observed).name == pathlib.PurePath(expected).name


def location_in_range(location, source_range, expected_source):
    if not source_name_matches(location['file'], expected_source):
        return None
    line, column = location['line'], location['column']
    first_line, first_col, last_line, last_col = source_range
    if not first_line <= line <= last_line:
        return None
    if column == 0:
        return 'line-only'
    if line == first_line and column < first_col:
        return None
    if line == last_line and column > last_col:
        return None
    return 'line-column'


def public_location(location):
    if location is None:
        return None
    keys = ('file', 'line', 'column', 'is_stmt', 'basic_block',
            'prologue_end', 'epilogue_begin', 'discriminator')
    return {key: location[key] for key in keys}


def map_block(image, block, predicates, expected_source):
    start, end = block['startRva'], block['endRva']
    instructions = image.block_instructions(start, end)
    start_source = image.source_at(start)
    locations = []
    for pc, operation in instructions:
        source = image.source_at(pc)
        if source is not None:
            locations.append((pc, source))
    unique_locations = {}
    for pc, source in locations:
        key = (source['file'], source['line'], source['column'],
               source['discriminator'])
        unique_locations[key] = public_location(source)

    candidates = {}
    for pc, source in locations:
        for predicate in predicates:
            precision = location_in_range(source, predicate['range'], expected_source)
            if precision is None:
                continue
            item = candidates.setdefault(predicate['id'], {
                'predicateId': predicate['id'],
                'function': predicate['function'],
                'text': predicate['text'],
                'precisions': set(),
                'instructionRvas': set()
            })
            item['precisions'].add(precision)
            item['instructionRvas'].add(pc)
    candidate_list = []
    for item in candidates.values():
        item['precisions'] = sorted(item['precisions'])
        item['instructionRvas'] = [hex(pc) for pc in sorted(item['instructionRvas'])]
        candidate_list.append(item)
    candidate_list.sort(key=lambda item: item['predicateId'])
    exact = [item for item in candidate_list if 'line-column' in item['precisions']]
    if len(exact) == 1:
        relation = {'status': 'mapped', 'predicateId': exact[0]['predicateId'],
                    'basis': 'unique DWARF line-column overlap'}
    elif len(candidate_list) == 1 and not exact:
        relation = {'status': 'line-only', 'predicateId': candidate_list[0]['predicateId'],
                    'basis': 'unique line-only candidate; atom outcome not inferred'}
    elif candidate_list:
        relation = {'status': 'ambiguous',
                    'candidatePredicateIds': [item['predicateId'] for item in candidate_list],
                    'basis': 'multiple source atoms/conditions overlap this machine block'}
    else:
        relation = {'status': 'unmapped', 'basis': 'no source-predicate range overlap'}

    groups = {}
    for predicate in predicates:
        group = groups.setdefault(predicate['group'], {
            'id': predicate['group'], 'function': predicate['function'],
            'ranges': []
        })
        group['ranges'].append(predicate['range'])
    for group in groups.values():
        group['range'] = [min(r[0] for r in group['ranges']),
                          min(r[1] for r in group['ranges'] if r[0] == min(x[0] for x in group['ranges'])),
                          max(r[2] for r in group['ranges']),
                          max(r[3] for r in group['ranges'] if r[2] == max(x[2] for x in group['ranges']))]
    group_candidates = set()
    for pc, source in locations:
        for group_id, group in groups.items():
            if location_in_range(source, group['range'], expected_source):
                group_candidates.add(group_id)
    if len(group_candidates) == 1:
        group_relation = {'status': 'mapped-group',
                          'conditionGroup': next(iter(group_candidates)),
                          'basis': 'DWARF location lies between the first and last source atom'}
    elif group_candidates:
        group_relation = {'status': 'ambiguous',
                          'candidateConditionGroups': sorted(group_candidates)}
    else:
        group_relation = {'status': 'unmapped'}

    symbol = image.symbol_at(start)
    return {
        **block,
        'symbol': symbol['name'] if symbol else None,
        'startSource': public_location(start_source),
        'sourceLocations': list(unique_locations.values()),
        'instructions': [{'rva': hex(pc), 'text': op} for pc, op in instructions],
        'predicateRelation': relation,
        'predicateCandidates': candidate_list,
        'conditionRelation': group_relation,
        'mappingStatus': 'mapped' if start_source else 'unmapped'
    }


def parse_event(raw, sequence, base, module_size):
    kind = raw[0]
    if kind == 'block':
        start, end = address(raw[1]), address(raw[2])
        in_module = base <= start < base + module_size
        event = {'sequence': sequence, 'kind': kind,
                 'start': hex(start), 'end': hex(end), 'inModule': in_module}
        if in_module:
            event.update(startRva=start - base, endRva=end - base)
        return event
    if kind == 'call':
        location, target = address(raw[1]), address(raw[2])
        location_in = base <= location < base + module_size
        target_in = base <= target < base + module_size
        event = {'sequence': sequence, 'kind': kind,
                 'location': hex(location), 'target': hex(target),
                 'depth': int(raw[3]), 'locationInModule': location_in,
                 'targetInModule': target_in,
                 'inModule': location_in or target_in}
        if location_in:
            event['locationRva'] = location - base
        if target_in:
            event['targetRva'] = target - base
        return event
    return {'sequence': sequence, 'kind': kind, 'raw': raw, 'inModule': False}


def collect(binary, arguments, agent_source, timeout):
    device = frida.get_local_device()
    pid = device.spawn([str(binary.path), *arguments])
    session = device.attach(pid)
    detached = threading.Event()
    control, batches, errors = [], [], []
    detach_info = []

    def on_detached(reason, crash):
        detach_info.append({'reason': str(reason), 'crash': str(crash) if crash else None})
        detached.set()

    def on_message(message, data):
        if message['type'] == 'error':
            errors.append({'source': 'script', 'detail': message})
            return
        if message['type'] != 'send':
            errors.append({'source': 'message', 'detail': message})
            return
        payload = message['payload']
        if payload.get('kind') == 'stalker-batch':
            batches.append(payload)
        elif payload.get('kind') == 'agent-error':
            errors.append({'source': 'agent', 'detail': payload})
        else:
            control.append(payload)

    session.on('detached', on_detached)
    script = session.create_script(agent_source)
    script.on('message', on_message)
    try:
        script.load()
        main_rva = binary.symbols['main']['rva']
        script.exports_sync.start({
            'moduleName': binary.path.name,
            'mainRva': hex(main_rva)
        })
        device.resume(pid)
        if not detached.wait(timeout):
            device.kill(pid)
            raise TimeoutError(f'process did not detach within {timeout}s')
    finally:
        try:
            script.unload()
        except Exception:
            pass
        try:
            session.detach()
        except Exception:
            pass
    return control, batches, errors, detach_info


def dynamic_edges(calls):
    grouped = {}
    for call in calls:
        if call['target'] is None:
            continue
        key = (call['caller'], call['target'])
        edge = grouped.setdefault(key, {
            'caller': call['caller'], 'target': call['target'],
            'count': 0, 'firstSequence': call['sequence'],
            'callSiteRvas': set()
        })
        edge['count'] += 1
        if call['locationRva'] is not None:
            edge['callSiteRvas'].add(call['locationRva'])
    result = []
    for edge in grouped.values():
        edge['callSiteRvas'] = [hex(pc) for pc in sorted(edge['callSiteRvas'])]
        result.append(edge)
    return sorted(result, key=lambda e: e['firstSequence'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=pathlib.Path, required=True)
    parser.add_argument('--source', type=pathlib.Path, required=True)
    parser.add_argument('--graph', type=pathlib.Path, required=True)
    parser.add_argument('--case', required=True)
    parser.add_argument('--out', type=pathlib.Path, required=True)
    parser.add_argument('--agent', type=pathlib.Path,
                        default=pathlib.Path(__file__).with_name('frida_agent.js'))
    parser.add_argument('--build-command', default=None)
    parser.add_argument('--timeout', type=float, default=30.0)
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    arguments = args.arguments
    if arguments and arguments[0] == '--':
        arguments = arguments[1:]

    graph_path = args.graph.resolve()
    graph = json.loads(graph_path.read_text())
    source_path = args.source.resolve()
    source_hash = sha256(source_path)
    if source_hash != graph['sha256']:
        raise ValueError('source SHA-256 differs from the static graph source')
    image = NativeImage(args.binary)
    if 'main' not in image.symbols:
        raise ValueError('main symbol is absent; build with symbols retained')

    control, batches, errors, detach_info = collect(
        image, arguments, args.agent.read_text(), args.timeout)
    if errors:
        raise RuntimeError(json.dumps(errors, indent=2))
    ready = [item for item in control if item.get('kind') == 'agent-ready']
    if len(ready) != 1:
        raise RuntimeError(f'expected one agent-ready event, got {len(ready)}')
    module = ready[0]['module']
    base, module_size = address(module['base']), int(module['size'])

    batches.sort(key=lambda batch: batch['batch'])
    batch_numbers = [batch['batch'] for batch in batches]
    if batch_numbers != list(range(len(batches))):
        raise RuntimeError(f'missing or duplicate Stalker batches: {batch_numbers}')
    raw_events = [event for batch in batches for event in batch['events']]
    events = [parse_event(raw, sequence, base, module_size)
              for sequence, raw in enumerate(raw_events)]
    relevant = [event for event in events if event['inModule']]
    raw_blocks = [event for event in relevant if event['kind'] == 'block']
    raw_calls = [event for event in relevant if event['kind'] == 'call']

    blocks = [map_block(image, dict(block), graph['predicates'], graph['source'])
              for block in raw_blocks]
    calls = []
    for event in raw_calls:
        caller_rva = event.get('locationRva')
        target_rva = event.get('targetRva')
        caller = image.symbol_at(caller_rva) if caller_rva is not None else None
        target = image.symbol_at(target_rva) if target_rva is not None else None
        calls.append({
            'sequence': event['sequence'], 'depth': event['depth'],
            'location': event['location'], 'targetAddress': event['target'],
            'locationRva': caller_rva, 'targetRva': target_rva,
            'caller': caller['name'] if caller else None,
            'target': target['name'] if target else None,
            'callerSource': public_location(image.source_at(caller_rva))
                if caller_rva is not None else None,
            'locationInModule': event['locationInModule'],
            'targetInModule': event['targetInModule'],
            'relationStatus': 'resolved' if target else
                ('unmapped-target' if target_rva is not None else 'external-target')
        })

    main_entries = [item for item in control if item.get('kind') == 'main-enter']
    main_leaves = [item for item in control if item.get('kind') == 'main-leave']
    block_counts = Counter(block['symbol'] for block in blocks)
    predicate_statuses = Counter(block['predicateRelation']['status'] for block in blocks)
    group_statuses = Counter(block['conditionRelation']['status'] for block in blocks)
    event_counts = Counter(event['kind'] for event in events)
    relevant_counts = Counter(event['kind'] for event in relevant)
    output = {
        'schema': 'pgkg-b01-runtime',
        'case': args.case,
        'argv': [str(image.path), *arguments],
        'build': {
            'binary': str(image.path), 'binarySha256': sha256(image.path),
            'buildId': image.build_id, 'elfType': image.elf_type,
            'compilerComment': image.compiler_comment,
            'buildCommand': args.build_command,
            'symbolMainRva': hex(image.symbols['main']['rva'])
        },
        'staticProvenance': {
            'graph': str(graph_path), 'graphSha256': sha256(graph_path),
            'source': graph['source'], 'sourceSha256': source_hash,
            'staticCompiler': graph.get('clang')
        },
        'runtime': {
            'fridaVersion': frida.__version__, 'platform': platform.platform(),
            'machine': platform.machine(), 'module': module,
            'detach': detach_info, 'agentErrors': errors,
            'mainEntries': len(main_entries), 'mainLeaves': len(main_leaves),
            'mainReturnValues': [item.get('retval') for item in main_leaves]
        },
        'observation': {
            'eventKinds': ['block', 'call'],
            'compileEventsUsed': False,
            'scope': 'main thread from main entry to return; target module plus calls touching it',
            'rawEventCounts': dict(event_counts),
            'moduleRelevantEventCounts': dict(relevant_counts),
            'batches': len(batches),
            'blockCount': len(blocks),
            'callCountTouchingModule': len(calls),
            'blocksPerSymbol': dict(block_counts),
            'predicateRelationCounts': dict(predicate_statuses),
            'conditionRelationCounts': dict(group_statuses)
        },
        'executionTrace': relevant,
        'blocks': blocks,
        'calls': calls,
        'dynamicCallEdges': dynamic_edges(calls),
        'unmappedBlocks': [
            {'sequence': block['sequence'], 'startRva': hex(block['startRva']),
             'endRva': hex(block['endRva']), 'symbol': block['symbol'],
             'reason': 'no DWARF line row at block start'}
            for block in blocks if block['mappingStatus'] == 'unmapped'
        ],
        'limitations': [
            'Execution observation, not semantic proof or a complete PostgreSQL graph',
            'Main thread only; helper threads and signal handlers are outside this prototype',
            'Only execution events are used; Stalker compile events are excluded',
            'Machine block IDs are build-specific and are not Clang analyzer CFG IDs',
            'DWARF joins are source-location relations, not automatic branch-outcome proof',
            'Line-only and multi-atom relations remain line-only or ambiguous',
            'Non-module execution is counted but not exported as a full system trace'
        ]
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2) + '\n')
    print(json.dumps({
        'case': args.case, 'binarySha256': output['build']['binarySha256'],
        'blocks': len(blocks), 'calls': len(calls),
        'edges': output['dynamicCallEdges'],
        'predicateRelations': dict(predicate_statuses),
        'conditionRelations': dict(group_statuses),
        'unmappedBlocks': len(output['unmappedBlocks'])
    }))
    image.close()


if __name__ == '__main__':
    main()
