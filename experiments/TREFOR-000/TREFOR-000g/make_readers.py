"""Generate two Trefor refinements from the same key-only reader."""
from pathlib import Path
import subprocess as sp,sys,shutil
base=Path(__file__).resolve().parent
src=(base/'keys/hstore_gin.trf').read_text()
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
a=src.index('for (i = 0;',src.index('%_decide_contains_test:'))
b=src.index('%_decide_all_test=',a)
old=src[a:b]
src=src[:a]+"""for (i = 0; i < nkeys; i += 2)
{
    if (!check[i] && (i+1 >= nkeys || !check[i+1]))
    {
        res = false;
        break;
    }
}

"""+src[b:]
for tag in ['shared','separate']:
    dst=base/tag
    (dst/'tools').mkdir(parents=True,exist_ok=True)
    shutil.copy2(base/'keys/tools/generate.py',dst/'tools/generate.py')
    output=src
    if tag=='separate':
        alias='%_decide_all_test=_decide_contains_test:'
        assert output.count(alias)==1
        output=output.replace(alias,'%_decide_all_test:\n'+old.rstrip())
    (dst/'hstore_gin.trf').write_text(output)
    sp.run([sys.executable,dst/'tools/generate.py',sys.argv[1]],check=True)
