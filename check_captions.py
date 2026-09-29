"""Ad-hoc: check the ASS captions produced by each caption mode.

Usage: venv\Scripts\python.exe check_captions.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

WORDS = [
    {"word": "Debt", "start": 0.00, "end": 0.35},
    {"word": "does", "start": 0.35, "end": 0.60},
    # Overlapping timing, as Whisper sometimes produces.
    {"word": "not", "start": 0.55, "end": 0.80},
    {"word": "kill", "start": 0.80, "end": 1.10},
    {"word": "", "start": 1.10, "end": 1.20},
    # Running past the end of the clip.
    {"word": "businesses", "start": 1.10, "end": 9.99},
]

scene = SceneInput(
    image_path="x.png", audio_path="x.wav",
    caption_text="Debt does not kill businesses.",
    duration=1.6, transition="crossfade", caption_position="center",
    word_timestamps=WORDS,
)

out = Path("output/_caption_check")
out.mkdir(parents=True, exist_ok=True)
builder = FFmpegBuilder(load_style_bible("science"), "tiktok")

for mode in ("word", "sentence", "karaoke"):
    path = out / f"{mode}.ass"
    builder.build_ass([scene], [1.6], path, starts=[0.0], caption_mode=mode)
    events = [l for l in path.read_text(encoding="utf-8").splitlines()
              if l.startswith("Dialogue")]
    print(f"\n--- {mode} ({len(events)} events) ---")
    for e in events[:6]:
        print("  ", e.strip()[:130])
    if len(events) > 6:
        print(f"   ... {len(events) - 6} more")
