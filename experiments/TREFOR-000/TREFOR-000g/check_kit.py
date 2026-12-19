"""Optional provenance check. Pass source archive and full development kit as arguments."""
from pathlib import Path
import sys,hashlib,tarfile,json
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
def sha(data): return hashlib.sha256(data).hexdigest()
src,kit=map(Path,sys.argv[1:])
orig=sha((base/'hstore_trefor/original/hstore_gin.c').read_bytes())
ev=json.loads((base/'evidence/summary.json').read_text())
info={'source_archive_sha256':sha(src.read_bytes()),'kit_sha256':sha(kit.read_bytes()),'hstore_gin_sha256':orig}
with tarfile.open(src) as f:
    info['git_archive_pax_comment']=f.pax_headers['comment']
    assert sha(f.extractfile('contrib/hstore/hstore_gin.c').read())==orig
with tarfile.open(kit) as f:
    manifest=f.extractfile('pg-dev-kit/MANIFEST.txt').read().decode()
    assert info['source_archive_sha256'] in manifest
    assert ev['pg_config']['configure'] in manifest
    assert sha(f.extractfile('pg-dev-kit/src/contrib/hstore/hstore_gin.c').read())==orig
    info['manifest_excerpt']=manifest.split('PRETTY_NAME')[0]
    for binary,h in ev['executable_sha256'].items():
        assert sha(f.extractfile('pg-dev-kit/install/bin/'+binary).read())==h
    info['kit_executables_verified']=ev['executable_sha256']
print(json.dumps(info,indent=2))
