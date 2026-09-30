"""A prompt must not argue with itself.

The style tail used to be appended unconditionally, so a scene could ask for
"macro close-up of polished wood" and then, two clauses later, for "clean
vector illustration, bold contours, cel shading, simplified". A diffusion model
weights the later tokens, so the house style won and the scene's own art
direction was thrown away -- which is what "the images are not what I asked
for" looks like. The same happened with text: a scene asking for a labelled
button followed by "no readable text, no letters".

Usage: venv\Scripts\python.exe -u tests\test_prompt_consistency.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.style_bible.loader import (
    build_comfy_prompt, is_surreal, load_style_bible,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


FLAT_TERMS = ("clean vector illustration", "cel shading", "2d vector cartoon",
              "bold contours", "smooth gradients", "simplified but recognizable")

finance = load_style_bible("personal_finance")
science = load_style_bible("science")

# 1. A tactile scene keeps its own direction and loses the flat-art clauses.
tactile, _ = build_comfy_prompt(
    "A macro photograph of a cracked porcelain jar holding burnt paper, deep "
    "shadow, single hard light", finance)
check("tactile scene keeps its subject", "porcelain" in tactile.lower())
check("tactile scene keeps its macro direction", "macro" in tactile.lower())
for term in FLAT_TERMS:
    check(f"tactile scene drops {term!r}", term not in tactile.lower(),
          tactile[-90:] if term in tactile.lower() else "")

# 2. A scene that explicitly asks for flat art keeps the whole style.
flat, _ = build_comfy_prompt(
    "A clean vector illustration of a piggy bank with a coin dropping in, flat "
    "colors, bold outlines", finance)
check("explicit vector scene keeps the vector style",
      "vector illustration" in flat.lower())
# "cel shading" is no longer the wording: it read as a rendered surface and
# produced glossy 3D product shots. The tail now asks for flat fills and
# outlines, and this scene's own "bold outlines" must not be contradicted.
check("explicit vector scene keeps the flat-fill tail",
      "flat" in flat.lower() and "outline" in flat.lower(), flat[-90:])
check("no wreckage left in the tail", "  ," not in flat and ", ," not in flat)

# 3. A scene that asks for text is not also told there is no text.
button, _ = build_comfy_prompt(
    "A sleek matte black tablet on a polished wood desk, single bright cyan "
    "accent light illuminating a large red 'Invest' button, hand hovering to "
    "press, close-up camera", finance)
check("labelled button survives", "button" in button.lower())
for term in ("no readable text", "no letters", "no signage"):
    check(f"text request drops {term!r}", term not in button.lower())

# 4. A scene with no conflict keeps its subject and stays followable.
plain, _ = build_comfy_prompt(
    "Two transparent glass jars side by side on a matte wood table, one filled "
    "with paper money", finance)
check("a plain scene keeps its subject", "glass" in plain.lower())
check("a plain scene is within budget",
      len(plain.split()) <= 45 and plain.count(",") + 1 <= 9,
      f"{len(plain.split())}w {plain.count(',') + 1}c")

# 5. Nothing anywhere leaves an empty clause behind, and no prompt is ever
# handed to the model as a wall of fragments.
for style, name in ((finance, "finance"), (science, "science")):
    for scene in (
        "A macro photograph of marble, single hard light",
        "A clean vector illustration of a coin, flat colors",
        "A tablet with a red 'Buy' button on wood",
        "A" * 1 + " very " * 40 + "long scene about something entirely",
    ):
        sent, _ = build_comfy_prompt(scene, style)
        check(f"{name}: no empty clauses", "  ," not in sent and ", ," not in sent,
              sent[-80:])
        check(f"{name}: prompt is followable",
              len(sent.split()) <= 60 and sent.count(",") + 1 <= 9,
              f"{len(sent.split())}w {sent.count(',') + 1}c: {sent[:60]}")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL PROMPT-CONSISTENCY CHECKS PASSED")
