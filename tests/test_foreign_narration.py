"""A picture prompt must not carry another scene's spoken line.

Asked for the narration and the picture prompt of all eight scenes in one
response, the model sometimes trails the next scene's sentence at the end of the
current scene's prompt. Nothing caught it: the echo check compares a prompt with
its own line, and a borrowed sentence reads as new content. The model then draws
whatever that sentence describes, which is how a deep-sea reel ended up with a
portrait in it.

Usage: venv\Scripts\python.exe -u tests\test_foreign_narration.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.models import normalize_package

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


DEEP_SEA = "Sperm whales dive nine hundred meters, holding breath for ninety minutes to hunt in absolute darkness"
OCTOPUS = "At seven thousand meters, the Dumbo octopus glides with ear-like fins, a silhouette that defies surface logic"

# The exact shape seen in the wild: scene 2's prompt ends with scene 3's line.
leaked = normalize_package({"scenes": [
    {
        "scene_number": 1,
        "visual_prompt": (
            "A Dumbo octopus with large ear-like fins, soft translucent pink and "
            "purple body, floating in dark water, side profile view, uncluttered "
            f"dark blue background, {DEEP_SEA}"),
        "narration": OCTOPUS,
    },
    {
        "scene_number": 2,
        "visual_prompt": (
            "A sperm whale mid-dive, dark water, macro detail of skin, deep blue"),
        "narration": DEEP_SEA,
    },
]})
first = leaked.scenes[0].visual_prompt
check("the borrowed line is gone from the prompt",
      "sperm whale" not in first.lower(), first[-70:])
check("the scene's own subject survives", "octopus" in first.lower())
check("the other scene keeps its own prompt",
      "sperm whale" in leaked.scenes[1].visual_prompt.lower())

# A prompt that repeats its OWN line is still handled by the echo check, not
# here, and must not be gutted by this one.
own_echo = normalize_package({"scenes": [
    {
        "scene_number": 1,
        "visual_prompt": f"A bronze coin sinking slowly, {OCTOPUS}",
        "narration": OCTOPUS,
    },
    {
        "scene_number": 2,
        "visual_prompt": "A dark trench in the seabed, cold blue light",
        "narration": "The trench below holds more life than the reef above it.",
    },
]})
check("a prompt is not emptied by its own line",
      len(own_echo.scenes[0].visual_prompt) > 20,
      own_echo.scenes[0].visual_prompt[:70])

# A clean package is untouched.
clean = normalize_package({"scenes": [
    {"scene_number": i,
     "visual_prompt": f"Object study number {i} in marble and bronze, single hard light",
     "narration": f"Distinct fact number {i} about the deep ocean floor."}
    for i in range(1, 4)
]})
check("a clean package is left alone",
      all("Object study" in s.visual_prompt for s in clean.scenes))

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL FOREIGN-NARRATION CHECKS PASSED")
