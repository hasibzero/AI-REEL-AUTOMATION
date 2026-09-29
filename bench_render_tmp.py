"""Benchmark render variants on a real topic. Run from H:/AI REEL."""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import (
    FFmpegBuilder, RenderConfig, SceneInput, _nvenc_available,
)

print("nvenc available:", _nvenc_available())

TID = "957d0a99-afc2-4db9-a08c-e58a101dd65f"
repo = TopicRepository("H:/AI REEL/data/topics.db")
scenes = repo.get_scenes(TID)
assert scenes and all(s.image_path and s.audio_path for s in scenes), "incomplete assets"
style = load_style_bible("science")
inputs = [SceneInput(s.image_path, s.audio_path, s.narration_text,
                     s.duration_seconds, s.transition_type,
                     s.caption_position, s.word_timestamps) for s in scenes]
print(f"scenes: {len(inputs)}")

TMP = Path("H:/AI REEL/output/_tmp/bench")
TMP.mkdir(parents=True, exist_ok=True)


def check(path: Path):
    r = subprocess.run(
        ["H:/ffmpeg/bin/ffprobe.exe", "-v", "error", "-show_entries",
         "stream=width,height,duration", "-of", "csv", str(path)],
        capture_output=True, text=True, timeout=60)
    return r.stdout.strip().replace("\n", " | ")


configs = {
    "A_2x_medium": RenderConfig(),
    "B_1x_medium": RenderConfig(supersample=1),
    "C_1x_veryfast": RenderConfig(supersample=1, x264_preset="veryfast"),
    "D_1x_nvenc_p7": RenderConfig(supersample=1, encoder="nvenc",
                                  nvenc_preset="p7"),
    "E_1x_nvenc_p4": RenderConfig(supersample=1, encoder="nvenc",
                                  nvenc_preset="p4"),
}
for name, cfg in configs.items():
    b = FFmpegBuilder(style, "tiktok", cfg)
    out = TMP / f"{name}.mp4"
    start = time.time()
    try:
        b.render(list(inputs), str(out))
        dt = time.time() - start
        print(f"{name}: {dt:.0f}s size={out.stat().st_size//1024}KB [{check(out)}]")
    except Exception as e:
        print(f"{name} FAILED: {str(e)[:150]}")
print("BENCH DONE")
