"""One definition edit on two nonidentical input trees. Optionally retranslate."""
from pathlib import Path
import subprocess as sp,sys,shutil,json,hashlib
base=Path(__file__).resolve().parent
def sha(data):
    return hashlib.sha256(data).hexdigest()
def render(tag,src):
    d=base/tag
    if len(sys.argv)>1:
        (d/'tools').mkdir(parents=True,exist_ok=True)
        if tag!='keys': shutil.copy2(base/'keys/tools/generate.py',d/'tools/generate.py')
        (d/'hstore_gin.trf').write_text(src)
        sp.run([sys.executable,d/'tools/generate.py',sys.argv[1]],check=True)
    assert src==(d/'hstore_gin.trf').read_text()
    native=(d/'generated/native.c').read_bytes()
    nodes=json.loads((d/'generated/nodes.json').read_text())
    decision=[n for n in nodes if n['use'] in ('_decide_all_test','_decide_contains_test')]
    assert len(decision)==2
    info[tag]={'trf':sha(src.encode()),'c':sha(native),'bytes':len(native),'bindings':{n['use']:n['body'] for n in decision}}
    return native

def edit(src):
    # This operation is identical in both branches. It never names the other use.
    a=src.index('        {',src.index('%_query_contains:'))
    b=src.index('if (entries == NULL)',a)
    src=src[:a]+"""{
    int k;
    for (k = 0; k < *nentries; k += 2)
    {
        text *key = DatumGetTextP(entries[k]);
        entries[k+1] = PointerGetDatum(makeitem(VARDATA(key)+1,
                           VARSIZE(key)-VARHDRSZ-1, 'X'));
    }
}
"""+src[b:]
    p=src.index('%_decide_contains_test:')
    return src[:p]+src[p:].replace('i++)','i += 2)',1).replace('if (!check[i])','if (!check[i] && (i+1 >= nkeys || !check[i+1]))',1)

def normalize(src):
    # Give ?& the same pair layout as @>. Leave ?| alone.
    src=src.replace('entries = palloc_array(Datum, key_count);',"""entries = palloc_array(Datum, (Size) key_count *
              (strategy == HStoreExistsAllStrategyNumber ? 2 : 1));""")
    site='entries[j++] = PointerGetDatum(item);'
    assert src.count(site)==1
    return src.replace(site,site+"""
if (strategy == HStoreExistsAllStrategyNumber)
{
    entries[j++] = PointerGetDatum(makeitem(VARDATA(item)+1,
                           VARSIZE(item)-VARHDRSZ-1, 'X'));
}""")

if not __debug__: raise SystemExit('Run without -O')
alias=(base/'keys/hstore_gin.trf').read_text()
body=alias.split('%_decide_contains_test:\n')[1].split('\n\n')[0]
copies=alias.replace('%_decide_all_test=_decide_contains_test:', '%_decide_all_test:\n'+body)
info={}
a=render('keys',alias); b=render('copies',copies)
assert alias!=copies and a==b
c=render('shared',edit(alias)); d=render('separate',edit(copies))
assert c!=d
e=render('normalized',normalize(edit(alias)))
assert e[e.index(b'PG_FUNCTION_INFO_V1(gin_consistent_hstore)'):]==c[c.index(b'PG_FUNCTION_INFO_V1(gin_consistent_hstore)'):]
assert info['keys']['bindings']!=info['copies']['bindings']
print(json.dumps(info,indent=2))
if len(sys.argv)>1:
    (base/'identity.json').write_text(json.dumps(info,indent=2)+'\n')
else:
    assert info==json.loads((base/'identity.json').read_text())
