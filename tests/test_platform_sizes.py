"""Every platform renders at its own shape.

Reels are 9:16, feed posts are 4:5 and square posts are 1:1. These are checked
against a real render, not against the constant, because the constant being
right is not the same as the video being the right size -- a size table that
nothing reads would pass a test that only looked at the table.

Usage: venv\Scripts\python.exe -u tests\test_platform_sizes.py
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.db.repository import TopicRepository  # noqa: E402
from src.style_bible.loader import load_style_bible  # noqa: E402
from src.video.ffmpeg_builder import (  # noqa: E402
    FFmpegBuilder, PLATFORM_SIZES, SceneInput, platform_size,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# --- the table itself
check("reel formats are 9:16",
      all(platform_size(p) == (1080, 1920)
          for p in ("tiktok", "youtube_shorts", "instagram_reels", "facebook_reels")))
check("feed post is 4:5", platform_size("instagram_feed_4x5") == (1080, 1350))
check("square post is 1:1", platform_size("instagram_square") == (1080, 1080))
check("an unknown platform keeps the 9:16 default rather than failing",
      platform_size("something_new") == (1080, 1920))

# --- the builder reads the table rather than a hardcoded frame
st = load_style_bible("science")
for plat, (w, h) in PLATFORM_SIZES.items():
    b = FFmpegBuilder(st, plat)
    check(f"{plat} config is {w}x{h}",
          (b.config.width, b.config.height) == (w, h),
          f"{b.config.width}x{b.config.height}")
# An explicit config still wins.
b = FFmpegBuilder(st, "instagram_square", __import__(
    "src.video.ffmpeg_builder", fromlist=["RenderConfig"]).RenderConfig(
        width=720, height=1280))
check("an explicit config overrides the platform", (b.config.width, b.config.height) == (720, 1280))

# --- and a real render comes out the right shape
topic = None
repo = TopicRepository()
for t in repo.get_topics(status="done", limit=40):
    scenes = repo.get_scenes(t.id)
    if scenes and all(s.image_path and s.audio_path and Path(s.image_path).exists()
                      for s in scenes):
        topic = t
        break

if not topic:
    print("\nSKIP  no finished topic with complete assets to render")
    print()
    print("FAILURES:", failures) if failures else print("ALL PLATFORM-SIZE CHECKS PASSED")
    sys.exit(1 if failures else 0)

scenes = repo.get_scenes(topic.id)
out_dir = Path("output") / topic.niche / str(topic.id)
out_dir.mkdir(parents=True, exist_ok=True)

for plat in PLATFORM_SIZES:
    w, h = platform_size(plat)
    out = out_dir / f"_sizetest_{plat}.mp4"
    inputs = [SceneInput(image_path=s.image_path, audio_path=s.audio_path,
                         caption_text=s.narration_text, duration=s.duration_seconds,
                         transition=s.transition_type,
                         caption_position=s.caption_position,
                         word_timestamps=s.word_timestamps) for s in scenes]
    try:
        started = time.time()
        path = FFmpegBuilder(load_style_bible(topic.niche), plat).render(
            inputs, str(out), caption_mode=getattr(topic, "caption_mode", "word") or "word")
        took = time.time() - started
        got = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
             "stream=width,height", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=60).stdout.strip()
        check(f"{plat} renders {w}x{h}", got == f"{w},{h}", f"got {got} in {took:.0f}s")
    except Exception as e:
        check(f"{plat} renders", False, str(e)[:90])
    finally:
        out.unlink(missing_ok=True)
        out.with_suffix(".ass").unlink(missing_ok=True)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL PLATFORM-SIZE CHECKS PASSED")