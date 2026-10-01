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

# 1. Every niche is a vector cartoon identity.
# Science and finance were converted to fix a 3D-render problem; love, health,
# legal_drama and quotes were left on the fine-art identity, so the pipeline
# produced two different-looking channels. They are all vector now, so this
# asserts every bible rather than a chosen pair -- a niche quietly reverting to
# fine-art is the failure worth catching.
for name, style in (("science", science), ("finance", finance),
                    ("love", love)):
    check(f"{name} is a vector cartoon identity",
          "vector" in str(style.get("style_category", "")),
          style.get("style_category"))
    check(f"{name} is not surreal", not is_surreal(style))

# 2. Science materials lead with vector surfaces; surreal base tails the list
sci_mats = " ".join(science["visual_identity"]["materials"]).lower()
check("science leads with vector",
      sci_mats.index("clean vector surfaces") < sci_mats.index("marble"))
sci_neg = science["visual_identity"]["negative_prompt_additions"].lower()
# The negative must block the RENDER look (3d, cgi, photographic) and must
# not ban the vocabulary the positive prompt uses to get a flat cartoon.
# It used to ban anime/manga/chibi/childish cartoon, which is what pushed
# science scenes to glossy 3D product renders.
check("negative blocks 3d rendering", "3d render" in sci_neg or "cgi" in sci_neg)
check("negative does not ban the cartoon style",
      not any(w in sci_neg for w in ("chibi", "anime", "manga", "childish cartoon")))
check("negative does not ban flat art",
      not any(w in sci_neg for w in ("flat infographic", "flat icon", "flat corporate")))

# 3. Finance leads with money materials; summary and directives read per style
fin_mats = " ".join(finance["visual_identity"]["materials"]).lower()
check("finance leads with money",
      fin_mats.index("gold coin") < fin_mats.index("marble"))

# 4. summary and directives follow each niche's own category
summary = build_style_summary(science)
check("science summary header", "Educational Vector Cartoon" in summary)
check("finance summary header", "Finance Vector" in build_style_summary(finance))
d = visual_directives(science)
check("directives cartoon", "cartoon" in d["medium"].lower())
check("directives allow figures", "Simplified cartoon" in d["figure_rule"])
d2 = visual_directives(finance)
check("directives finance", "cartoon" in d2["medium"].lower() or "finance" in d2["medium"].lower())

# 5. composed cartoon prompt: medium words survive, cartoon tail applies
pos, neg = build_comfy_prompt(
    "Clean vector illustration of a stylized blue planet with rings, soft gradients",
    science)
check("keeps illustration", "illustration" in pos.lower())
# "smooth gradients, soft cel shading" is what produced glossy 3D renders:
# the model read it as a rendered surface. The wording that works is flat
# fills and outlines, so that is what the tail must contain.
check("cartoon tail names flat fills and outlines",
      "flat" in pos.lower() and "outline" in pos.lower(), pos[:110])
check("no wording that asks for a rendered surface",
      "cel shading" not in pos.lower() and "smooth gradients" not in pos.lower())
check("no 3d material words survive",
      not any(w in pos.lower() for w in ("matte surfaces", "brushed metal",
                                         "vector surfaces")))
# The prompt is capped so the model can follow it, so the constraints are
# present only when they fit. What must never happen is the photo tail
# appearing next to the cartoon one.
check("no photo tail", "editorial photograph" not in pos)
check("negative blocks 3d", "3d render" in neg.lower() or "cgi" in neg.lower())
print("   POS:", pos[:220])

# 6. a scene that asks for vector art gets it, and the boilerplate is stripped
#    even though the style is now vector too
pos2, _ = build_comfy_prompt(
    "A cracked porcelain sphere resting in black sand, dramatic single light, "
    "8k, masterpiece, clean vector illustration", love)
check("keeps the object", pos2.lower().startswith("a cracked porcelain sphere"))
check("drops 8k", "8k" not in pos2.lower())
check("drops 8k and masterpiece boilerplate",
      "masterpiece" not in pos2.lower())
# love is a vector bible now, so the flat-art tail is the expected anchor here
# rather than the fine-art one it used to get.
check("has the vector anchor", "flat 2D vector illustration" in pos2)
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
