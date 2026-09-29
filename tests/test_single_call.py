"""The script stage must be exactly one model call, or it fails loudly.

Two halves: the code makes one request (asserted by reading the AST, so a
future edit that adds a second call fails here), and a good response passes
validation while a bad one is rejected with the reason instead of being
patched up by another call.

Usage: venv\Scripts\python.exe -u tests\test_single_call.py
"""
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import src.queue.worker as worker_mod
from src.llm.models import normalize_package, script_word_count, word_count
from src.queue.worker import PipelineWorker

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# --- 1. the source makes exactly one call
tree = ast.parse((ROOT / "src/queue/worker.py").read_text(encoding="utf-8"))
do_script = next(n for n in ast.walk(tree)
                 if isinstance(n, ast.AsyncFunctionDef) and n.name == "_do_script")
llm_calls = [c for c in ast.walk(do_script)
             if isinstance(c, ast.Attribute) and c.attr == "complete"
             and isinstance(c.value, ast.Attribute) and c.value.attr == "llm"]
check("_do_script makes exactly one LLM call", len(llm_calls) == 1, str(len(llm_calls)))

called = {n.func.attr for n in ast.walk(do_script)
          if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
check("_do_script no longer calls a repair pass",
      not (called & {"_repair_thin_scenes", "_write_scene_visuals",
                     "_extend_scenes", "_retry_visual_prompts"}),
      str(sorted(called & {"_repair_thin_scenes", "_write_scene_visuals",
                           "_extend_scenes"})))

# --- 2. the prompt states the rules that are checked afterwards
template = (ROOT / "src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
for phrase in ("EXACTLY 8", "at least 150", "12 to 30 words",
               "Never copy your narration into visual_prompt",
               "the ONLY pass"):
    check(f"prompt states: {phrase[:38]!r}", phrase in template)

# --- 3. a good response passes
LINES = [
    "The ocean below you holds fifty times more carbon than the entire atmosphere above your head.",
    "Since the industrial revolution began, it has quietly taken up a third of every ton we have ever emitted.",
    "That absorption turns the water measurably more acidic, and thin shells pay for it before anything else does.",
    "Most people assume forests store the most carbon, which is exactly why planting trees feels like the answer.",
    "The biological pump does the real work: plankton die, sink, and drag carbon down into the dark water below.",
    "Locked inside deep sediment, that carbon stays out of the atmosphere for centuries, quietly balancing what we add.",
    "Without this deep vault the planet would already be several degrees warmer than it is on any given day.",
    "The sea is the oldest archive we hold of our own atmosphere, and every passing year of it is still being written down.",
]
SUBJECTS = [
    "a translucent blue sphere holding fifty glowing carbon atoms, dark void behind",
    "a soot-stained factory stack venting grey particles that bend down into the water",
    "a cutaway reef cross-section, a shell dissolving beside acidic water molecules",
    "a stone balance scale, one pan a small tree, the other an ocean wave",
    "an exploded section of the water column, plankton sinking through three layers",
    "a deep sediment core, organic matter sealed inside black stone",
    "a cracked stone globe with a mercury column rising in a carved groove",
    "a calm twilight sea surface lit from below by a cold green glow",
]

GOOD = {
    "scenes": [
        {
            "scene_number": i + 1,
            "type": ["hook", "fact", "fact", "fact", "story", "story", "quote", "cta"][i],
            "visual_prompt": (
                f"{SUBJECTS[i]}, sculpted in cracked marble and oxidised bronze, "
                f"single hard key light from the left, macro detail of stone grain, "
                f"deep negative space, fine-art editorial photograph"),
            "narration": LINES[i],
            "duration_seconds": 6.0,
            "transition": "crossfade",
            "caption_position": "bottom",
        }
        for i in range(8)
    ]
}
package = normalize_package(GOOD)
check("good package is 8 scenes", len(package.scenes) == 8, str(len(package.scenes)))
check("good package clears the word floor", script_word_count(package) >= 150,
      f"{script_word_count(package)} words")
try:
    PipelineWorker._validate_package(object(), package, "test-model")
    check("a good response passes validation", True)
except ValueError as e:
    check("a good response passes validation", False, str(e)[:110])

# --- 4. bad responses are rejected with the reason, not repaired
def rejects(label, payload, expect):
    try:
        PipelineWorker._validate_package(object(), normalize_package(payload), "m")
        check(f"rejects {label}", False, "accepted")
    except ValueError as e:
        check(f"rejects {label}", expect in str(e), str(e)[:100])


short = json.loads(json.dumps(GOOD))
short["scenes"] = short["scenes"][:5]
rejects("a 5 scene script", short, "8 required")

thin = json.loads(json.dumps(GOOD))
for s in thin["scenes"]:
    s["narration"] = "Too short."
rejects("lines under 8 words", thin, "spoken words")

echoed = json.loads(json.dumps(GOOD))
for s in echoed["scenes"]:
    s["visual_prompt"] = s["narration"]
rejects("narration copied into the prompt", echoed, "copied their narration")

blank = json.loads(json.dumps(GOOD))
for s in blank["scenes"]:
    s["visual_prompt"] = ""
rejects("missing image prompts", blank, "no image prompt")

reused = json.loads(json.dumps(GOOD))
reused["scenes"][6]["visual_prompt"] = reused["scenes"][5]["visual_prompt"]
rejects("a repeated image prompt", reused, "repeat an earlier image prompt")

dupe_line = json.loads(json.dumps(GOOD))
dupe_line["scenes"][5]["narration"] = dupe_line["scenes"][4]["narration"]
rejects("a repeated spoken line", dupe_line, "repeat an earlier line")

off_topic = json.loads(json.dumps(GOOD))
for s in off_topic["scenes"]:
    s["visual_prompt"] = ("A ceramic sphere suspended in mid-air, surrounded by a "
                          "halo of light, macro detail of glaze")
rejects("a generic motif", off_topic, "unrelated to their line")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL SINGLE-CALL CHECKS PASSED")
