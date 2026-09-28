"""Ad-hoc: show whether each scene's image prompt matches its spoken line.

Usage: venv\Scripts\python.exe check_script.py [topic_id]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.sqlite_util import connect
from src.llm.models import content_words, visual_is_unrelated

topic_id = sys.argv[1] if len(sys.argv) > 1 else None

conn = connect("data/topics.db")
if topic_id is None:
    topic_id = conn.execute(
        "SELECT id FROM topics WHERE status != 'deleted' ORDER BY created_at DESC LIMIT 1"
    ).fetchone()[0]
topic = conn.execute(
    "SELECT id, status, quality FROM topics WHERE id = ?", (topic_id,)
).fetchone()
print(f"topic {topic['id'][:8]} status={topic['status']} quality={topic['quality']}\n")

for row in conn.execute(
    "SELECT scene_number, prompt, narration_text, image_path FROM scenes "
    "WHERE topic_id = ? ORDER BY scene_number", (topic_id,)
):
    narration = row["narration_text"] or ""
    visual = row["prompt"] or ""
    shared = sorted(content_words(narration) & content_words(visual))
    related = not visual_is_unrelated(narration, visual)
    flag = "OK " if related else "OFF"
    print(f"[{flag}] scene {row['scene_number']}  shared={shared}")
    print(f"       say:  {narration[:100]}")
    print(f"       draw: {visual[:130]}")
    print(f"       image: {'yes' if row['image_path'] else 'pending'}")
conn.close()
