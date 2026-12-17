"""Toxicity filter: empty-input safety and factory (no model download)."""
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.analysis.toxicity_filter import (
    ToxicityFilter, PerspectiveAPILocal, create_toxicity_filter,
)
from src.utils.config import settings

f = create_toxicity_filter()
check("factory returns ToxicityFilter", isinstance(f, ToxicityFilter))

out = f.check("")
check("empty text is not toxic", out["toxic"] is False and out["score"] == 0.0)
out2 = f.check_batch([])
check("empty batch returns []", out2 == [])

check("transformers backend builds", isinstance(create_toxicity_filter("transformers"), PerspectiveAPILocal))
try:
    create_toxicity_filter("nope")
    check("unknown backend raises", False)
except ValueError:
    check("unknown backend raises", True)

check("toxicity filter is off by default", settings.toxicity_filter_enabled is False)

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
