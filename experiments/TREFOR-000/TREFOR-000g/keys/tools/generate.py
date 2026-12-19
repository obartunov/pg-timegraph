"""Use C Trefor as the only expander. Associate TRACE with the original use sites."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile

root=Path(__file__).resolve().parents[1]
def expand(source,binary):
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        (d/'op.trf').write_text(source)
        sp.run([binary,'op.trf'],cwd=d,check=True)
        listing=(d/'op.lst').read_text()
        if not re.search(r'Highest Condition code=\s+0\b',listing):
            raise ValueError(listing)
        return (d/'op.f').read_text()

def tree(source):
    # This file uses one named request per line and direct aliases of leaves.
    requests={'':[]}
    bodies={}; sites={}; cur=''
    for i,line in enumerate(source.splitlines(),1):
        m=re.fullmatch(r'%(_\w+)(?:=(_\w+))?:',line)
        if m:
            cur=m[1];bodies[cur]=m[2] or cur
            requests[cur]=[];sites[cur]=i
        elif '<*' in line:
            m=re.fullmatch(r'\s*<\*(\w+):.*\*>\s*',line)
            if not m: raise ValueError(line)
            requests[cur].append(cur+'_'+m[1])
    def walk(parent):
        for use in requests[parent]:
            body=bodies[use]
            if use!=body and (requests[body] or bodies[body]!=body):
                raise ValueError('Only leaf aliases in this example')
            yield use,body,parent
            yield from walk(use)
    return list(walk('')),sites

def adapt(source,raw,trace):
    order,sites=tree(source)
    stack=[];plain=[];output=['/* Generated from hstore_gin.trf. See COPYRIGHT. */']
    nodes=[]; lookup=iter(order)
    for line in trace.splitlines():
        hit=re.fullmatch(r"( *)TR '(-->Entering|<--Leaving) +Node %(_\w+):'\s*",line)
        if not hit:
            if "TR '" in line: raise ValueError(line)
            if line.strip():
                plain.append(line.strip())
                output.append(' '*stack[-1]['indent']+line.rstrip())
            continue
        lead,action,body=hit.groups()
        if action.startswith('-->'):
            use,expected,parent=next(lookup)
            if (expected,parent)!=(body,stack[-1]['use'] if stack else ''):
                raise ValueError((expected,parent,body))
            indent=(stack[-1]['indent'] if stack else 0)+len(lead)
            node=dict(use=use,body=body,parent=parent or None,
                      trf_use=sites[use],trf_body=sites[body],indent=indent)
            if not parent: output.append('')
            output.append(' '*indent+'/* '+use+(' = '+body if body!=use else '')+' */')
            node['c_first']=len(output)+1
            nodes.append(node);stack.append(node)
        else:
            node=stack.pop()
            if body!=node['body']: raise ValueError(body)
            node['c_last']=len(output)
            # Statements on EXIT only. A node may begin with C declarations.
            parent=node['parent']; use=node['use']; pad=' '*node['indent']
            if parent:
                msg=f'TRF use={use} body={body}'
                if parent=='_decide':
                    detail='strategy=%d n=%d res=%d recheck=%d check0=%d check1=%d'
                    args='(int) strategy, nkeys, (int) res, (int) *recheck, nkeys > 0 ? (int) check[0] : -1, nkeys > 1 ? (int) check[1] : -1'
                elif parent=='_query':
                    detail='strategy=%d n=%d mode=%d'
                    args='(int) strategy, *nentries, *searchMode'
                else:
                    detail=args=''
                log='elog(DEBUG1, "'+msg+(' '+detail if detail else '')+'"'+(', '+args if args else '')+');'
                output.extend(['#ifdef HSTORE_TRF_TRACE',pad+log,'#endif'])
    if stack or len(nodes)!=len(sites) or next(lookup,None) is not None:
        raise ValueError('incomplete expansion')
    if plain!=[s.strip() for s in raw.splitlines() if s.strip()]:
        raise ValueError('TRACE changed code')
    return '\n'.join(output)+'\n',nodes

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('trefor',nargs='?',default='trefor')
    args=parser.parse_args()
    binary=shutil.which(args.trefor)
    if not binary: parser.error('Supply path to C Trefor')
    binary=str(Path(binary).resolve())
    src=(root/'hstore_gin.trf').read_text()
    raw=expand(src,binary)
    trace=expand(src.replace('      _C\n',"      _C\n      _trace 'TR'\n",1),binary)
    # Check that the isolated C mutation used in tests is precisely
    # what the corresponding single-line change in the Trefor node emits.
    marker='%_decide_contains:\n*recheck = true;'
    if src.count(marker)!=1 or raw.count('*recheck = true;')!=1:
        raise ValueError('Mutation site changed')
    control=expand(src.replace(marker,marker.replace('true','false')),binary)
    if control!=raw.replace('*recheck = true;', '*recheck = false;'):
        raise ValueError('Mutation not local')
    code,nodes=adapt(src,raw,trace)
    out=root/'generated'
    out.mkdir(exist_ok=True)
    (out/'native.c').write_text(raw)
    (out/'hstore_gin.c').write_text(code)
    (out/'nodes.json').write_text(json.dumps(nodes,indent=2)+'\n')
    (out/'trace_expansion.txt').write_text(trace)
    print(len(nodes),'uses,',len(set(n['body'] for n in nodes)),'distinct bodies')
if __name__=='__main__': main()
