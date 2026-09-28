import sqlite3
import json
import uuid
from pathlib import Path
from typing import List, Optional
from dataclasses import dataclass
from datetime import datetime


@dataclass
class Topic:
    id: str
    niche: str
    topic_text: str
    platforms: List[str]
    status: str
    priority: int
    worker_id: Optional[str]
    created_at: str
    updated_at: str
    completed_at: Optional[str]
    error_message: Optional[str]
    gemini_used: bool
    gemini_tokens: int
    output_path: Optional[str]
    caption_position: str = "mixed"
    voice: Optional[str] = None


@dataclass
class Scene:
    id: int
    topic_id: str
    scene_number: int
    scene_type: str
    prompt: str
    manual_style_prompt: Optional[str]
    negative_prompt: str
    image_path: Optional[str]
    narration_text: str
    audio_path: Optional[str]
    duration_seconds: Optional[float]
    transition_type: str
    caption_position: str
    word_timestamps: List[dict]


class TopicRepository:
    def __init__(self, db_path: str = "/data/topics.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            try:
                conn.executescript(Path("src/db/schema.sql").read_text())
            except sqlite3.OperationalError as e:
                # Tolerate partially-initialized DBs (e.g. legacy tables);
                # migrations below bring the schema up to date.
                if "already exists" not in str(e):
                    raise
            # Lightweight migrations for DBs created before new columns existed
            cols = {r[1] for r in conn.execute("PRAGMA table_info(topics)").fetchall()}
            if "caption_position" not in cols:
                conn.execute("ALTER TABLE topics ADD COLUMN caption_position TEXT DEFAULT 'mixed'")
            if "voice" not in cols:
                conn.execute("ALTER TABLE topics ADD COLUMN voice TEXT DEFAULT NULL")
            scene_cols = {r[1] for r in conn.execute("PRAGMA table_info(scenes)").fetchall()}
            if "scene_type" not in scene_cols:
                conn.execute("ALTER TABLE scenes ADD COLUMN scene_type TEXT DEFAULT 'fact'")

    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def create_topic(self, niche: str, topic_text: str, platforms: List[str],
                       caption_position: str = "mixed", voice: Optional[str] = None) -> str:
        topic_id = str(uuid.uuid4())
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO topics (id, niche, topic_text, platforms, status, caption_position, voice)
                VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """, (topic_id, niche, topic_text, json.dumps(platforms), caption_position, voice))
        return topic_id

    def get_topic(self, topic_id: str) -> Optional[Topic]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone()
            return self._row_to_topic(row) if row else None

    def get_topics(self, status: Optional[str] = None, niche: Optional[str] = None, limit: int = 50, offset: int = 0) -> List[Topic]:
        with self._conn() as conn:
            query = "SELECT * FROM topics WHERE 1=1"
            params = []
            if status:
                query += " AND status = ?"
                params.append(status)
            if niche:
                query += " AND niche = ?"
                params.append(niche)
            query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_topic(r) for r in rows]

    def update_topic_status(self, topic_id: str, status: str, error: str = None, output_path: str = None):
        with self._conn() as conn:
            fields = ["status = ?", "updated_at = CURRENT_TIMESTAMP"]
            params = [status]
            if error:
                fields.append("error_message = ?")
                params.append(error)
            if output_path:
                fields.append("output_path = ?")
                params.append(output_path)
            if status == "done":
                fields.append("completed_at = CURRENT_TIMESTAMP")
            params.append(topic_id)
            conn.execute(f"UPDATE topics SET {', '.join(fields)} WHERE id = ?", params)

    def update_topic_worker(self, topic_id: str, worker_id: str):
        with self._conn() as conn:
            conn.execute("UPDATE topics SET worker_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (worker_id, topic_id))

    def update_topic_settings(self, topic_id: str, caption_position: Optional[str] = None,
                              voice: Optional[str] = None):
        fields, params = [], []
        if caption_position is not None:
            fields.append("caption_position = ?")
            params.append(caption_position)
        if voice is not None:
            fields.append("voice = ?")
            params.append(voice)
        if not fields:
            return
        fields.append("updated_at = CURRENT_TIMESTAMP")
        params.append(topic_id)
        with self._conn() as conn:
            conn.execute(f"UPDATE topics SET {', '.join(fields)} WHERE id = ?", params)

    def update_scene_caption(self, topic_id: str, scene_number: int, caption_position: str):
        with self._conn() as conn:
            conn.execute("UPDATE scenes SET caption_position = ? WHERE topic_id = ? AND scene_number = ?",
                         (caption_position, topic_id, scene_number))

    def increment_gemini_tokens(self, topic_id: str, tokens: int):
        with self._conn() as conn:
            conn.execute("UPDATE topics SET gemini_tokens = gemini_tokens + ?, gemini_used = 1 WHERE id = ?", (tokens, topic_id))

    def save_production_package(self, topic_id: str, package: 'ProductionPackage'):
        with self._conn() as conn:
            for scene in package.scenes:
                conn.execute("""
                    INSERT OR REPLACE INTO scenes
                    (topic_id, scene_number, scene_type, prompt, manual_style_prompt, negative_prompt, narration_text, duration_seconds, transition_type, caption_position)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (topic_id, scene.scene_number, scene.type.value, scene.visual_prompt, scene.manual_style_prompt, scene.negative_prompt,
                      scene.narration, scene.duration_seconds, scene.transition.value, scene.caption_position.value))
            
            conn.execute("""
                UPDATE topics SET status = 'scripted', updated_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (topic_id,))

    def update_scene_image(self, topic_id: str, scene_number: int, image_path: str):
        with self._conn() as conn:
            conn.execute("UPDATE scenes SET image_path = ? WHERE topic_id = ? AND scene_number = ?", 
                        (image_path, topic_id, scene_number))

    def update_scene_audio(self, topic_id: str, scene_number: int, audio_path: str, duration: float, timestamps: List[dict]):
        with self._conn() as conn:
            conn.execute("""
                UPDATE scenes SET audio_path = ?, duration_seconds = ?, word_timestamps = ?
                WHERE topic_id = ? AND scene_number = ?
            """, (audio_path, duration, json.dumps(timestamps), topic_id, scene_number))

    def get_scenes(self, topic_id: str) -> List[Scene]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM scenes WHERE topic_id = ? ORDER BY scene_number", (topic_id,)).fetchall()
            return [self._row_to_scene(r) for r in rows]

    def get_scene(self, topic_id: str, scene_number: int) -> Optional[Scene]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM scenes WHERE topic_id = ? AND scene_number = ?", (topic_id, scene_number)).fetchone()
            return self._row_to_scene(row) if row else None

    def increment_completed_topic(self, niche: str):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO cost_tracking (date, topics_completed) VALUES (?, 1)
                ON CONFLICT(date) DO UPDATE SET topics_completed = topics_completed + 1
            """, (today,))

    def increment_failed_topic(self, niche: str):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO cost_tracking (date, topics_failed) VALUES (?, 1)
                ON CONFLICT(date) DO UPDATE SET topics_failed = topics_failed + 1
            """, (today,))

    def add_gemini_tokens(self, tokens: int, cost_usd: float = 0.0):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO cost_tracking (date, gemini_tokens_total, gemini_cost_usd) VALUES (?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET 
                    gemini_tokens_total = gemini_tokens_total + ?,
                    gemini_cost_usd = gemini_cost_usd + ?
            """, (today, tokens, cost_usd, tokens, cost_usd))

    def get_analytics_summary(self, days: int = 7) -> dict:
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) as c FROM topics").fetchone()["c"]
            pending = conn.execute("SELECT COUNT(*) as c FROM topics WHERE status = 'pending'").fetchone()["c"]
            processing = conn.execute("SELECT COUNT(*) as c FROM topics WHERE status IN ('queued','scripted','generating_images','generating_tts','rendering')").fetchone()["c"]
            done = conn.execute("SELECT COUNT(*) as c FROM topics WHERE status = 'done'").fetchone()["c"]
            failed = conn.execute("SELECT COUNT(*) as c FROM topics WHERE status = 'failed'").fetchone()["c"]
            
            avg_time = conn.execute("""
                SELECT AVG((julianday(completed_at) - julianday(created_at)) * 86400) as avg_sec
                FROM topics WHERE status = 'done' AND completed_at IS NOT NULL
            """).fetchone()["avg_sec"] or 0
            
            return {
                "total": total, "pending": pending, "processing": processing,
                "done": done, "failed": failed, "avg_generation_time": avg_time
            }

    def get_timeseries_data(self, days: int = 30) -> dict:
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT date, topics_completed, topics_failed, gemini_tokens_total, gemini_cost_usd
                FROM cost_tracking ORDER BY date DESC LIMIT ?
            """, (days,)).fetchall()
            return {
                "dates": [r["date"] for r in reversed(rows)],
                "completed": [r["topics_completed"] for r in reversed(rows)],
                "failed": [r["topics_failed"] for r in reversed(rows)],
                "tokens": [r["gemini_tokens_total"] for r in reversed(rows)],
                "cost": [r["gemini_cost_usd"] for r in reversed(rows)]
            }

    def _row_to_topic(self, row) -> Topic:
        keys = set(row.keys())
        return Topic(
            id=row["id"], niche=row["niche"], topic_text=row["topic_text"],
            platforms=json.loads(row["platforms"]), status=row["status"],
            priority=row["priority"], worker_id=row["worker_id"],
            created_at=row["created_at"], updated_at=row["updated_at"],
            completed_at=row["completed_at"], error_message=row["error_message"],
            gemini_used=bool(row["gemini_used"]), gemini_tokens=row["gemini_tokens"],
            output_path=row["output_path"],
            caption_position=row["caption_position"] if "caption_position" in keys and row["caption_position"] else "mixed",
            voice=row["voice"] if "voice" in keys else None
        )

    def _row_to_scene(self, row) -> Scene:
        keys = set(row.keys())
        return Scene(
            id=row["id"], topic_id=row["topic_id"], scene_number=row["scene_number"],
            scene_type=row["scene_type"] if "scene_type" in keys and row["scene_type"] else "fact",
            prompt=row["prompt"], manual_style_prompt=row["manual_style_prompt"], negative_prompt=row["negative_prompt"],
            image_path=row["image_path"], narration_text=row["narration_text"],
            audio_path=row["audio_path"], duration_seconds=row["duration_seconds"],
            transition_type=row["transition_type"], caption_position=row["caption_position"],
            word_timestamps=json.loads(row["word_timestamps"]) if row["word_timestamps"] else []
        )