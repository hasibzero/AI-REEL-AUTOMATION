"""Ad-hoc: dump the narration and image prompt stored for recent topics.

Usage: venv\Scripts\python.exe check_stored.py [topic_id] [count]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.sqlite_util import connect
from src.llm.models import content_words, visual_is_unrelated

topic_id = sys.argv[1] if len(sys.argv) > 1 else None
count = int(sys.argv[2]) if len(sys.argv) > 2 else 2

conn = connect("data/topics.db")
if topic_id:
    topics = [conn.execute(
        "SELECT id, topic_text, status FROM topics WHERE id = ?", (topic_id,)
    ).fetchone()]
else:
    topics = conn.execute(
        "SELECT id, topic_text, status FROM topics WHERE status != 'deleted' "
        "ORDER BY created_at DESC LIMIT ?", (count,)
    ).fetchall()

for topic in topics:
    print(f"== {topic['id'][:8]} [{topic['status']}] {topic['topic_text']}")
    for scene in conn.execute(
        "SELECT scene_number, narration_text, prompt, image_path FROM scenes "
        "WHERE topic_id = ? ORDER BY scene_number", (topic["id"],)
    ):
        narration = scene["narration_text"] or ""
        prompt = scene["prompt"] or ""
        shared = sorted(content_words(narration) & content_words(prompt))
        print(f"  #{scene['scene_number']} "
              f"img={'Y' if scene['image_path'] else 'n'} "
              f"related={not visual_is_unrelated(narration, prompt)} shared={shared}")
        print(f"     say:  {narration[:95]}")
        print(f"     draw: {prompt[:170]}")
    print()
conn.close()
