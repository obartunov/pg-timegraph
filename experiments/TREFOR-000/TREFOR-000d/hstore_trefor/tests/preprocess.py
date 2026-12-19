"""Supplemental comparison for this translation unit, without TRACE."""
from pathlib import Path
import re, subprocess as sp, sys, os
base=Path(__file__).resolve().parents[1]
pg=sys.argv[1] if len(sys.argv)>1 else 'pg_config'
incs=[sp.check_output([pg,'--'+key],text=True).strip() for key in ('includedir-server','includedir')]
def normalized(file):
    raw=sp.check_output([os.getenv('CC','gcc'),'-P','-E','-Ipg','-I',incs[0],'-I',incs[1]+'/internal',file],cwd=base,text=True)
    raw,n=re.subn(r'errfinish\("'+re.escape(file)+r'", [0-9]+,', 'errfinish(FILE, LINE,', raw)
    if n!=2: raise ValueError(f'Expected two source locations in {file}, got {n}')
    return ' '.join(s.strip() for s in raw.splitlines() if s.strip())
ref=normalized('original/hstore_gin.c')
for file in ['generated/native.c','generated/hstore_gin.c']:
    val=normalized(file)
    if val!=ref:
        i=next((i for i,(a,b) in enumerate(zip(ref,val)) if a!=b),min(len(ref),len(val)))
        raise ValueError((file,i,ref[i-40:i+80],val[i-40:i+80]))
    print(file+' matches original after preprocessing and normalization')
