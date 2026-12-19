"""Compare uninstrumented expansions using the same GCC headers."""
from pathlib import Path
import os, re, subprocess as sp, sys
root=Path(__file__).resolve().parents[1]
pg=sys.argv[1] if len(sys.argv)>1 else 'pg_config'
incs=[sp.check_output([pg,'--'+key],text=True).strip() for key in ('includedir-server','includedir')]
def normalized(file):
    raw=sp.check_output([os.getenv('CC','gcc'),'-P','-E','-I',incs[0],'-I',incs[1]+'/internal',file],cwd=root,text=True)
    raw,n=re.subn(r'errfinish\("'+re.escape(file)+r'", [0-9]+,', 'errfinish(FILE, LINE,', raw)
    if n!=2:
        raise ValueError(f'Expected two source locations in {file}, got {n}')
    return ' '.join(s.strip() for s in raw.splitlines() if s.strip())
ref=normalized('original/dict_xsyn.c')
for file in ['generated/native.c','generated/dict_xsyn.c']:
    if normalized(file)!=ref:
        raise SystemExit('Different normalized GCC expansion: '+file)
    print(file+' matches original after preprocessing and normalization')
