"""Killable render: flag flips mid-encode -> JobCancelled, no partial file."""
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

from src.utils.cancellation import JobCancelled
from src.video.ffmpeg_builder import FFmpegBuilder, RenderConfig, SceneInput

TMP = Path("C:/Users/hasib/AppData/Local/Temp/opencode/canceltest")
TMP.mkdir(parents=True, exist_ok=True)
IMG = TMP / "frame.png"
AUD = TMP / "tone.wav"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                "-i", "color=c=navy:s=1080x1920:d=1", "-frames:v", "1", str(IMG)],
               check=True, timeout=120)
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=30", str(AUD)],
               check=True, timeout=120)

style = {"typography": {"fonts": {"primary": "Space Grotesk"}, "font_size": 96,
                        "colors": {"accent": "#F39C12"}},
         "platform_adjustments": {"tiktok": {"safe_zone": {
             "top": 150, "bottom": 250, "left": 80, "right": 80}}}}
builder = FFmpegBuilder(style, "tiktok",
                        RenderConfig(fonts_dir="H:/AI REEL/fonts"))
scenes = [SceneInput(str(IMG), str(AUD), "cancel me please", 30.0,
                     "crossfade", "center", [])]
OUT = TMP / "cancelled.mp4"
for leftover in (OUT, TMP / (OUT.name + ".partial")):
    try:
        leftover.unlink(missing_ok=True)
    except OSError:
        pass

flag = {"stop": False}


def flip():
    time.sleep(4)
    flag["stop"] = True


threading.Thread(target=flip, daemon=True).start()
start = time.time()
try:
    builder.render(scenes, str(OUT),
                   cancel_check=lambda: flag["stop"])
    print("FAIL: render completed despite cancel")
    sys.exit(1)
except JobCancelled:
    dt = time.time() - start
    print(f"cancelled after {dt:.1f}s, partial file gone: {not OUT.exists()}")
    assert dt < 20, "took too long to react"
    assert not OUT.exists(), "partial mp4 left behind"
    print("CANCEL TEST PASSED")
