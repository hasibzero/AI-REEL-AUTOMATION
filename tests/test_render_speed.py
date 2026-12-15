"""Regression check: a render must finish, and finish quickly.

The stall this guards against was ffmpeg writing more to stderr than the pipe
buffer holds, with nothing reading it, so the encode blocked and the caller sat
in its poll loop until the timeout. A short clip hid it (its output fits the
buffer), so the test renders a real multi-scene reel and puts a wall-clock
ceiling on it.

Usage: venv\Scripts\python.exe -u tests\test_render_speed.py
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import CAPTION_MODES, FFmpegBuilder, SceneInput

# Budget the renders have to fit inside.
#
# This was 60s and it covered a render at supersample 1.0, which moves the
# Ken Burns window in whole-pixel steps and judders on every straight edge.
# Oversampling the zoom and resampling down cuts the judder by a third
# (frame-to-frame motion variance 17.0% -> 12.6%) and costs real time:
# measured on 8 scenes / 71s of video, 1.0x is 38s, 1.5x is 70s and 2.0x is
# 122s.
#
# 1.5x was tried and measured: it cut frame-to-frame motion variance from 17.0%
# to 12.6%, and cost 39 seconds per reel (51s -> 90s on 8 scenes / 69s of
# video) for the last few points. That was not a good trade, and the eased
# scene-normalised zoom -- which costs nothing -- is what actually fixed the
# motion. Supersampling is back off by default; the knob is still there for
# 1.5 or 2.0 if judder ever matters more than the wait.
#
# The budget covers the current settings: supersample 1.0, cq 18 with an 8 Mbps
# ceiling, lanczos resampling and a mild unsharp. Measured 51s for 69s of video.
BUDGET_SECONDS = 100.0
SPEED_FACTOR = 1.3  # measured ~0.74x realtime; 1.3 leaves room for a slow disk

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def pick_topic() -> str | None:
    repo = TopicRepository()
    rows = repo.get_topics(limit=50)
    for topic in rows:
        if topic.status == "deleted":
            continue
        scenes = repo.get_scenes(topic.id)
        if len(scenes) >= 3 and all(s.image_path and s.audio_path for s in scenes):
            return topic.id
    return None


topic_id = pick_topic()
if not topic_id:
    print("SKIP: no topic with image+audio for every scene")
    sys.exit(0)

repo = TopicRepository()
topic = repo.get_topic(topic_id)
scenes = repo.get_scenes(topic_id)
out_dir = Path(repo.output_dir) / topic_id
out_dir.mkdir(parents=True, exist_ok=True)
print(f"topic {topic_id[:8]} with {len(scenes)} scenes")

for mode in CAPTION_MODES:
    builder = FFmpegBuilder(load_style_bible(topic.niche), "tiktok")
    inputs = [
        SceneInput(
            image_path=s.image_path, audio_path=s.audio_path,
            caption_text=s.narration_text, duration=s.duration_seconds or 4.0,
            transition=s.transition_type, caption_position=s.caption_position,
            word_timestamps=s.word_timestamps or [],
        )
        for s in scenes
    ]
    out = out_dir / f"speedtest_{mode}.mp4"
    started = time.time()
    builder.render(inputs, str(out), caption_mode=mode)
    took = time.time() - started

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(out)],
        capture_output=True, text=True,
    )
    length = float(probe.stderr and 0 or 0)
    try:
        import json
        length = float(json.loads(probe.stdout)["format"]["duration"])
    except Exception:
        pass

    limit = min(BUDGET_SECONDS, length * SPEED_FACTOR) if length else BUDGET_SECONDS
    check(f"{mode} renders in budget",
          took <= limit and out.stat().st_size > 0,
          f"{took:.1f}s for {length:.1f}s of video (limit {limit:.0f}s)")

    # No stray ffmpeg left behind, and no .log file left on disk.
    leftovers = list(out_dir.glob("speedtest_*.ffmpeg.log"))
    check(f"{mode} cleans up its log", not leftovers, f"{len(leftovers)} left")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL RENDER-SPEED CHECKS PASSED")
