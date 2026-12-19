#!/usr/bin/env python3
"""PGKG-B01: source predicates + Clang CFG + independent source coverage.
The CFG dump is experimental; no claim of automatic AST/CFG or DWARF alignment.
Single C translation unit, no macros in selected condition spans.
"""
import argparse, bisect, hashlib, json, pathlib, re, subprocess
p=argparse.ArgumentParser(); p.add_argument('source',type=pathlib.Path); p.add_argument('--coverage',nargs='*',type=pathlib.Path,default=[]); p.add_argument('--out',type=pathlib.Path,default=pathlib.Path('graph.json')); a=p.parse_args()
s=a.source.read_bytes(); sh=hashlib.sha256(s).hexdigest(); starts=[0]+[i+1 for i,c in enumerate(s) if c==10]
def run(*args): return subprocess.run(['clang',*args,str(a.source)],check=True,capture_output=True,text=True)
def coord(o):
    n=bisect.bisect_right(starts,o); return [n,o-starts[n-1]+1]
def span(n):
    r=n.get('range',{}); b=r.get('begin',{}); e=r.get('end',{})
    if 'offset' not in b or 'offset' not in e: return None
    if any('includedFrom' in z or 'spellingLoc' in z or 'expansionLoc' in z for z in (b,e)): return None
    l=b['offset']; h=e['offset']+e.get('tokLen',0)
    if not 0<=l<h<=len(s): return None
    return coord(l)+coord(h)
def source_text(n):
    r=n['range']; l=r['begin']['offset']; h=r['end']['offset']+r['end']['tokLen'];return s[l:h].decode()
def children(n): return n.get('inner',[])
def walk(n):
    yield n
    for c in children(n): yield from walk(c)
def atoms(n):
    if n.get('kind') in ('ImplicitCastExpr','ParenExpr') and len(children(n))==1:
        # preserve complete source range on non-logical leaf (e.g. casts)
        q=n
        while q.get('kind') in ('ImplicitCastExpr','ParenExpr') and len(children(q))==1:q=children(q)[0]
        if q.get('kind')=='BinaryOperator' and q.get('opcode') in ('&&','||'):
            yield from atoms(q);return
    if n.get('kind')=='BinaryOperator' and n.get('opcode') in ('&&','||'):
        for c in children(n): yield from atoms(c)
    else: yield n
ast=json.loads(run('-Xclang','-ast-dump=json','-fsyntax-only').stdout)
functions=[];preds=[];calls=[];unsupported=[]
for n in children(ast):
    if n.get('kind')!='FunctionDecl' or not any(c.get('kind')=='CompoundStmt' for c in children(n)) or not span(n): continue
    name=n['name']; loc=n['loc']; line,col=coord(loc['offset']); fid=f'{a.source.name}:{line}:{col}:{name}'
    functions.append(dict(id=fid,name=name,source_range=span(n),pgkg_join_key=[a.source.name,line,col,name]))
    for q in walk(n):
        kind=q.get('kind')
        if kind=='CallExpr' and span(q):
            refs=[x['referencedDecl']['name'] for x in walk(children(q)[0]) if x.get('kind')=='DeclRefExpr' and x.get('referencedDecl',{}).get('kind')=='FunctionDecl']
            calls.append(dict(function=fid,source_range=span(q),target=refs[0] if len(refs)==1 else None))
        if kind=='IfStmt':
            c=children(q)[0]; sp=span(c)
            if not sp: unsupported.append(dict(function=fid,kind=kind,reason='missing or macro range'));continue
            group=f'{fid}:if:{sp[0]}:{sp[1]}'
            for k,at in enumerate(atoms(c)):
                asp=span(at)
                if not asp: unsupported.append(dict(function=fid,kind=kind,reason='missing atom range'));continue
                deps=sorted({x['referencedDecl']['name'] for x in walk(at) if x.get('kind')=='DeclRefExpr' and x.get('referencedDecl',{}).get('kind') in ('ParmVarDecl','VarDecl')})
                fields=sorted({x['name'] for x in walk(at) if x.get('kind')=='MemberExpr'})
                preds.append(dict(id=f'{group}:{k}',function=fid,group=group,range=asp,text=source_text(at),condition=source_text(c),refs=deps,fields=fields,outcomes=['true','false'],observations={}))
        elif kind in ('SwitchStmt','ForStmt','WhileStmt','DoStmt','ConditionalOperator','BinaryConditionalOperator','GotoStmt'):
            unsupported.append(dict(function=fid,kind=kind,range=span(q),reason='present in raw CFG; no source predicate exporter in B01'))
# Preserve compiler CFG exactly as a separate graph. No guessed source block joins.
raw=run('-Xclang','-analyze','-Xclang','-analyzer-checker=debug.DumpCFG','-fsyntax-only').stderr
cfg=[]; fn=None; block=None
for l in raw.splitlines():
    if not l.strip():continue
    m=re.match(r'^ \[B(\d+)(?: \(([^)]+)\))?\]',l)
    if m and fn is not None:
        block=dict(id=int(m[1]),role=m[2],successors=[],statements=[]);fn['blocks'].append(block)
    elif not l.startswith(' '):
        fn=dict(signature=l,blocks=[]);cfg.append(fn);block=None
    elif block is not None:
        if 'Succs (' in l:
            block['successors']=re.findall(r'B(\d+)|\b(NULL)\b',l.split(':',1)[1]);block['successors']=[int(b) if b else None for b,null in block['successors']]
        elif 'Preds (' not in l:block['statements'].append(l.strip())
# Match coverage by exact source range and function name, no fuzzy line matching.
for cov in a.coverage:
    data=json.loads(cov.read_text()); rows={}
    for d in data['data']:
        for f in d['functions']:
            name=f['name'].split(':')[-1]
            for b in f['branches']:
                key=(name,tuple(b[:4])); rows.setdefault(key,[]).append(b[4:6])
    names={f['id']:f['name'] for f in functions}
    for q in preds:
        v=rows.get((names[q['function']],tuple(q['range'])),[])
        q['observations'][cov.stem]=dict(true=v[0][0],false=v[0][1]) if len(v)==1 else None
out=dict(schema='pgkg-b01',source=str(a.source),sha256=sh,clang=subprocess.check_output(['clang','--version'],text=True).splitlines()[0],functions=functions,calls=calls,predicates=preds,cfg=cfg,unsupported=unsupported,limitations=['One TU, selected config, IF only for source predicates','CFG dump block IDs local to function and build','AST-to-CFG mapping not automated','Coverage aggregates are not ordered traces','No Frida or DWARF observations'])
a.out.write_text(json.dumps(out,indent=2)+'\n')
