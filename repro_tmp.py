import sys

sys.path.insert(0, "H:/AI REEL")
from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

TID = "d70acbb9-db70-4665-a9bf-e791e3f8f5ff"
repo = TopicRepository("H:/AI REEL/data/topics.db")
topic = repo.get_topic(TID)
scenes = repo.get_scenes(TID)
style = load_style_bible(topic.niche)
b = FFmpegBuilder(style, "instagram_reels")
inputs = [SceneInput(s.image_path, s.audio_path, s.narration_text,
                     s.duration_seconds, s.transition_type,
                     s.caption_position, s.word_timestamps) for s in scenes]
try:
    b.render(inputs, "H:/AI REEL/output/_tmp/repro.mp4")
    print("RENDER OK")
except Exception as e:
    print("RENDER FAILED:")
    print(str(e)[-1500:])
