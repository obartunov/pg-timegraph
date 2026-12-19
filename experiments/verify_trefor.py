"""Rebuild the preserved C Trefor and compare generated outputs without modifying the checkout."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / 'third_party' / 'OpenStella'
CASES = ROOT / 'experiments' / 'TREFOR-000'


def run(folder, *cmd):
    p = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=90)
    if p.returncode:
        sys.stderr.buffer.write(p.stdout)
        raise SystemExit(f'Failed in {folder}: {cmd}')


def verify_case(binary, src, work):
    work.mkdir()
    shutil.copyfile(src, work / src.name)
    generator = src.parent / 'tools' / 'generate.py'
    if generator.exists():
        (work / 'tools').mkdir()
        shutil.copyfile(generator, work / 'tools' / generator.name)
        run(work, sys.executable, '-B', 'tools/generate.py', binary)
        paths = {p.name for p in (src.parent / 'generated').iterdir() if p.is_file()}
        actual = {p.name for p in (work / 'generated').iterdir() if p.is_file()}
        if not paths or actual != paths:
            raise SystemExit(f'Generated file set differs for {src}')
        outputs = [Path('generated') / name for name in sorted(paths)]
    else:
        run(work, binary, src.name)
        outputs = [Path(src.stem + '.f')]
    for rel in outputs:
        if (src.parent / rel).read_bytes() != (work / rel).read_bytes():
            raise SystemExit(f'Byte mismatch: {src.parent / rel}')
    print(f'PASS {src.relative_to(CASES)} ({len(outputs)} outputs)')
    return len(outputs)


def main():
    for line in (UPSTREAM / 'SHA256SUMS').read_text().splitlines():
        expected, rel = line.split('  ', 1)
        if hashlib.sha256((UPSTREAM / rel).read_bytes()).hexdigest() != expected:
            raise SystemExit(f'Upstream checksum mismatch: {rel}')
    with tempfile.TemporaryDirectory(prefix='ctrefor-') as name:
        work = Path(name)
        build = work / 'source'
        shutil.copytree(UPSTREAM / 'trefor', build)
        run(build, 'make', 'conf', 'CCOPT=-std=gnu89')
        run(build, 'make', 'trefor', 'CCOPT=-std=gnu89')
        sources = sorted(CASES.rglob('*.trf'))
        if not sources:
            raise SystemExit('No Trefor cases found')
        outputs = sum(verify_case(build / 'trefor', src, work / str(i))
                      for i, src in enumerate(sources))
        distinct = len({p.read_bytes() for p in sources})
        print(f'PASS {len(sources)} inputs, {distinct} distinct, {outputs} byte-identical outputs')


if __name__ == '__main__':
    main()
