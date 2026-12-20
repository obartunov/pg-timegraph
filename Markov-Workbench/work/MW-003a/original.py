"""Independent observation from the published MW-003 full-history judge."""
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path

spec = spec_from_file_location("mw3_oracle", Path(__file__).resolve().parents[1]/"MW-003"/"oracle.py")
judge = module_from_spec(spec)
spec.loader.exec_module(judge)


def read(h):
    rec = judge.inspect(h)
    f = rec["facts"]
    base = tuple(f[k] for k in ("av", "A", "r", "s", "t"))
    x = rec["answers"]
    root = x["origin"] and tuple(x["origin"])
    answers = (x["timely"], x["allowed"], x["correct"], root and root[:2], root)
    return base, answers
