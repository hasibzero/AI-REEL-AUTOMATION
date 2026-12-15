import sys
import time
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

from src.style_bible import loader
from src.style_bible.loader import load_style_bible

failures = []


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        failures.append(name)


# Fresh load reflects the current science bible.
s = load_style_bible("science")
check("science category", s.get("style_category") == "cinematic_educational_vector_cartoon")

# Simulate a hand edit mid-process: cache must pick it up without restart.
path = Path("H:/AI REEL/style_bibles/science.yaml")
original = path.read_text(encoding="utf-8")
try:
    time.sleep(0.05)  # ensure mtime granularity moves
    path.write_text(original.replace("cinematic_educational_vector_cartoon", "PROBE_CATEGORY_X",
                                     1), encoding="utf-8")
    check("edit visible without restart",
          load_style_bible("science").get("style_category") == "PROBE_CATEGORY_X")
finally:
    path.write_text(original, encoding="utf-8")

check("restored", load_style_bible("science").get("style_category")
      == "cinematic_educational_vector_cartoon")

# Unknown niche still falls back.
check("unknown niche falls back",
      load_style_bible("nope")["visual_identity"]["materials"] is not None)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL CACHE CHECKS PASSED")
