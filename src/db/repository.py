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

    # ---------- Dashboard analytics ----------

    GEMINI_COST_PER_1K_TOKENS = 0.000075  # USD, Flash-class tier; adjust to your billing tier

    @staticmethod
    def _pct(values, p):
        """Nearest-rank percentile. Returns None for an empty sample."""
        if not values:
            return None
        s = sorted(values)
        k = max(0, min(len(s) - 1, int(round((p / 100.0) * len(s) + 0.5)) - 1))
        return s[k]

    def get_dashboard_overview(self) -> dict:
        """Single-call KPI set for the dashboard. All grounded in topics/job_queue."""
        with self._conn() as conn:
            q = conn.execute

            total = q("SELECT COUNT(*) c FROM topics").fetchone()["c"]
            done = q("SELECT COUNT(*) c FROM topics WHERE status='done'").fetchone()["c"]
            failed = q("SELECT COUNT(*) c FROM topics WHERE status='failed'").fetchone()["c"]
            in_flight = q(
                "SELECT COUNT(*) c FROM topics WHERE status NOT IN ('done','failed','pending')"
            ).fetchone()["c"]
            pending = q("SELECT COUNT(*) c FROM topics WHERE status='pending'").fetchone()["c"]

            tokens = q("SELECT COALESCE(SUM(gemini_tokens),0) t FROM topics").fetchone()["t"]

            # Per-topic wall-clock duration for finished topics (text timestamps)
            durations = [
                r["d"] for r in q(
                    """
                    SELECT (julianday(completed_at) - julianday(created_at)) * 86400.0 AS d
                    FROM topics
                    WHERE status='done' AND completed_at IS NOT NULL
                      AND julianday(completed_at) > julianday(created_at)
                    """
                ).fetchall() if r["d"] is not None
            ]

            waiting = q("SELECT COUNT(*) c FROM job_queue WHERE status='waiting'").fetchone()["c"]
            active = q("SELECT COUNT(*) c FROM job_queue WHERE status='active'").fetchone()["c"]
            failed_jobs = q("SELECT COUNT(*) c FROM job_queue WHERE status='failed'").fetchone()["c"]

            # Jobs abandoned mid-flight: active with a start time but never finished
            stuck = q(
                """
                SELECT COUNT(*) c FROM job_queue
                WHERE status='active' AND started_at IS NOT NULL
                  AND started_at < strftime('%s','now') - 900
                """
            ).fetchone()["c"]

            finished = done + failed
            return {
                "topics": {"total": total, "done": done, "failed": failed,
                           "in_flight": in_flight, "pending": pending},
                "success_rate": round(done / finished * 100, 1) if finished else None,
                "duration": {
                    "avg": round(sum(durations) / len(durations), 1) if durations else None,
                    "median": self._pct(durations, 50),
                    "p95": self._pct(durations, 95),
                    "samples": len(durations),
                },
                "queue": {"waiting": waiting, "active": active,
                          "failed": failed_jobs, "stuck": stuck},
                "cost": {
                    "tokens": tokens,
                    "usd": round(tokens / 1000.0 * self.GEMINI_COST_PER_1K_TOKENS, 4),
                },
            }

    def get_dashboard_funnel(self) -> list:
        """How many topics reached each pipeline stage (completed jobs, distinct topics)."""
        stages = [
            ("script", "Script"),
            ("generate_images", "Images"),
            ("generate_tts", "Voice"),
            ("render_video", "Render"),
        ]
        with self._conn() as conn:
            out = []
            for job_type, label in stages:
                row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT topic_id) c FROM job_queue
                    WHERE job_type = ? AND status IN ('completed','active')
                    """,
                    (job_type,),
                ).fetchone()
                out.append({"stage": job_type, "label": label, "topics": row["c"]})
            return out

    def get_dashboard_stage_timings(self) -> list:
        """Per-stage duration from job_queue (unix-epoch timestamps)."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT job_type,
                       completed_at - started_at AS dur
                FROM job_queue
                WHERE status='completed'
                  AND started_at IS NOT NULL AND completed_at IS NOT NULL
                  AND completed_at >= started_at
                """
            ).fetchall()
        buckets = {}
        for r in rows:
            buckets.setdefault(r["job_type"], []).append(r["dur"])
        out = []
        for job_type, vals in buckets.items():
            out.append({
                "stage": job_type,
                "count": len(vals),
                "avg": round(sum(vals) / len(vals), 1),
                "median": self._pct(vals, 50),
                "p95": self._pct(vals, 95),
            })
        return sorted(out, key=lambda d: d["avg"], reverse=True)

    def get_dashboard_failures(self, limit: int = 8) -> list:
        """Group job failures by a normalised error signature."""
        import re as _re
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT job_type, error FROM job_queue
                WHERE status='failed' AND error IS NOT NULL AND error != ''
                """
            ).fetchall()
        sig = {}
        for r in rows:
            err = r["error"]
            # Collapse volatile detail (ids, numbers, paths) so repeats group together
            key = _re.sub(r"[0-9a-f]{8,}", "<id>", err)
            key = _re.sub(r"\d+", "<n>", key)
            key = key.split("\n")[0][:160]
            k = (r["job_type"], key)
            sig.setdefault(k, {"stage": r["job_type"], "error": key, "count": 0})
            sig[k]["count"] += 1
        return sorted(sig.values(), key=lambda d: d["count"], reverse=True)[:limit]

    def get_dashboard_niches(self) -> list:
        """Volume, success rate and duration per niche."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT niche,
                       COUNT(*) total,
                       SUM(status='done') done,
                       SUM(status='failed') failed,
                       AVG(CASE WHEN status='done' AND completed_at IS NOT NULL
                                THEN (julianday(completed_at)-julianday(created_at))*86400.0
                           END) avg_dur
                FROM topics GROUP BY niche ORDER BY total DESC
                """
            ).fetchall()
        return [
            {
                "niche": r["niche"],
                "total": r["total"],
                "done": r["done"] or 0,
                "failed": r["failed"] or 0,
                "avg_duration": round(r["avg_dur"], 1) if r["avg_dur"] else None,
            }
            for r in rows
        ]

    def get_dashboard_throughput(self, days: int = 14) -> list:
        """Topics created vs completed per day, from the topics table itself."""
        with self._conn() as conn:
            created = {
                r["d"]: r["c"] for r in conn.execute(
                    "SELECT date(created_at) d, COUNT(*) c FROM topics "
                    "WHERE date(created_at) >= date('now', ?) GROUP BY d",
                    (f"-{days} day(s)",),
                ).fetchall()
            }
            completed = {
                r["d"]: r["c"] for r in conn.execute(
                    "SELECT date(completed_at) d, COUNT(*) c FROM topics "
                    "WHERE status='done' AND date(completed_at) >= date('now', ?) GROUP BY d",
                    (f"-{days} day(s)",),
                ).fetchall()
            }
        span = sorted(set(created) | set(completed))
        return [{"date": d, "created": created.get(d, 0), "completed": completed.get(d, 0)}
                for d in span]

    def get_dashboard_queue(self, limit: int = 25) -> dict:
        """Live queue view: what is running, what is waiting, and what is stuck."""
        import time as _time
        now = _time.time()
        with self._conn() as conn:
            active = conn.execute(
                """
                SELECT id, job_type, topic_id, attempts, started_at
                FROM job_queue WHERE status='active' ORDER BY started_at
                """
            ).fetchall()
            waiting = conn.execute(
                """
                SELECT id, job_type, topic_id, attempts, created_at
                FROM job_queue WHERE status='waiting'
                ORDER BY created_at LIMIT ?
                """,
                (limit,),
            ).fetchall()
        def age(ts):
            return round(now - ts, 1) if ts else None
        return {
            "active": [{**dict(r), "age_sec": age(r["started_at"])} for r in active],
            "waiting": [{**dict(r), "age_sec": age(r["created_at"])} for r in waiting],
        }

    def get_dashboard_activity(self, limit: int = 15) -> list:
        """Recent job transitions, newest first."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT job_type, topic_id, status, attempts, error,
                       COALESCE(completed_at, started_at, created_at) AS ts
                FROM job_queue
                WHERE status IN ('completed','failed')
                ORDER BY ts DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- Worker heartbeat ----------

    def record_worker_heartbeat(self, worker_id: str, current_job: Optional[str] = None) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS worker_heartbeats (
                    worker_id TEXT PRIMARY KEY,
                    current_job TEXT,
                    last_seen REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO worker_heartbeats (worker_id, current_job, last_seen)
                VALUES (?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE
                SET current_job=excluded.current_job, last_seen=excluded.last_seen
                """,
                (worker_id, current_job, __import__("time").time()),
            )

    def get_worker_heartbeats(self, stale_after: int = 60) -> list:
        """Workers seen recently, with an online flag."""
        import time as _time
        now = _time.time()
        try:
            with self._conn() as conn:
                rows = conn.execute(
                    "SELECT worker_id, current_job, last_seen FROM worker_heartbeats"
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [
            {**dict(r), "online": (now - r["last_seen"]) <= stale_after,
             "age_sec": round(now - r["last_seen"], 1)}
            for r in rows
        ]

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