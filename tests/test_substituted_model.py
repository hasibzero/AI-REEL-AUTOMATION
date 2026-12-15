"""A substituted model must not consume another model's attempt.

`LLMManager.complete` honours a pin only while that link can answer; when it
cannot, it runs the rest of the chain. So asking for gemini can come back with
muse-spark. Counting that as "gemini tried" burned a slot on a model that had
already failed -- three of ten attempts spent on one model while six were never
used, which is how every link in the chain gets exhausted with most of the
chain never actually consulted.
"""
import asyncio
import sys
import types
from pathlib import Path

ROOT = Path("H:/AI REEL")
sys.path.insert(0, str(ROOT))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.queue.worker import PipelineWorker

BAD = ('{"scenes":[{"scene_number":1,"visual_prompt":"a sphere","narration":"x",'
       '"duration_seconds":4,"transition":"crossfade","caption_position":"center"}],"metadata":{}}')

# A valid eight-scene package, so the chain can succeed and the early exit is
# real. Every scene is distinct, long enough, and its prompt shares the line's
# subject -- otherwise every model fails validation and nothing is proven.
GOOD_SCENES = [
    ("Venus turns on its axis only once every 243 Earth days.",
     "A bronze armillary sphere showing a slow tilted axis of rotation, brass "
     "orbit rings, cold museum spotlight, deep void behind"),
    ("A single Venusian day outlasts its entire orbit around the sun.",
     "A cracked hourglass where one day of sand outlasts the whole orbit of "
     "wax above it, single harsh beam from the left, macro detail"),
    ("The sun would appear to rise in the west above the horizon.",
     "A brass sextant reflecting an inverted western horizon, salt-stained "
     "instrument surface, warm azimuth light and long shadow"),
    ("Thick clouds of sulfuric acid drift forever through the upper atmosphere.",
     "A blown glass retort holding amber sulfuric acid, refracted caustic on "
     "slate, drifting acid haze under a laboratory lamp"),
    ("The crushing pressure would flatten a steel submarine in an instant.",
     "A dented steel pressure sphere with rivet detail, abyssal pressure "
     "shadow buckling the hull, single key light across the dent"),
    ("Acid rain falls but evaporates long before reaching the scorched surface.",
     "A zinc gutter spilling evaporating acid droplets onto scorched rock "
     "surface, molten metal beads cooling, high contrast light"),
    ("Ancient volcanoes continuously reshape the entire surface of Venus.",
     "A fractured basalt shelf with glowing volcanic seams, molten surface "
     "haze rising, orange light from below and ash texture"),
    ("Every spacecraft year teaches scientists something genuinely new about Venus.",
     "A chalkboard covered in orbital equations and spacecraft telemetry, dust "
     "in evening light, worn eraser and slate grain"),
]

import json as _json

GOOD = _json.dumps({
    "scenes": [
        {"scene_number": i, "type": "fact", "visual_prompt": p,
         "narration": n, "duration_seconds": 4,
         "transition": "crossfade", "caption_position": "center"}
        for i, (n, p) in enumerate(GOOD_SCENES, 1)
    ],
    "metadata": {},
})


class SubstitutingLLM:
    """Pretends to be the chain: a pin that cannot answer is substituted."""

    def __init__(self):
        self.calls = []

    async def complete(self, prompt, system="", model=None, **kw):
        self.calls.append(model)
        # gemini "cannot answer", so the manager returns the first link --
        # muse-spark -- whatever was asked for.
        if model == "gemini-3.8-flash":
            return types.SimpleNamespace(
                content=BAD, tokens_used=1, model="opencode:muse-spark-1.3-contributor-free")
        if model == "opencode:muse-spark-1.3-contributor-free":
            return types.SimpleNamespace(content=BAD, tokens_used=1, model=model)
        return types.SimpleNamespace(content=GOOD, tokens_used=1, model=model)


class Repo:
    def __init__(self):
        self.script_model = None

    def get_topic(self, tid):
        return types.SimpleNamespace(
            id=tid, niche="science", topic_text="Venus takes 243 days",
            platforms=["instagram_reels"], require_approval=False,
            writing_model="auto", rendering_engine="pillow")

    def increment_gemini_tokens(self, *a, **k): pass
    def add_gemini_tokens(self, *a, **k): pass
    def set_script_model(self, tid, m): self.script_model = m


CANDS = ["opencode:muse-spark-1.3-contributor-free", "gemini-3.8-flash",
         "groq:qwen3.8-27b", "ollama:gemma4:12b"]


def build():
    wk = PipelineWorker.__new__(PipelineWorker)
    wk.repo = Repo()
    wk.llm = SubstitutingLLM()
    wk.script_model_candidates = list(CANDS)
    wk.db_path = "H:/AI REEL/data/topics.db"
    wk._report = lambda *a, **k: None
    wk._load_prompt_parts = lambda *a, **k: ("s", "u")
    wk.fanout_scene_jobs = lambda *a, **k: None
    return wk


import sqlite3


class FakeConn:
    def execute(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False


import src.queue.worker as worker_mod
worker_mod.sqlite_connect = lambda *a, **k: FakeConn()

print("=== a substituted model is not counted as its own attempt ===")
wk = build()
try:
    asyncio.run(PipelineWorker._do_script(wk, "t1", {}))
except Exception as e:
    print("   (raised:", str(e)[:120], ")")

print("   asks:", wk.llm.calls)
# muse-spark is asked once; the gemini attempt comes back as muse-spark and
# must be skipped rather than asked again; then groq answers and succeeds.
check("muse-spark is asked exactly once",
      wk.llm.calls.count("opencode:muse-spark-1.3-contributor-free") == 1,
      f"(asked {wk.llm.calls.count('opencode:muse-spark-1.3-contributor-free')}x)")
check("the chain moves on past the substitution",
      "groq:qwen3.8-27b" in wk.llm.calls, str(wk.llm.calls))
check("the saved script is credited to the model that actually wrote it",
      wk.repo.script_model == "groq:qwen3.8-27b", str(wk.repo.script_model))

print()
print("=== fewer wasted attempts ===")
before = len(wk.llm.calls)
print("   total LLM calls used: {} (chain has {} links)".format(before, len(CANDS)))
check("the substitution did not double-spend a link",
      before < len(CANDS), f"({before} calls for {len(CANDS)} links)")

print()
print("=== the failing pair is logged, so the gate can be audited ===")
import logging
records = []


class Capture(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage())


src = open('H:/AI REEL/src/queue/worker.py', encoding='utf-8').read()
check("the unrelated branch prints the narration",
      "unrelated scene %d" in src)
check("the unrelated branch prints the prompt",
      "prompt   : %s" in src)
check("the docstring says why",
      "how a misfiring rule" in src or "cannot be told" in src)

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
