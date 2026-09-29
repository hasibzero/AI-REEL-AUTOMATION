import sys

sys.path.insert(0, "H:/AI REEL")

from src.style_bible.loader import (
    build_comfy_prompt, build_style_summary, is_surreal,
    load_style_bible, metaphor_for, visual_directives,
)
from src.llm.models import TransitionType

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


fin = load_style_bible("personal_finance")
sci = load_style_bible("science")
love = load_style_bible("love")

# The finance bible extends the surreal fine-art identity like every other
# niche. It used to declare its own style_category and replace the identity
# with a vector-cartoon one, which is what flattened the renders.
check("finance category",
      fin.get("style_category") == "surreal_conceptual_fine_art")
check("love still surreal", is_surreal(love))
check("finance surreal", is_surreal(fin))

mats = " ".join(fin["visual_identity"]["materials"]).lower()
check("sculptural materials",
      any(w in mats for w in ("bronze", "clay", "marble", "steel", "porcelain",
                              "copper", "glass", "paper")))
blob = " ".join([
    mats, fin["visual_identity"].get("style_modifiers", ""),
    fin["visual_identity"].get("texture_keywords", ""),
    fin.get("positive_constraints", ""),
]).lower()
check("no flat-illustration terms",
      not any(w in blob for w in ("vector", "cel shading", "cartoon",
                                  "infographic", "flat design")))

check("summary finance header", "Surreal Conceptual Fine Art" in build_style_summary(fin))
check("finance transitions kept",
      fin["transitions"]["scene_types"]["growth"] == "upward_push")

# enum + ffmpeg accept the new transitions
from src.llm.models import _enum_value
check("split_slide enum", _enum_value(TransitionType, "split_slide", None) == TransitionType.SPLIT_SLIDE)
check("quick_zoom enum", _enum_value(TransitionType, "quick_zoom", None) == TransitionType.QUICK_ZOOM)
check("upward_push enum", _enum_value(TransitionType, "upward_push", None) == TransitionType.UPWARD_PUSH)
from src.video.ffmpeg_builder import FFmpegBuilder
for name, mapped in (("split_slide", "slideleft"), ("quick_zoom", "zoomin"), ("upward_push", "slideup")):
    got = FFmpegBuilder.TRANSITION_MAP[name]
    check(f"ffmpeg maps {name}", got == mapped and got in FFmpegBuilder.VALID_XFADE, got)

# metaphor system fires on finance lines, stays silent elsewhere
m = metaphor_for(" compound interest grows your money while you sleep ".replace("  ", " "), fin)
check("debt metaphor", "chain" in metaphor_for(
    "debt is dragging you down every single month", fin).lower())
check("compound metaphor", m in fin["metaphor_system"]["compound_interest"], m)
check("no metaphor for science", metaphor_for("black holes bend light", sci) == "")
check("short line silent", metaphor_for("Save money", fin) == "")

# composed prompt carries the metaphor and the fine-art constraints
pos, neg = build_comfy_prompt(
    "A tiny seed growing into a money tree, clean vector illustration", fin,
    scene_text="Compound interest turns small savings into wealth")
check("metaphor injected", "visual metaphor:" in pos)
check("finance keeps the seed", "seed" in pos.lower())
check("vector request dropped", "vector" not in pos.lower())
check("fine-art constraints", "no people" in pos or "unpeopled" in pos)
print("   POS:", pos[:200])

# directives for LLM prompts
d = visual_directives(fin)
check("finance directives", "surreal" in d["medium"].lower())

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL FINANCE-STYLE CHECKS PASSED")
