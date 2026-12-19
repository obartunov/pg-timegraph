"""Re-run the unmodified 000b checks, then compare two decoders on the same projection."""
import io, contextlib, itertools, json, os, re, runpy, subprocess as sp, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parent
b=root/'TREFOR-000b'
if not __debug__: raise SystemExit('Run without -O')
with contextlib.redirect_stdout(io.StringIO()) as capture:
    ns=runpy.run_path(str(b/'check.py'))
actual=json.loads(capture.getvalue())
assert actual==json.loads((b/'result.json').read_text())
(root/'evidence'/'reproduced.json').write_text(capture.getvalue())
print('000b MATCH')
decode=ns['origin_decoder']
def rebuild(hits,table):
    enriched=table.copy()
    for hit in hits:
        act,parent,use=hit[3],hit[6],hit[2]
        assert enriched.setdefault(act,(parent,use))==(parent,use)
    return decode(hits,enriched)
with tempfile.TemporaryDirectory() as tmp:
    wd=Path(tmp)
    code,n=re.subn(r"(?m)^ *log '([<>A-Za-z0-9%_ :\-]+)'$",r'puts("\1");',(b/'recursive.f').read_text())
    assert n==8
    (wd/'recursive.c').write_text(code)
    exe=wd/'recursive'
    sp.run([os.environ.get('CC','gcc'),'-std=c99','-O2','-Wall','-Wextra','-include',b/'recursive.h',wd/'recursive.c','-o',exe],check=True)
    stats={k:{'deletions':0,'unknown_000b':0,'unknown_with_hit_edges':0} for k in ('root','I1','I2','I3')}
    pairs={}
    for letters in itertools.product('AB',repeat=8):
        _,rows=ns['rows_for'](exe,''.join(letters))
        hits=[r[:7] for r in rows if r[4]=='hit'] # no path, no origin
        entries=[r for r in rows if r[4]=='enter']
        table={r[3]:(r[6],r[2]) for r in entries}
        truth=tuple(c for c in letters for _ in range(3))
        obs=tuple(tuple(r) for r in hits)
        roots={k:v for k,v in table.items() if v[1] in 'AB'}
        assert rebuild(hits,roots)==truth
        for j,r in enumerate(entries):
            copy=table.copy()
            del copy[r[3]]
            level=list(stats)[j%4]
            old=decode(hits,copy)
            new=rebuild(hits,copy)
            expected=list(truth)
            if level=='root':
                pos=3*(j//4)
                expected[pos:pos+3]=['UNKNOWN']*3
                key=(obs,tuple(copy.items()))
                pairs.setdefault(key,set()).add(letters[j//4])
            assert new==tuple(expected)
            bucket=stats[level]
            bucket['deletions']+=1
            bucket['unknown_000b']+=old.count('UNKNOWN')
            bucket['unknown_with_hit_edges']+=new.count('UNKNOWN')
    assert len(pairs)==1024 and all(s=={'A','B'} for s in pairs.values())
    assert [s['unknown_000b'] for s in stats.values()]==[6144,4096,2048,0]
    assert [s['unknown_with_hit_edges'] for s in stats.values()]==[6144,0,0,0]
    result=dict(stats=stats,indistinguishable_root_pairs=len(pairs),roots_plus_hits_exact=256)
    print(result)
    (root/'evidence'/'loss.json').write_text(json.dumps(result,indent=2)+'\n')
