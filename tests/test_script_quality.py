import sys
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

from src.llm.models import (
    Scene, dedupe_sentences, naturalize_quote, normalize_package,
    visual_is_unrelated,
)
from src.queue.worker import (
    _base_visual, _duplicate_narrations, _duplicate_scenes,
)

failures = []


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        failures.append(name)


# Real rows: topic 51ff5100 scenes 4 & 6 share an identical narration.
s46 = [
    Scene(scene_number=4, visual_prompt="x" * 50,
          narration="This shift in brain function affects our subjective experience "
                    "of time, making it feel like it's flying by."),
    Scene(scene_number=6, visual_prompt="y" * 50,
          narration="This shift in brain function affects our subjective experience "
                    "of time, making it feel like it's flying by."),
]
check("identical narration flagged", _duplicate_narrations(s46) == [(6, 4)])

# Real rows: topic 2b3ba0ee scene 7 restates scene 2 with fewer words.
s27 = [
    Scene(scene_number=2, visual_prompt="x" * 50,
          narration="The human brain loses neurons as we age, "
                    "but the prefrontal cortex stays active"),
    Scene(scene_number=7, visual_prompt="y" * 50,
          narration="The prefrontal cortex stays active as we age"),
]
check("subset restatement flagged", _duplicate_narrations(s27) == [(7, 2)])

# Distinct lines must NOT flag.
ok = [
    Scene(scene_number=1, visual_prompt="x" * 50,
          narration="The human brain loses neurons as we age"),
    Scene(scene_number=2, visual_prompt="y" * 50,
          narration="Oceans cover most of the planet surface"),
]
check("distinct lines pass", _duplicate_narrations(ok) == [])

# Stored rows carry our old "depicting:" tails; the base motif must still match.
v168 = [
    Scene(scene_number=1, visual_prompt=(
        "A weathered stone heart cracked into two pieces, macro detail of "
        "patina and stone grain depicting: Imagine having someone by your side")),
    Scene(scene_number=6, visual_prompt=(
        "A weathered stone heart cracked into two pieces, macro detail of "
        "patina and stone grain depicting: According to research, being single")),
    Scene(scene_number=8, visual_prompt=(
        "A weathered stone heart cracked into two pieces, macro detail of "
        "patina and stone grain depicting: Follow us for more")),
]
dups = _duplicate_scenes(v168)
check("same motif + different tails flagged",
      {n for n, _ in dups} == {6, 8})

# Genuinely different pictures must NOT flag.
diff = [
    Scene(scene_number=1, visual_prompt=(
        "A weathered stone heart cracked into two pieces, macro detail of "
        "patina and stone grain, shallow depth of field")),
    Scene(scene_number=2, visual_prompt=(
        "An oxidized bronze hourglass fused into cracked marble, sand replaced "
        "by drifting ash and gold leaf, volumetric god rays")),
]
check("different pictures pass", _duplicate_scenes(diff) == [])

# Intra-field repeats collapse.
check("exact repeat collapses",
      dedupe_sentences("Time flies. Time flies.") == "Time flies.")
check("near repeat collapses",
      dedupe_sentences("Time flies fast. Time flies quickly.") == "Time flies fast.")
check("clean line untouched",
      dedupe_sentences("One clear sentence here.") == "One clear sentence here.")

# End to end through normalize_package.
pkg = normalize_package({"scenes": [
    {"scene_number": 1, "visual_prompt": "x" * 50,
     "narration": "Brains keep time. Brains keep time."},
]})
check("normalize dedupes", pkg.scenes[0].narration == "Brains keep time.")

# Anchor stripping helper.
check("base visual strips tail",
      _base_visual("A stone heart, macro detail depicting: hello world") == "A stone heart, macro detail")

# Relevance gate: generic motifs must fail, subject-led pictures must pass.
check("generic motif flagged",
      visual_is_unrelated(
          "Two branchial hearts pump blood to the gills",
          "A ceramic sphere suspended in mid-air, halo of light pouring "
          "through a window, macro detail of patina and stone grain") is True)
check("subject-led picture passes",
      visual_is_unrelated(
          "Two branchial hearts pump blood to the gills",
          "An ancient diving bell of branchial glass, blood-red gills glowing, "
          "macro detail of patina") is False)
check("short lines stay lenient",
      visual_is_unrelated("Hearts work hard", "A red heart sculpture") is False)
# House style guard: the prompt must keep enforcing wisdom hooks,
# no question openers, topic relevance, and payoff endings.
prompt_text = Path("H:/AI REEL/src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
check("prompt bans question hooks",
      "never a question" in prompt_text.lower())
check("prompt demands relevance",
      "must be about the topic" in prompt_text.lower())
check("prompt allows relevant visual subject words",
      "may repeat ordinary subject words" in prompt_text.lower())
check("prompt limits visual bans to declared words",
      "only narration words that must not appear" in prompt_text.lower())
check("prompt bans generic CTA ending",
      "never lead it" in prompt_text.lower())
check("prompt keeps fact niches free of invented people",
      "do not invent a narrator's family" in prompt_text.lower())

# Generic-name validation must match whole words. Short defaults such as
# "eli" must not reject unrelated words such as "believe".
check("generic names use word boundaries",
      r"\b" in Path("H:/AI REEL/src/queue/worker.py").read_text(encoding="utf-8"))

# Quote attribution must sound spoken, never "quote dash Unknown".
check("unknown tag stripped",
      naturalize_quote("'Love is a many-splendored thing.' - Unknown.") ==
      "'Love is a many-splendored thing.'")
check("named tag naturalized",
      naturalize_quote("'Time is what we want most.' - Albert Einstein.") ==
      "As Albert Einstein said, 'Time is what we want most.'")
check("plain line untouched",
      naturalize_quote("The brain keeps time as we age.") ==
      "The brain keeps time as we age.")
check("mid-sentence dash untouched",
      naturalize_quote("Well-known writers - and poets - shape culture.") ==
      "Well-known writers - and poets - shape culture.")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL SCRIPT-QUALITY CHECKS PASSED")
