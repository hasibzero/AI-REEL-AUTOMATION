"""Ad-hoc: time one render per caption mode, on an idle machine.

Usage: venv\Scripts\python.exe time_render.py <topic_id> [platform]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import CAPTION_MODES, FFmpegBuilder, SceneInput

CAPTION_OVERRIDE = {"top": "upper_third", "middle": "center", "bottom": "lower_third"}

topic_id = sys.argv[1]
platform = sys.argv[2] if len(sys.argv) > 2 else "tiktok"
only = sys.argv[3] if len(sys.argv) > 3 else None

repo = TopicRepository()
topic = repo.get_topic(topic_id)
scenes = repo.get_scenes(topic_id)
out_dir = Path(repo.output_dir) / topic_id
out_dir.mkdir(parents=True, exist_ok=True)
print(f"{len(scenes)} scenes, quality={topic.quality}, captions={topic.caption_mode}")

for mode in CAPTION_MODES:
    if only and mode != only:
        continue
    builder = FFmpegBuilder(load_style_bible(topic.niche), platform)
    override = CAPTION_OVERRIDE.get(topic.caption_position or "mixed")
    inputs = [
        SceneInput(
            image_path=s.image_path, audio_path=s.audio_path,
            caption_text=s.narration_text, duration=s.duration_seconds or 4.0,
            transition=s.transition_type, caption_position=override or s.caption_position,
            word_timestamps=s.word_timestamps or [],
        )
        for s in scenes
    ]
    out = out_dir / f"time_{mode}_{platform}.mp4"
    started = time.time()
    builder.render(inputs, str(out), caption_mode=mode)
    size = out.stat().st_size / 1e6 if out.exists() else 0
    print(f"  {mode:9} {time.time() - started:7.1f}s  {size:.1f} MB  -> {out.name}")
