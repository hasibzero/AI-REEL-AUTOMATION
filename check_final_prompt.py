"""Ad-hoc: compare a scene's stored prompt with the prompt sent to ComfyUI.

Usage: venv\Scripts\python.exe check_final_prompt.py [topic_id]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.sqlite_util import connect
from src.llm.models import visual_is_echo, visual_is_unrelated
from src.style_bible.loader import build_comfy_prompt, load_style_bible

topic_id = sys.argv[1] if len(sys.argv) > 1 else None

conn = connect("data/topics.db")
if topic_id:
    topics = [conn.execute(
        "SELECT id, niche, topic_text FROM topics WHERE id = ?", (topic_id,)).fetchone()]
else:
    topics = conn.execute(
        "SELECT id, niche, topic_text FROM topics WHERE status != 'deleted' "
        "ORDER BY created_at DESC LIMIT 1").fetchall()

for topic in topics:
    style = load_style_bible(topic["niche"])
    print(f"== {topic['id'][:8]} {topic['topic_text']}\n")
    for scene in conn.execute(
        "SELECT scene_number, narration_text, prompt FROM scenes "
        "WHERE topic_id = ? ORDER BY scene_number", (topic["id"],)
    ):
        narration = scene["narration_text"] or ""
        stored = scene["prompt"] or ""
        final, _ = build_comfy_prompt(stored, style)
        flags = []
        if visual_is_echo(narration, stored):
            flags.append("ECHO")
        if visual_is_unrelated(narration, stored):
            flags.append("UNRELATED")
        print(f"#{scene['scene_number']} {' '.join(flags)}")
        print(f"  say:  {narration}")
        print(f"  ai:   {stored[:200]}")
        print(f"  sent: {final[:200]}\n")
conn.close()
