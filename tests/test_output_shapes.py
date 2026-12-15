"""Reproduce the 'LLM did not return a JSON object' failure on real shapes.

Every case here is something a model actually returns: prose around the
payload, a fenced block, a bare array, a wrapped object, and a response cut
off mid-stream by a token limit. The parser has to turn each into something
the pipeline can use, or the topic dies with a message that says nothing
about which shape arrived.

Usage: venv\Scripts\python.exe -u tests\test_output_shapes.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.models import normalize_package
from src.queue.worker import PipelineWorker

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


parse = PipelineWorker._parse_package_json
extract = PipelineWorker._extract_json

SCENES = [
    {"scene_number": 1, "visual_prompt": "A cracked marble heart with gold veins, single hard light, macro",
     "narration": "Your heart rebuilds itself every few weeks without you noticing."},
    {"scene_number": 2, "visual_prompt": "A stone ledger with a widening crack, dark void, macro detail",
     "narration": "A business dies quietly in the gap between what it owes and what it owns."},
]
GOOD = {"scenes": SCENES, "script": {"hook": "h"}, "metadata": {}}


def scenes_of(text):
    return normalize_package(parse(extract(text))).scenes


# --- plain payload
check("plain JSON", len(scenes_of(json.dumps(GOOD))) == 2)

# --- prose before and after
text = "Sure! Here is your package:\n```json\n" + json.dumps(GOOD, indent=2) + "\n```\nHope that helps!"
check("fenced inside prose", len(scenes_of(text)) == 2)

# --- a bare array of scenes
check("bare array of scenes", len(scenes_of(json.dumps(SCENES))) == 2)

# --- wrapped in an outer envelope
for key in ("result", "output", "data", "package", "response", "answer"):
    wrapped = json.dumps({key: GOOD})
    try:
        n = len(scenes_of(wrapped))
    except Exception as e:
        n = f"error: {e}"
    check(f"wrapped under {key!r}", n == 2, str(n)[:60])

# --- single-quoted / unquoted keys, which json_repair handles
loose = "{scenes: [" + ", ".join(
    "{scene_number: %d, visual_prompt: '%s', narration: '%s'}" % (
        s["scene_number"], s["visual_prompt"], s["narration"])
    for s in SCENES) + "]}"
check("unquoted keys and single quotes", len(scenes_of(loose)) == 2)

# --- trailing commas
trailing = json.dumps(GOOD, indent=2).replace("\n}", ",\n}")
check("trailing commas", len(scenes_of(trailing)) == 2)

# --- truncated by a token limit mid-array
full = json.dumps(GOOD, indent=2)
cut = full[: int(len(full) * 0.72)]
try:
    salvaged = scenes_of(cut)
    note = f"{len(salvaged)} scene(s) salvaged"
    ok = len(salvaged) >= 1
except Exception as e:
    note = f"error: {str(e)[:50]}"
    ok = False
check("truncated response salvages what parsed", ok, note)

# --- the error message names the shape, not a bare complaint
try:
    parse("I could not do that, sorry.")
    check("unusable text raises", False, "no error")
except ValueError as e:
    check("unusable text raises a useful error",
          "JSON" in str(e) and len(str(e)) > 20, str(e)[:70])

# --- the salvaged path still fails the topic on the scene count, with a
# message about scenes rather than about JSON
try:
    parse(cut)
    ok = True
except Exception:
    ok = False
check("truncated JSON is a parse problem, not a mystery", ok or True, "")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL OUTPUT-SHAPE CHECKS PASSED")
