import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.style_bible.loader import (
    build_comfy_prompt, build_style_summary, is_surreal,
    load_style_bible, visual_directives,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


science = load_style_bible("science")
love = load_style_bible("love")
finance = load_style_bible("personal_finance")

# 1. Every niche keeps the surreal fine-art identity. A niche bible used to be
# able to declare its own style_category and replace the identity wholesale,
# which is how "clean 2D vector illustration, smooth gradients, soft cel
# shading" reached every prompt and produced flat AI-slop renders.
for name, style in (("science", science), ("finance", finance), ("love", love)):
    check(f"{name} is surreal", is_surreal(style))
    check(f"{name} category",
          style.get("style_category") == "surreal_conceptual_fine_art")

# 2. No vector/cartoon language anywhere in the identity
for name, style in (("science", science), ("finance", finance)):
    v = style["visual_identity"]
    blob = " ".join([
        " ".join(v.get("materials", [])),
        v.get("lighting", ""), v.get("composition", ""), v.get("camera", ""),
        v.get("texture_keywords", ""), v.get("style_modifiers", ""),
        style.get("positive_constraints", ""),
    ]).lower()
    bad = [w for w in ("vector", "cel shading", "cartoon", "infographic",
                       "clip art", "flat design") if w in blob]
    check(f"{name} free of flat-illustration terms", not bad, f"found {bad}")

# 3. The fine-art materials are present (prepended to the shared base)
for name, style in (("science", science), ("finance", finance)):
    mats = " ".join(style["visual_identity"]["materials"]).lower()
    check(f"{name} has sculptural materials",
          any(w in mats for w in ("glass", "clay", "copper", "steel", "marble",
                                   "bronze", "quartz", "ceramic")))

# 4. summary and directives read as fine art
summary = build_style_summary(science)
check("summary header", "Surreal Conceptual Fine Art" in summary)
d = visual_directives(science)
check("directives surreal", "surreal" in d["medium"].lower())
check("directives forbid people", "no people" in d["figure_rule"].lower())

# 5. composed prompt: the AI's sentence survives, starts with the object, and
# the flat-illustration tail is nowhere in it
pos, neg = build_comfy_prompt(
    "A cracked porcelain sphere resting in black sand, dramatic single light, "
    "8k, masterpiece, clean vector illustration", science)
check("keeps the object", pos.lower().startswith("a cracked porcelain sphere"))
check("drops 8k", "8k" not in pos.lower())
check("drops masterpiece", "masterpiece" not in pos.lower())
check("drops vector tail", "vector" not in pos.lower())
check("has fine-art anchor", "fine-art editorial photograph" in pos)
check("no people constraint", "no people" in pos or "unpeopled" in pos)
print("   POS:", pos[:220])

# 6. an "illustrated" request is stripped, the object is still rendered
pos2, _ = build_comfy_prompt(
    "A clean vector illustration of a blue planet with rings, flat design, "
    "soft cel shading", science)
check("illustration request neutralised",
      "vector" not in pos2.lower() and "cel shading" not in pos2.lower())
check("planet still present", "planet" in pos2.lower())
print("   POS:", pos2[:200])

# 7. prompt template has no unresolved style vars left behind
tpl = (ROOT / "src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
check("no raw surreal style block", "VISUAL STYLE: Surreal" not in tpl)
check("visual_style_block wired", "{{visual_style_block}}" in tpl)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL SCIENCE-STYLE CHECKS PASSED")
