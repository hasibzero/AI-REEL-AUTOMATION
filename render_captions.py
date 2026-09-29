"""Ad-hoc: render one finished topic once per caption mode.

Usage: venv\Scripts\python.exe render_captions.py <topic_id> [platform]
Writes final_<platform>_<mode>.mp4 next to the topic's own output.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import CAPTION_MODES, FFmpegBuilder, SceneInput

CAPTION_OVERRIDE = {"top": "upper_third", "middle": "center", "bottom": "lower_third"}

topic_id = sys.argv[1]
platform = sys.argv[2] if len(sys.argv) > 2 else "tiktok"

repo = TopicRepository()
topic = repo.get_topic(topic_id)
scenes = repo.get_scenes(topic_id)
out_dir = Path(repo.output_dir) / topic_id
out_dir.mkdir(parents=True, exist_ok=True)

for mode in CAPTION_MODES:
    builder = FFmpegBuilder(load_style_bible(topic.niche), platform)
    override = CAPTION_OVERRIDE.get(topic.caption_position or "mixed")
    inputs = [
        SceneInput(
            image_path=s.image_path,
            audio_path=s.audio_path,
            caption_text=s.narration_text,
            duration=s.duration_seconds or 4.0,
            transition=s.transition_type,
            caption_position=override or s.caption_position,
            word_timestamps=s.word_timestamps or [],
        )
        for s in scenes
    ]
    out = out_dir / f"captions_{mode}_{platform}.mp4"
    builder.render(inputs, str(out), caption_mode=mode)
    print(f"{mode:9} -> {out}")
