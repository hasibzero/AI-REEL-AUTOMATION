"""The three "do we have images yet" gates must agree.

They did not. `remotion_pure` was added to the asset check and the image
fanout, but `_maybe_enqueue_render` still required an image on every scene,
so a Pillow topic finished its voice and then sat with nothing queued — the
voice was the whole output, and no reel ever rendered. Each gate is exercised
here through the same helper so they cannot drift apart again.
"""
import sqlite3
import sys

sys.path.insert(0, 'H:/AI REEL')

from src.queue.worker import (NO_IMAGE_ENGINES, PipelineWorker,
                              engine_needs_images)

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


print("=== the engine set every gate reads ===")
print("  NO_IMAGE_ENGINES:", sorted(NO_IMAGE_ENGINES))
check("remotion_pure is in it", "remotion_pure" in NO_IMAGE_ENGINES)
check("pillow is in it", "pillow" in NO_IMAGE_ENGINES)

print("\n=== engine_needs_images, for every engine the UI offers ===")
for engine, expect in [
    ("comfyui", True),
    ("comfyui_remotion", True),
    ("remotion", True),
    ("moviepy", True),
    ("remotion_pure", False),
    ("pillow", False),
    (None, True),          # an unset engine means the default, which is comfyui
    ("", True),
    ("bogus", True),       # an unknown engine waits for images, safely
]:
    got = engine_needs_images(engine)
    print("  {:16s} -> {}".format(str(engine), got))
    check("{!r} needs images == {}".format(engine, expect), got == expect)

print("\n=== all three gates agree, and none re-hard-codes the set ===")
src = open('H:/AI REEL/src/queue/worker.py', encoding='utf-8').read()
check("the render gate uses the helper",
      "engine_needs_images(getattr(topic, \"rendering_engine\", None))" in src)
check("the asset gate uses the helper",
      "require_images = engine_needs_images(engine)" in src)

# The set itself has to be written down once; what must not happen is a gate
# carrying its own copy. `_do_render` is excluded: it legitimately compares
# against engine names to dispatch, which is a switch and not a gate.
def body(fn_name: str) -> str:
    start = src.find("def " + fn_name + "(")
    if start < 0:
        return ""
    nxt = src.find("\n    async def ", start + 10)
    nxt2 = src.find("\n    def ", start + 10)
    end = min(x for x in (nxt, nxt2, len(src)) if x > 0)
    return src[start:end]

for fn in ("_maybe_enqueue_render", "fanout_scene_jobs"):
    b = body(fn)
    check("{} does not carry its own engine set".format(fn),
          '{"remotion_pure"' not in b
          and '("remotion_pure"' not in b
          and '== "remotion_pure"' not in b,
          "(no inline set)")
    check("{} reads the shared helper".format(fn),
          "engine_needs_images(" in b)

print("\n=== the stalled topic is unblockable now ===")
TID = "5a05b5a1-522e-436e-93ee-806a7e7ec717"
c = sqlite3.connect('H:/AI REEL/data/topics.db')
c.row_factory = sqlite3.Row
t = c.execute("SELECT rendering_engine FROM topics WHERE id=?",
              (TID,)).fetchone()
if t:
    engine = t["rendering_engine"]
    scenes = c.execute("SELECT audio_path, image_path FROM scenes WHERE topic_id=?",
                       (TID,)).fetchall()
    all_audio = all(s["audio_path"] for s in scenes)
    if engine_needs_images(engine):
        ready = all(s["image_path"] and s["audio_path"] for s in scenes)
    else:
        ready = all_audio
    print("  engine:", engine, "| audio 8/8:", all_audio)
    check("this Pillow topic's render now qualifies", ready,
          "(audio present, and pillow needs no images)")
else:
    print("  topic not found (already cleaned); skipped")

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
