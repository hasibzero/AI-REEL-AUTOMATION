"""The house medium must survive a model that omits it.

Science's bible says outright "nothing photorealistic". With apply_style=False
the scene prompt is sent exactly as the AI wrote it -- deliberately, so the
prompt on the topic page is the prompt that runs. But that also means the medium
only appears if the model wrote it, and the weakest model measured omitted it on
60% of prompts. Those scenes came back as photographs, which the bible bans.

The fix adds the medium and nothing else: not the camera, light or materials,
which is the tail that used to average two of each. So this checks both halves --
that a missing medium is supplied, and that the tail is still withheld.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path("H:/AI REEL")))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.style_bible.loader import (_medium_header, _names_medium,
                                     build_comfy_prompt, load_style_bible)

SCI = load_style_bible("science")
MEDIUM = _medium_header(SCI)
check("science declares a medium", bool(MEDIUM), repr(MEDIUM))

print()
print("=== a prompt that omits the medium gains it ===")
for scene in [
    "A cracked marble heart in smoked glass, single harsh light, macro detail",
    "A photorealistic portrait of a human heart, dramatic studio lighting",
    "Sharp macro of iridescent oil film, cold rim light",
]:
    positive, _ = build_comfy_prompt(scene, SCI, None, apply_style=False)
    check("medium leads the prompt for: " + scene[:34],
          positive.lower().startswith(MEDIUM.lower()),
          "-> " + positive[:70])

print()
print("=== a prompt that already names it is left alone ===")
already = "Cinematic educational vector cartoon of a cutaway heart showing chambers"
positive, _ = build_comfy_prompt(already, SCI, None, apply_style=False)
check("no duplicate medium", positive.lower().count("cinematic educational") == 1,
      f"(count {positive.lower().count('cinematic educational')})")

print()
print("=== the tail is still withheld, so no second camera ===")
got, _ = build_comfy_prompt("A cracked marble heart in smoked glass, hard light",
                            SCI, None, apply_style=False)
check("the tail is not applied when the bible does not ask",
      "flat 2D vector illustration" not in got,
      "-> " + got[-70:])

print()
print("=== a niche that opts out is respected ===")
style = dict(SCI)
style["prompt"] = {"enforce_medium": False}
got, _ = build_comfy_prompt("A cracked marble heart, hard light", style, None,
                            apply_style=False)
check("enforce_medium:false leaves the prompt alone",
      not got.lower().startswith(MEDIUM.lower()), "-> " + got[:60])

print()
print("=== a bible that forces the style is not double-dressed ===")
for niche in ("family", "love"):
    s = load_style_bible(niche)
    if not (s.get("prompt") or {}).get("apply_style"):
        continue
    got, _ = build_comfy_prompt("A bare wire gate with a bent latch", s, None)
    m = _medium_header(s).lower()
    check("{} is not prepended twice".format(niche),
          got.lower().count("retro anime") <= 1,
          f"(count {got.lower().count('retro anime')})")

print()
print("=== the prompt carries the instruction too ===")
prompt = Path("H:/AI REEL/src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
flat = " ".join(prompt.split())
check("the prompt says the medium leads",
      "STATE THE HOUSE MEDIUM" in prompt)
check("the prompt names the science rule",
      "nothing photorealistic" in flat)

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
