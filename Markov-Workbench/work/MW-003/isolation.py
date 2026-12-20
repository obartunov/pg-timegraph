"""One fresh interpreter per interactive resume. Batch calls share code only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).with_name("machine.py").read_text()


def batch(requests):
    payload = "".join(json.dumps([state, word], separators=(",", ":")) + "\n"
                      for state, word in requests)
    with tempfile.TemporaryDirectory() as d:
        result = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", SOURCE],
                                input=payload, text=True, capture_output=True, check=True,
                                env={}, cwd=d, timeout=60)
    lines = result.stdout.splitlines()
    if len(lines) != len(requests):
        raise RuntimeError("Missing frames")
    return [json.loads(line) for line in lines]


def resume(s, word):
    return batch([(s, word)])[0]
