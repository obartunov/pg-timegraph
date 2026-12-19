"""Adapter for C Trefor 5.2.3. All design requests are expanded by Trefor."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
src = root / 'dict_xsyn.trf'
out = root / 'generated'

def expand(binary, source):
    with tempfile.TemporaryDirectory() as work:
        d = Path(work)
        (d/'xsyn.trf').write_text(source)
        subprocess.run([binary, 'xsyn.trf'], cwd=d, check=True)
        listing = (d/'xsyn.lst').read_text()
        if not re.search(r'Highest Condition code=\s+0\b', listing):
            raise ValueError(listing)
        return (d/'xsyn.f').read_text()

def code_lines(text):
    return [s.strip() for s in text.splitlines() if s.strip()]

def generate(binary):
    source = src.read_text()
    raw = expand(binary, source)
    traced = expand(binary, source.replace("      _C\n", "      _C\n      _trace 'TR'\n", 1))
    # All requests occupy a separate line in this dictionary. The leading
    # whitespace before TR is the indentation at the use site, relative to
    # the enclosing node. Top-level requests are declarations, not statements.
    marker = re.compile(r"^( *)TR '(-->Entering|<--Leaving) +Node %(_\w+):'\s*$")
    defs = {line[1:-1]:i for i,line in enumerate(source.splitlines(),1)
            if line.startswith('%_') and line.endswith(':')}
    stack = []
    nodes = []
    plain = []
    body = []
    for line in traced.splitlines():
        match = marker.fullmatch(line)
        if not match:
            if "TR '" in line:
                raise ValueError(line)
            if line.strip():
                plain.append(line)
                body.append(' ' * (stack[-1]['indent'] if stack else 0) + line.rstrip())
            continue
        ws, action, name = match.groups()
        if action.startswith('-->'):
            indent = (stack[-1]['indent'] if stack else 0) + len(ws)
            node = dict(path=name, parent=stack[-1]['path'] if stack else None,
                        trf_line=defs[name], indent=indent, c_first=len(body)+1)
            nodes.append(node)
            stack.append(node)
        else:
            node = stack.pop()
            if node['path'] != name:
                raise ValueError(name)
            node['c_last'] = len(body)
    if stack or {n['path'] for n in nodes} != set(defs) or len(nodes) != len(defs):
        raise ValueError('This adapter expects a tree without shared bodies')
    if code_lines(raw) != code_lines('\n'.join(plain)):
        raise ValueError('Uninstrumented expansion differs from traced expansion')
    # The same generated file builds both modes. Keep line numbers stable.
    lines = ['/* Generated from dict_xsyn.trf. See COPYRIGHT. */']
    state = []
    for i, line in enumerate(body,1):
        for n in nodes:
            if n['c_first'] != i:
                continue
            state.append(n)
            pad = ' ' * n['indent']
            if n['parent'] is None:
                lines += ['', '/* %' + n['path'] + ': */']
            else:
                lines += ['#ifdef XSYN_TRACE', pad + 'elog(DEBUG1, "TREFOR + ' + n['path'] + '");', '#endif']
            n['start'] = len(lines)+1
        lines.append(line)
        while state and state[-1]['c_last'] == i:
            n = state.pop()
            n['end'] = len(lines)
            if n['parent']:
                lines += ['#ifdef XSYN_TRACE', ' ' * n['indent'] + 'elog(DEBUG1, "TREFOR - ' + n['path'] + '");', '#endif']
    records = [{k:v for k,v in n.items() if k not in ('indent','c_first','c_last')} for n in nodes]
    if state or any('end' not in n for n in nodes):
        raise ValueError('Unmatched expansion')
    out.mkdir(exist_ok=True)
    (out/'dict_xsyn.c').write_text('\n'.join(lines)+'\n')
    (out/'nodes.json').write_text(json.dumps(records,indent=2)+'\n')
    (out/'native.c').write_text(raw)
    print(f'{len(nodes)} named nodes, {sum(n["parent"] is not None for n in nodes)} executable regions')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('trefor', nargs='?', default='trefor')
    name = parser.parse_args().trefor
    binary = shutil.which(name)
    if not binary:
        parser.error('Supply the path to the C Trefor executable')
    generate(str(Path(binary).resolve()))
