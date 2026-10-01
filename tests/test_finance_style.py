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

# Finance is the educational finance vector cartoon identity (own
# style_category, merged over the surreal base with finance first).
check("finance category",
      fin.get("style_category") == "cinematic_educational_finance_vector")
check("love is not surreal", not is_surreal(love))
check("finance not surreal", not is_surreal(fin))

fin_mats = " ".join(fin["visual_identity"]["materials"]).lower()
check("finance leads with money materials",
      fin_mats.index("gold coin") < fin_mats.index("marble"))
check("finance negative blocks 3d rendering",
      "3d render" in fin["visual_identity"]["negative_prompt_additions"].lower()
      or "cgi" in fin["visual_identity"]["negative_prompt_additions"].lower())
check("finance negative does not ban the cartoon style",
      not any(w in fin["visual_identity"]["negative_prompt_additions"].lower()
              for w in ("chibi", "anime", "manga", "childish cartoon",
                        "flat infographic", "icon-only")))

check("summary finance header", "Finance Vector" in build_style_summary(fin))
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

# composed prompt carries the metaphor and the cartoon constraints
pos, neg = build_comfy_prompt(
    "A tiny seed growing into a money tree, clean vector illustration", fin,
    scene_text="Compound interest turns small savings into wealth")
# The bible's metaphor system is a fallback for a scene with no subject, not an
# override: appending it to a scene that already names a subject gave the model
# two competing subjects and it blended them.
check("no metaphor override", "visual metaphor:" not in pos, pos[:80])
check("the scene's own subject survives", "seed" in pos.lower() or "tree" in pos.lower())
check("finance keeps the seed", "seed" in pos.lower())
check("keeps illustration", "illustration" in pos.lower())
# The prompt is capped for followability, so the constraints appear only when
# they fit; what must never happen is a photo tail beside a cartoon one.
check("no photo tail", "editorial photograph" not in pos)
check("negative blocks 3d", "3d render" in neg.lower() or "cgi" in neg.lower())
check("negative does not ban the cartoon style",
      not any(w in neg.lower() for w in ("chibi", "anime", "manga",
                                         "childish cartoon", "flat infographic")))
print("   POS:", pos[:200])

# directives for LLM prompts
d = visual_directives(fin)
check("finance directives", "cartoon" in d["medium"].lower() or "finance" in d["medium"].lower())

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL FINANCE-STYLE CHECKS PASSED")
