"""Ad-hoc: re-render one topic with the current FFmpegBuilder settings.

Usage: venv\Scripts\python.exe rerender.py <topic_id> [platform]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

CAPTION_OVERRIDE = {"top": "upper_third", "middle": "center", "bottom": "lower_third"}

topic_id = sys.argv[1]
platform = sys.argv[2] if len(sys.argv) > 2 else "tiktok"

repo = TopicRepository()
topic = repo.get_topic(topic_id)
scenes = repo.get_scenes(topic_id)
builder = FFmpegBuilder(load_style_bible(topic.niche), platform)

inputs = []
for s in scenes:
    inputs.append(SceneInput(
        image_path=s.image_path,
        audio_path=s.audio_path,
        caption_text=s.narration_text,
        duration=s.duration_seconds or 4.0,
        transition=s.transition_type,
        caption_position=CAPTION_OVERRIDE.get(topic.caption_position, s.caption_position),
        word_timestamps=s.word_timestamps or [],
    ))

topic_dir = Path(repo.output_dir) / topic_id
out = topic_dir / f"rerender_{platform}.mp4"
builder.render(inputs, str(out))
print("wrote", out)
