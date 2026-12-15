"""A model that answers badly must hand over, not kill the topic.

The chain walks its links when a call fails to come back -- but a response
that arrives and then fails validation stopped there, so one weak link failed
the topic with "pin a different model" while the other links sat unused. This
builds a worker-shaped object with a fake LLM that returns a bad script from
its first model and a good one from its second, and asserts the fallback.
"""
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


from src.queue import worker as w
from src.queue.worker import PipelineWorker


class Repo:
    def __init__(self):
        self.script_model = None
        self.saved = None

    def get_topic(self, tid):
        return types.SimpleNamespace(
            id=tid, niche="science",
            topic_text="Venus takes 243 Earth days to spin once.",
            platforms=["instagram_reels"], require_approval=False,
            writing_model="auto", rendering_engine="pillow")

    def increment_gemini_tokens(self, *a, **k): pass
    def add_gemini_tokens(self, *a, **k): pass
    def set_script_model(self, tid, m): self.script_model = m
    def save_production_package(self, tid, pkg): self.saved = pkg
    def get_scenes(self, tid): return []
    def get_setting(self, *a, **k): return None


def good_package():
    # Each scene distinct, long enough to pass the word floor, and its prompt
    # shares the line's own subject words -- or the same validators that reject
    # the bad script reject this one too.
    lines = [
        ("Venus turns on its axis only once every 243 Earth days.",
         "A bronze armillary sphere showing a slow tilted axis of rotation, "
         "brass orbit rings, cold museum spotlight, deep void behind"),
        ("A single Venusian day outlasts its entire orbit around the sun.",
         "A cracked hourglass where one day of sand outlasts the whole orbit "
         "of wax above it, single harsh beam from the left, macro detail"),
        ("The sun would appear to rise in the west above the horizon.",
         "A brass sextant reflecting an inverted western horizon, salt-stained "
         "instrument surface, warm azimuth light and long shadow"),
        ("Thick clouds of sulfuric acid drift forever through the upper atmosphere.",
         "A blown glass retort holding amber sulfuric acid, refracted caustic "
         "on slate, drifting acid haze under a laboratory lamp"),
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
         "A chalkboard covered in orbital equations and spacecraft telemetry, "
         "dust in evening light, worn eraser and slate grain"),
    ]
    scenes = []
    for i, (narration, prompt) in enumerate(lines, 1):
        scenes.append({
            "scene_number": i, "type": "fact",
            "visual_prompt": prompt,
            "narration": narration,
            "duration_seconds": 4, "transition": "crossfade",
            "caption_position": "center",
        })
    return {"scenes": scenes, "metadata": {}}


def bad_package():
    """Two thin scenes with prompts unrelated to their lines: the failure that
    used to be non-retryable and now hands over to the next model."""
    return {
        "scenes": [
            {"scene_number": 1, "visual_prompt": "a sphere",
             "narration": "x", "duration_seconds": 4,
             "transition": "crossfade", "caption_position": "center"},
            {"scene_number": 2, "visual_prompt": "another sphere",
             "narration": "y", "duration_seconds": 4,
             "transition": "crossfade", "caption_position": "center"},
        ],
        "metadata": {}}


class FakeLLM:
    """Returns a script that fails the brief from the bad model (or from all,
    when always_bad is set), and a good one from the others."""

    def __init__(self, bad_model, good, always_bad=False):
        self.bad_model = bad_model
        self.good = good
        self.always_bad = always_bad
        self.calls = []

    # Manager plumbing the prune step and wave loop read. Everything is
    # healthy and every candidate is a known link: this test exercises the
    # handover logic, not the pruning.
    def _preferred(self, name):
        return name

    def _is_enabled(self, link):
        return True

    def _known_unhealthy(self, name):
        return False

    async def complete(self, prompt, system="", model=None, **kw):
        self.calls.append(model)
        import json
        # always_bad: every model fails. Otherwise only the named one does, and
        # the rest answer well -- which is the case that proves the handover.
        if self.always_bad or model == self.bad_model:
            return types.SimpleNamespace(
                content=json.dumps(bad_package()), tokens_used=10, model=model)
        return types.SimpleNamespace(
            content=json.dumps(self.good), tokens_used=10, model=model)


def build_worker(bad_model, always_bad=False):
    wk = PipelineWorker.__new__(PipelineWorker)
    wk.repo = Repo()
    wk.llm = FakeLLM(bad_model, good_package(), always_bad=always_bad)
    wk.script_model_candidates = ["ollama:gemma4:12b", "ollama:gemma-long:latest",
                                 "ollama:llama3.1:8b", "groq:qwen3.8-27b"]
    wk.db_path = "H:/AI REEL/data/topics.db"
    wk._report = lambda *a, **k: None
    wk.fanout_scene_jobs = lambda *a, **k: None
    return wk


print("=== a bad first model hands over to the next one ===")
wk = build_worker("ollama:gemma4:12b")

# Stub the prompt and parse helpers so only the fallback loop is exercised.
wk._load_prompt_parts = lambda *a, **k: ("system prompt", "user prompt")

async def run():
    from src.queue.worker import JobType
    await PipelineWorker._do_script(wk, "topic-1", {})

# _do_script touches the DB for status updates; point those at a no-op shim.
import sqlite3
class FakeConn:
    def execute(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False

import src.queue.worker as worker_mod
worker_mod.sqlite_connect = lambda *a, **k: FakeConn()

try:
    run = run()
    import asyncio
    asyncio.run(run)
    handed_over = True
except Exception as e:
    handed_over = False
    print("   raised:", type(e).__name__, e)

check("the loop completed without raising", handed_over)
check("a second model was asked",
      len(wk.llm.calls) >= 2, str(wk.llm.calls))
check("the good model's script was saved",
      wk.repo.saved is not None and len(wk.repo.saved.scenes) == 8,
      f"({len(wk.repo.saved.scenes) if wk.repo.saved else 0} scenes)")
check("the saved script names the model that passed",
      wk.repo.script_model in wk.script_model_candidates,
      str(wk.repo.script_model))
check("the failing model is not reported as the author",
      wk.repo.script_model != "ollama:gemma4:12b")

print("\n=== a topic's pin is asked for first ===")
wk2 = build_worker("ollama:llama3.1:8b")
wk2._load_prompt_parts = lambda *a, **k: ("s", "u")
wk2.repo.get_topic = lambda tid: types.SimpleNamespace(
    id=tid, niche="science", topic_text="Venus takes 243 days",
    platforms=["instagram_reels"], require_approval=False,
    writing_model="ollama:llama3.1:8b", rendering_engine="pillow")
try:
    asyncio.run(PipelineWorker._do_script(wk2, "topic-2", {}))
    ok = True
except Exception as e:
    ok = False
    print("   raised:", e)
check("a pinned topic still completes", ok)
check("the pinned model was asked first",
      wk2.llm.calls and wk2.llm.calls[0] == "ollama:llama3.1:8b",
      str(wk2.llm.calls))

print("\n=== when every model fails, the error names them ===")
wk3 = build_worker("__everything__", always_bad=True)   # every model fails
wk3._load_prompt_parts = lambda *a, **k: ("s", "u")
try:
    asyncio.run(PipelineWorker._do_script(wk3, "topic-3", {}))
    check("all-failing raises", False)
except Exception as e:
    msg = str(e)
    check("all-failing raises", True)
    check("the message names the models tried",
          "gemma4:12b" in msg and "llama3.1:8b" in msg, msg[:120])
    check("the advice says to pin a different model",
          "pin a different model" in msg.lower(), msg[-90:])

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
