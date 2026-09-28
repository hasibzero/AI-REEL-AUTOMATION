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
    def __init__(self, db_path: str = "/data/topics.db", output_dir: Optional[str] = None):
        self.db_path = db_path
        # Root that holds <topic_id>/ folders. Derive it from the DB location
        # when not given explicitly (data/topics.db -> output/).
        if output_dir:
            self.output_dir = output_dir
        else:
            db_parent = Path(db_path).resolve().parent
            self.output_dir = str(db_parent.parent / "output") if db_parent.name == "data" \
                else str(db_parent / "output")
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
            # job_queue is created by whichever component touches the DB first
            # (API enqueue or worker init), so own its schema here too and keep
            # it independent of startup order.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS job_queue (
                    id TEXT PRIMARY KEY,
                    job_type TEXT NOT NULL,
                    topic_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    status TEXT DEFAULT 'waiting',
                    attempts INTEGER DEFAULT 0,
                    max_attempts INTEGER DEFAULT 3,
                    created_at REAL DEFAULT (strftime('%s', 'now')),
                    started_at REAL,
                    completed_at REAL,
                    error TEXT,
                    cancel_requested INTEGER DEFAULT 0
                )
            """)
            queue_cols = {r[1] for r in conn.execute("PRAGMA table_info(job_queue)").fetchall()}
            if "cancel_requested" not in queue_cols:
                conn.execute(
                    "ALTER TABLE job_queue ADD COLUMN cancel_requested INTEGER DEFAULT 0"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_job_queue_topic ON job_queue(topic_id)"
            )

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
            else:
                # Soft-deleted topics stay in the DB but are hidden everywhere
                query += " AND status != 'deleted'"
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

            # Split 'active' into genuinely-running vs stranded. An active row
            # whose worker died is not progress.
            queue_view = self.get_dashboard_queue()
            orphaned = [j for j in queue_view["active"] if j.get("orphaned")]
            running = [j for j in queue_view["active"] if not j.get("orphaned")]
            stuck = [j for j in orphaned if (j.get("age_sec") or 0) > 900]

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
                "queue": {"waiting": waiting, "active": len(running),
                          "orphaned": len(orphaned),
                          "failed": failed_jobs, "stuck": len(stuck)},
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

    # A claimed job is one an online worker reports as its current job. Allow a
    # grace period so a freshly-claimed job is not judged before the worker's
    # next heartbeat (15s) lands.
    ORPHAN_GRACE_SECONDS = 120

    def _claimed_keys(self, conn, now: float) -> set:
        """(job_type, topic8) pairs currently being worked on by a live worker."""
        claimed = set()
        try:
            rows = conn.execute(
                "SELECT worker_id, current_job, last_seen FROM worker_heartbeats"
            ).fetchall()
        except sqlite3.OperationalError:
            return claimed
        for r in rows:
            if (now - r["last_seen"]) > 60:      # worker itself is dead
                continue
            if r["current_job"] and ":" in r["current_job"]:
                jt, _, tid = r["current_job"].partition(":")
                claimed.add((jt, tid))
        return claimed

    def get_dashboard_queue(self, limit: int = 25) -> dict:
        """Live queue: what is genuinely running, what is queued, what is orphaned.

        An 'active' row is not proof of work. If no live worker claims it, the
        owning worker died and the row is stranded, so it is reported as
        orphaned rather than running.
        """
        import time as _time
        now = _time.time()
        with self._conn() as conn:
            claimed = self._claimed_keys(conn, now)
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

        def enrich(r, ts_key):
            d = dict(r)
            age = round(now - r[ts_key], 1) if r[ts_key] else None
            d["age_sec"] = age
            key = (r["job_type"], r["topic_id"][:8])
            d["claimed"] = key in claimed
            # Grace period: a just-claimed job has not heartbeated yet.
            d["orphaned"] = (
                not d["claimed"]
                and age is not None
                and age > self.ORPHAN_GRACE_SECONDS
            )
            return d

        return {
            "active": [enrich(r, "started_at") for r in active],
            "waiting": [enrich(r, "created_at") for r in waiting],
        }

    def reclaim_orphaned_jobs(self, min_age: Optional[int] = None) -> List[str]:
        """Requeue 'active' jobs that no live worker is actually running.

        Without this, a worker killed mid-job strands its row in 'active'
        forever: get_next_job only selects 'waiting', so the queue stalls and
        the topic can never finish.
        """
        import time as _time
        now = _time.time()
        min_age = self.ORPHAN_GRACE_SECONDS if min_age is None else min_age
        with self._conn() as conn:
            claimed = self._claimed_keys(conn, now)
            rows = conn.execute(
                "SELECT id, job_type, topic_id, started_at FROM job_queue WHERE status='active'"
            ).fetchall()
            stale = []
            for r in rows:
                age = now - r["started_at"] if r["started_at"] else 0
                if age <= min_age:
                    continue
                if (r["job_type"], r["topic_id"][:8]) in claimed:
                    continue
                stale.append(r["id"])
            if stale:
                conn.executemany(
                    "UPDATE job_queue SET status='waiting', started_at=NULL, "
                    "attempts=MAX(0, attempts-1) WHERE id=?",
                    [(sid,) for sid in stale],
                )
        return stale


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

    # ---------- Cancellation ----------

    def request_job_cancel(self, job_id: str) -> bool:
        """Flag a single job for cancellation. Returns False if unknown.

        A waiting job has nothing to interrupt, so it is cancelled outright.
        Only a running job needs the flag, for the worker to notice at its
        next checkpoint -- otherwise it would sit 'waiting' forever, since
        flagged jobs are never handed out.
        """
        with self._conn() as conn:
            row = conn.execute(
                "SELECT status, topic_id FROM job_queue WHERE id = ?", (job_id,)
            ).fetchone()
            if not row or row["status"] not in ("waiting", "active"):
                return False
            if row["status"] == "waiting":
                conn.execute(
                    "UPDATE job_queue SET status='cancelled', cancel_requested=1, "
                    "completed_at=strftime('%s','now') WHERE id = ?",
                    (job_id,),
                )
            else:
                conn.execute(
                    "UPDATE job_queue SET cancel_requested = 1 WHERE id = ?", (job_id,)
                )
            conn.execute(
                "UPDATE topics SET status='cancelled', updated_at=CURRENT_TIMESTAMP "
                "WHERE id = ? AND status NOT IN ('done', 'cancelled')",
                (row["topic_id"],),
            )
            return True

    def request_topic_cancel(self, topic_id: str) -> int:
        """Cancel every outstanding job for a topic. Returns jobs affected."""
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE job_queue SET status='cancelled', cancel_requested=1, "
                "completed_at=COALESCE(completed_at, strftime('%s','now')) "
                "WHERE topic_id = ? AND status = 'waiting'",
                (topic_id,),
            )
            waiting = cur.rowcount
            active = conn.execute(
                "UPDATE job_queue SET cancel_requested = 1 "
                "WHERE topic_id = ? AND status = 'active'",
                (topic_id,),
            ).rowcount
            if waiting or active:
                conn.execute(
                    "UPDATE topics SET status='cancelled', updated_at=CURRENT_TIMESTAMP "
                    "WHERE id = ? AND status NOT IN ('done', 'cancelled')",
                    (topic_id,),
                )
            return waiting + active

    def clear_waiting_jobs(self, job_type: Optional[str] = None) -> int:
        """Discard queued-but-unstarted jobs. Does not touch running ones."""
        sql = ("UPDATE job_queue SET status='cancelled', "
               "completed_at=strftime('%s','now') WHERE status='waiting'")
        params: tuple = ()
        if job_type:
            sql += " AND job_type = ?"
            params = (job_type,)
        with self._conn() as conn:
            return conn.execute(sql, params).rowcount

    def get_cancellable_jobs(self) -> List[dict]:
        """Jobs the user is allowed to cancel right now."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, job_type, topic_id, status, attempts, cancel_requested
                FROM job_queue
                WHERE status IN ('waiting', 'active')
                ORDER BY created_at
                """
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- Live process inventory ----------

    # Map a process to the logical service it provides. Order matters: the first
    # matching marker wins, so put specific markers before generic ones.
    SERVICE_MARKERS = (
        ("comfyui", "ComfyUI", ("comfyui", "main.py")),
        ("ollama", "Ollama", ("ollama",)),
        ("worker", "Pipeline worker", ("src.queue.worker",)),
        ("api", "FastAPI", ("uvicorn", "web_ui.backend")),
        ("frontend", "Frontend", ("vite",)),
        ("redis", "Redis", ("redis-server",)),
    )

    def get_process_inventory(self) -> dict:
        """Live CPU/memory/uptime for every process backing the pipeline.

        Several services run as launcher -> child pairs, and the launcher is a
        near-empty stub. Match every candidate per service and report the
        heaviest one, so we show the process actually doing the work.
        """
        try:
            import psutil
        except ImportError:
            return {"available": False, "processes": [], "system": {}}

        me = psutil.Process().pid
        candidates: dict[str, list] = {k: [] for k, _, _ in self.SERVICE_MARKERS}

        for proc in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
            try:
                if proc.info["pid"] == me:
                    continue
                cmd = " ".join(proc.info.get("cmdline") or [])
                name = proc.info.get("name") or ""
                hay = f"{name} {cmd}".lower()
                for key, label, markers in self.SERVICE_MARKERS:
                    if any(m in hay for m in markers):
                        with proc.oneshot():
                            rss = proc.memory_info().rss
                            candidates[key].append({
                                "service": key,
                                "label": label,
                                "pid": proc.info["pid"],
                                "name": name,
                                "memory_mb": round(rss / 1e6, 1),
                                "uptime_sec": round(__import__("time").time() - proc.create_time(), 1),
                                "threads": proc.num_threads(),
                                "_rss": rss,
                            })
                        break
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        found = []
        for key, label, _ in self.SERVICE_MARKERS:
            procs = candidates[key]
            if not procs:
                continue
            # The stub launcher and the real interpreter can both match; the
            # heavy one is the process that matters.
            procs.sort(key=lambda d: d["_rss"], reverse=True)
            main = dict(procs[0])
            main["instances"] = len(procs)
            main["memory_mb"] = round(sum(p["_rss"] for p in procs) / 1e6, 1)
            main.pop("_rss", None)
            try:
                main["cpu_percent"] = round(
                    psutil.Process(main["pid"]).cpu_percent(interval=0.2), 1
                )
            except Exception:
                main["cpu_percent"] = 0.0
            found.append(main)

        vm = psutil.virtual_memory()
        return {
            "available": True,
            "processes": sorted(found, key=lambda d: d["label"]),
            "system": {
                "cpu_percent": psutil.cpu_percent(interval=0.2),
                "ram_percent": vm.percent,
                "ram_used_gb": round(vm.used / 1e9, 1),
                "ram_total_gb": round(vm.total / 1e9, 1),
                "gpu": self._get_gpu_stats(),
            },
        }

    @staticmethod
    def _get_gpu_stats() -> list:
        """Per-GPU util/VRAM/temp via nvidia-smi. Empty list if unavailable."""
        import subprocess
        try:
            out = subprocess.run(
                ["nvidia-smi",
                 "--query-gpu=name,utilization.gpu,memory.total,memory.used,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=10,
            )
            if out.returncode != 0:
                return []
            gpus = []
            for i, line in enumerate(out.stdout.strip().splitlines()):
                parts = [p.strip() for p in line.split(",")]
                if len(parts) < 5:
                    continue
                name, util, total, used, temp = parts[:5]
                try:
                    gpus.append({
                        "index": i,
                        "name": name,
                        "util_percent": float(util),
                        "mem_total_mb": float(total),
                        "mem_used_mb": float(used),
                        "temp_c": float(temp),
                    })
                except ValueError:
                    continue
            return gpus
        except Exception:
            return []

    # ---------- Per-topic operations view ----------

    STAGES = ("script", "generate_images", "generate_tts", "render_video")

    def get_topic_jobs(self, topic_id: str) -> List[dict]:
        """Every job for a topic with derived duration, newest last."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, job_type, status, attempts, max_attempts, error,
                       created_at, started_at, completed_at, cancel_requested
                FROM job_queue WHERE topic_id = ? ORDER BY created_at
                """,
                (topic_id,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            start, end = d.get("started_at"), d.get("completed_at")
            d["duration_sec"] = round(end - start, 1) if (start and end and end >= start) else None
            d["running_sec"] = None
            if d["status"] == "active" and start:
                import time as _t
                d["running_sec"] = round(_t.time() - start, 1)
            out.append(d)
        return out

    def get_topic_stage_summary(self, topic_id: str) -> list:
        """Per-stage rollup so the UI can render a stepper without recomputing."""
        jobs = self.get_topic_jobs(topic_id)
        summary = []
        for stage in self.STAGES:
            mine = [j for j in jobs if j["job_type"] == stage]
            if not mine:
                summary.append({"stage": stage, "total": 0, "completed": 0,
                                "failed": 0, "active": 0, "waiting": 0,
                                "cancelled": 0, "state": "pending"})
                continue
            counts = {s: sum(1 for j in mine if j["status"] == s)
                      for s in ("completed", "failed", "active", "waiting", "cancelled")}
            if counts["active"]:
                state = "running"
            elif counts["waiting"]:
                state = "queued"
            elif counts["failed"]:
                state = "failed"
            elif counts["completed"] == len(mine):
                state = "done"
            else:
                state = "partial"
            summary.append({"stage": stage, "total": len(mine), "state": state, **counts})
        return summary

    def get_topic_outputs(self, topic_id: str) -> dict:
        """Which media actually exists on disk for a topic.

        The DB can claim a path that was never written (a failed render, a
        deleted file), so the UI must not trust the column alone.
        """
        import os as _os
        out_root = self.output_dir
        topic_dir = Path(out_root) / topic_id

        def probe(path: Path) -> Optional[dict]:
            try:
                if not path.is_file():
                    return None
                st = path.stat()
                return {
                    "name": path.name,
                    "size_mb": round(st.st_size / 1e6, 2),
                    "modified": st.st_mtime,
                    "url": f"/output/{topic_id}/{path.name}",
                }
            except OSError:
                return None

        topic = self.get_topic(topic_id)
        # Topic.platforms is already decoded to a list by _row_to_topic.
        platforms = topic.platforms if topic else []

        videos = []
        for p in platforms:
            info = probe(topic_dir / f"final_{p}.mp4")
            videos.append({"platform": p, "ready": info is not None, "file": info})

        scenes = []
        for s in self.get_scenes(topic_id):
            scenes.append({
                "scene_number": s.scene_number,
                "narration": s.narration_text,
                "duration": s.duration_seconds,
                "transition": s.transition_type,
                "caption_position": s.caption_position,
                "prompt": s.prompt,
                "image": probe(Path(s.image_path)) if s.image_path else None,
                "audio": probe(Path(s.audio_path)) if s.audio_path else None,
            })

        return {"topic_dir": str(topic_dir), "videos": videos, "scenes": scenes}

    def get_topic_status_counts(self) -> dict:
        """Topic counts per status, for filter chips and bulk-action targeting."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM topics GROUP BY status"
            ).fetchall()
        counts = {r["status"]: r["c"] for r in rows}
        counts["all"] = sum(counts.values())
        return counts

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