import sqlite3
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import List, Optional
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)

from src.db.sqlite_util import connect as sqlite_connect
from src.utils.config import settings

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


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
    caption_position: str = "bottom"
    voice: Optional[str] = None
    require_approval: bool = False
    reference_images: List[str] = None
    cost_usd: float = 0.0
    quality: str = "balanced"
    caption_mode: str = "karaoke"
    script_model: Optional[str] = None
    writing_model: str = "auto"
    uploaded_at: Optional[str] = None
    rendering_engine: str = "comfyui"

    def __post_init__(self):
        if self.reference_images is None:
            self.reference_images = []


def _resolve_writing_model(row, keys) -> str:
    """The pinned writing model for a topic.

    Prefers the single field, and falls back to whichever of the old pair was
    actually pinned, so a topic set up with two selectors before the single
    call keeps working instead of silently dropping back to auto.
    """
    pinned = row["writing_model"] if "writing_model" in keys else None
    if pinned and pinned != "auto":
        return pinned
    for old in ("script_model_choice", "prompt_model"):
        if old in keys and row[old] and row[old] != "auto":
            return row[old]
    return "auto"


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
    # The scene the script model composed: shapes, positions, motion (see
    # LLM prompt visual_spec and Remotion utils/visualSpec.ts). Read by the
    # `remotion_pure` engine. None on scripts written before the field.
    visual_spec: Optional[dict] = None


def _topic_key(text: str) -> str:
    """The words of a topic, for deciding whether it has been made before.

    Case, punctuation and spacing are what differ when the same idea comes back
    from the model, so they are dropped and only the words are compared.
    Filler that a topic is padded with goes too: "why does the ocean hold so
    much oxygen" and "why does the ocean hold so much oxygen?" are the same reel
    and should not both sit in the queue.
    """
    if not text:
        return ""
    t = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    t = re.sub(r"\b(why|what|how|when|where|who|the|a|an|is|are|do|does|did|"
               r"can|could|would|should|to|of|in|on|for|and|or|it|its|that|this)\b",
               " ", t)
    return re.sub(r"\s+", " ", t).strip()


# How alike two topics must be before the second counts as the same reel.
#
# Calibrated against what is actually in the queue: the one true paraphrase
# pair sits at 0.91 shared words, while the closest genuinely different pair --
# "what happens when you freeze a flame" against "what happens when you freeze
# a tornado in a bottle" -- sits at 0.50. 0.70 is between them with room on
# both sides. A higher threshold would let the paraphrase through; a lower one
# would start refusing real topics, which is the worse mistake: a missing idea
# costs nothing, a blocked one silently loses a reel.
NEAR_DUPLICATE = 0.75


def _same_topic(a: str, b: str) -> bool:
    """True when two topics are the same reel, exactly or in paraphrase."""
    ka, kb = _topic_key(a), _topic_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    wa, wb = set(ka.split()), set(kb.split())
    if len(wa) < 3 or len(wb) < 3:
        # Too short to judge by overlap; "a bee" and "a beetle" share nothing
        # meaningful and must not be merged on two common words.
        return False
    if wa <= wb or wb <= wa:
        # One key's words sit entirely inside the other's: the same subject
        # with padding on one side ("a bee can see ultraviolet light" against
        # the same line with "and also bees" trailing it). Same reel, and only
        # one of them belongs in the queue.
        return True
    return len(wa & wb) / len(wa | wb) >= NEAR_DUPLICATE


class TopicRepository:
    def __init__(self, db_path: str = None, output_dir: Optional[str] = None):
        # Default to the configured database. The previous hardcoded
        # "/data/topics.db" was a Linux path, which on Windows silently creates
        # a second database at <drive>:\data\topics.db and writes nothing to the
        # real one.
        self.db_path = db_path or settings.db_path
        # Root that holds <topic_id>/ folders. Derive it from the DB location
        # when not given explicitly (data/topics.db -> output/).
        if output_dir:
            self.output_dir = output_dir
        else:
            db_parent = Path(self.db_path).resolve().parent
            self.output_dir = str(db_parent.parent / "output") if db_parent.name == "data" \
                else str(db_parent / "output")
        self._init_db()

    def _init_db(self):
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite_connect(self.db_path) as conn:
            try:
                conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            except sqlite3.OperationalError as e:
                # Tolerate partially-initialized DBs (e.g. legacy tables);
                # migrations below bring the schema up to date.
                if "already exists" not in str(e):
                    raise
            # Lightweight migrations for DBs created before new columns existed
            cols = {r[1] for r in conn.execute("PRAGMA table_info(topics)").fetchall()}
            if "caption_position" not in cols:
                conn.execute("ALTER TABLE topics ADD COLUMN caption_position TEXT DEFAULT 'bottom'")
            if "voice" not in cols:
                conn.execute("ALTER TABLE topics ADD COLUMN voice TEXT DEFAULT NULL")
            for col, ddl in (
                ("require_approval", "ALTER TABLE topics ADD COLUMN require_approval INTEGER DEFAULT 0"),
                ("reference_images", "ALTER TABLE topics ADD COLUMN reference_images TEXT DEFAULT '[]'"),
                ("cost_usd", "ALTER TABLE topics ADD COLUMN cost_usd REAL DEFAULT 0"),
                ("quality", "ALTER TABLE topics ADD COLUMN quality TEXT DEFAULT 'balanced'"),
                ("caption_mode", "ALTER TABLE topics ADD COLUMN caption_mode TEXT DEFAULT 'karaoke'"),
                ("script_model", "ALTER TABLE topics ADD COLUMN script_model TEXT DEFAULT NULL"),
                # One model for the whole writing call. There were two fields
                # (script_model_choice, prompt_model) when the script and the
                # image prompts were separate calls; they are one response now,
                # so a single picker is what the UI should offer. The old
                # columns stay for rows written before the change and are folded
                # into writing_model.
                ("writing_model", "ALTER TABLE topics ADD COLUMN writing_model TEXT DEFAULT 'auto'"),
                # Ticked by hand once the reel has actually been posted. The
                # pipeline renders a file; putting it on a social account is a
                # person doing it in another app, so the only honest record of
                # that is one the person ticks. status='done' means "the file
                # exists", which is a different thing from "it is published".
                ("uploaded_at", "ALTER TABLE topics ADD COLUMN uploaded_at TIMESTAMP DEFAULT NULL"),
                # One picture per output shape, for a topic that asks for more
                # than one. image_path stays the 9:16 original so nothing that
                # reads it changes; the JSON column holds the others, keyed by
                # the aspect name (portrait_4x5, square). This one is on
                # scenes, so it is added below against scene_cols rather than
                # here: checked against the topics columns it would either
                # never run or raise "duplicate column" once it had.
            ):
                if col not in cols:
                    conn.execute(ddl)
            scene_cols = {r[1] for r in conn.execute("PRAGMA table_info(scenes)").fetchall()}
            if "scene_type" not in scene_cols:
                conn.execute("ALTER TABLE scenes ADD COLUMN scene_type TEXT DEFAULT 'fact'")
            if "alt_images" not in scene_cols:
                conn.execute("ALTER TABLE scenes ADD COLUMN alt_images TEXT DEFAULT NULL")
            # The scene the script model composed (shapes, positions, motion),
            # read by the `remotion_pure` engine.
            if "visual_spec" not in scene_cols:
                conn.execute("ALTER TABLE scenes ADD COLUMN visual_spec TEXT DEFAULT NULL")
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
                    cancel_requested INTEGER DEFAULT 0,
                    progress_done INTEGER DEFAULT 0,
                    progress_total INTEGER DEFAULT 0,
                    progress_step TEXT,
                    progress_note TEXT,
                    progress_at REAL
                )
            """)
            queue_cols = {r[1] for r in conn.execute("PRAGMA table_info(job_queue)").fetchall()}
            if "cancel_requested" not in queue_cols:
                conn.execute(
                    "ALTER TABLE job_queue ADD COLUMN cancel_requested INTEGER DEFAULT 0"
                )
            # Live progress for the long LLM stages: a script job is several
            # model calls behind one "processing" state, which reads as a hang.
            for col, ddl in (
                ("progress_done", "ALTER TABLE job_queue ADD COLUMN progress_done INTEGER DEFAULT 0"),
                ("progress_total", "ALTER TABLE job_queue ADD COLUMN progress_total INTEGER DEFAULT 0"),
                ("progress_step", "ALTER TABLE job_queue ADD COLUMN progress_step TEXT"),
                ("progress_note", "ALTER TABLE job_queue ADD COLUMN progress_note TEXT"),
                ("progress_at", "ALTER TABLE job_queue ADD COLUMN progress_at REAL"),
            ):
                if col not in queue_cols:
                    conn.execute(ddl)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_job_queue_topic ON job_queue(topic_id)"
            )
            # daily_llm gained Kilo tracking columns after creation.
            llm_cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_llm)").fetchall()}
            for col, ddl in (
                ("kilo_requests", "ALTER TABLE daily_llm ADD COLUMN kilo_requests INTEGER DEFAULT 0"),
                ("kilo_tokens", "ALTER TABLE daily_llm ADD COLUMN kilo_tokens INTEGER DEFAULT 0"),
                ("kilo_disabled", "ALTER TABLE daily_llm ADD COLUMN kilo_disabled INTEGER DEFAULT 0"),
                ("kilo_disabled_reason", "ALTER TABLE daily_llm ADD COLUMN kilo_disabled_reason TEXT DEFAULT NULL"),
                ("groq_requests", "ALTER TABLE daily_llm ADD COLUMN groq_requests INTEGER DEFAULT 0"),
                ("groq_tokens", "ALTER TABLE daily_llm ADD COLUMN groq_tokens INTEGER DEFAULT 0"),
                ("groq_disabled", "ALTER TABLE daily_llm ADD COLUMN groq_disabled INTEGER DEFAULT 0"),
                ("groq_disabled_reason", "ALTER TABLE daily_llm ADD COLUMN groq_disabled_reason TEXT DEFAULT NULL"),
            ):
                if llm_cols and col not in llm_cols:
                    conn.execute(ddl)

    def _conn(self):
        return sqlite_connect(self.db_path)

    def create_topic(self, niche: str, topic_text: str, platforms: List[str],
                       caption_position: str = "bottom", voice: Optional[str] = None,
                       require_approval: bool = False,
                       reference_images: Optional[List[str]] = None,
                       quality: str = "balanced",
                       caption_mode: str = "karaoke",
                       writing_model: str = "auto",
                       rendering_engine: Optional[str] = None,
                       tts_engine: Optional[str] = None) -> str:
        # Get default rendering engine from settings if not provided
        if rendering_engine is None:
            rendering_engine = self.get_setting(self.DEFAULT_RENDERING_ENGINE, "comfyui_remotion")
        
        topic_id = str(uuid.uuid4())
        with self._conn() as conn:
            # Never create the same reel twice.
            #
            # Every path that makes a topic goes through here -- the form, the
            # mined ideas, adopting a suggestion, a bulk batch -- and none of
            # them checked. Idea mining asks the model for more until it fills
            # the batch, so it will happily return something already in the
            # queue; that request is then paid for twice, generated twice, and
            # the duplicates sit in the list with nothing marking either as the
            # wrong one.
            #
            # Compared on the words rather than the string, because the same
            # idea comes back with different punctuation and capitalisation, and
            # an exact match would miss those. Deleted topics do not count: you
            # should be able to make one again after deleting it.
            #
            # Every niche, not just this one. The same words are the same reel
            # however they are styled -- a science reel and a love reel about
            # the same fact are two renders of one thing, and the second one
            # costs a full pipeline run to produce a video nobody asked for.
            key = _topic_key(topic_text)
            if key:
                rows = conn.execute(
                    "SELECT id, topic_text FROM topics "
                    "WHERE status != 'deleted'").fetchall()
                for r in rows:
                    existing = (r["topic_text"] if isinstance(r, sqlite3.Row)
                                 else r[1])
                    if _same_topic(existing, topic_text):
                        logger.info(
                            "topic already exists (%s), returning it "
                            "rather than making a second one",
                            "same words" if _topic_key(existing) == key
                            else "paraphrased")
                        return r["id"] if isinstance(r, sqlite3.Row) else r[0]
            conn.execute("""
                INSERT INTO topics (id, niche, topic_text, platforms, status, caption_position, voice,
                                    require_approval, reference_images, quality, caption_mode,
                                    writing_model, rendering_engine, tts_engine)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (topic_id, niche, topic_text, json.dumps(platforms), caption_position, voice,
                  1 if require_approval else 0, json.dumps(reference_images or []), quality,
                  caption_mode, writing_model, rendering_engine, tts_engine))
        return topic_id

    def find_existing_topic(self, niche: str, topic_text: str) -> Optional[str]:
        """The id of a live topic with these words already, or None.

        Exposed separately from create_topic so a caller can tell the
        difference between "made it" and "it was already there" -- otherwise a
        form resubmitted or an idea adopted twice queues a second script run
        over a topic that is already queued or finished.

        The niche argument is accepted but not used for filtering: the same
        words are the same reel in any niche (see create_topic), so a science
        topic has to find the love topic with the same words rather than
        queueing a second render of it.
        """
        key = _topic_key(topic_text)
        if not key:
            return None
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, topic_text FROM topics "
                "WHERE status != 'deleted'").fetchall()
        for r in rows:
            text = r["topic_text"] if isinstance(r, sqlite3.Row) else r[1]
            if _same_topic(text, topic_text):
                return r["id"] if isinstance(r, sqlite3.Row) else r[0]
        return None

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
                # A finished topic has no outstanding error. Without this the
                # message from the attempt that failed was still on the row,
                # so a retried-and-succeeded topic showed done next to a red
                # error about something no longer true.
                fields.append("error_message = NULL")
            params.append(topic_id)
            conn.execute(f"UPDATE topics SET {', '.join(fields)} WHERE id = ?", params)

    def update_topic_worker(self, topic_id: str, worker_id: str):
        with self._conn() as conn:
            conn.execute("UPDATE topics SET worker_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (worker_id, topic_id))

    def set_uploaded(self, topic_id: str, uploaded: bool = True) -> bool:
        """Tick (or untick) a reel as posted to its social accounts.

        This is the one piece of state a person sets, so it stores who did it
        and when. Unticking clears both, because leaving the timestamp behind
        would show a topic as uploaded with no date, which reads as a bug.
        Returns False when the topic does not exist, so the API can 404 rather
        than silently reporting success.

        Ticking also renames the reel in the upload folder to put [Done] in
        front. The folder is for bulk uploading, so the name is what the
        person is scanning in Explorer when they come back to upload the rest,
        and "which ones did I already post" is otherwise answered only by the
        site.
        """
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id FROM topics WHERE id = ?", (topic_id,)).fetchone()
            if not row:
                return False
            if uploaded:
                conn.execute(
                    "UPDATE topics SET uploaded_at = CURRENT_TIMESTAMP, "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (topic_id,))
            else:
                conn.execute(
                    "UPDATE topics SET uploaded_at = NULL, "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = ?", (topic_id,))
        self._mark_staged_files(topic_id, uploaded)
        return True

    # The marker on a staged file that says it has been posted. Bracketed and
    # leading so it sorts to the top and is obvious in Explorer's list view.
    DONE_MARK = "[Done] "

    def _mark_staged_files(self, topic_id: str, uploaded: bool) -> None:
        """Add or remove the [Done] prefix on this topic's staged videos.

        Only the copies in the upload folder are renamed. The originals under
        output/<niche>/<topic-id>/ keep their names, because the site's video
        URLs and the render record both point at them and renaming those would
        break playback.

        Best effort throughout: a file locked by Explorer, or a folder that has
        been moved, must not stop the tick itself from being recorded.
        """
        try:
            from src.utils.config import settings
            staged = Path(settings.upload_dir)
            if not staged.is_dir():
                return
            # The staged file keeps the rendered name, so find this topic's
            # videos by that name rather than guessing from the topic text.
            wanted = set()
            media = self.get_topic_outputs(topic_id)
            for v in media.get("videos", []):
                # The video entry is {'file': {...}, 'platform': ..., 'ready': ...}
                info = v.get("file") or {}
                name = info.get("name") or Path(info.get("path") or "").name
                if name:
                    wanted.add(name)
            for original in wanted:
                for candidate in (staged / original, staged / (self.DONE_MARK + original)):
                    if not candidate.exists():
                        continue
                    target = (staged / (self.DONE_MARK + original) if uploaded
                              else staged / original)
                    if candidate == target:
                        break
                    try:
                        os.replace(candidate, target)
                    except OSError as e:
                        logger.info("could not rename %s: %s", candidate.name, e)
                    break
        except Exception as e:
            logger.info("could not mark staged files for %s: %s",
                        str(topic_id)[:8], e)

    def uploaded_topic_ids(self) -> set:
        """The ticked topic ids, for filtering a list in one query."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id FROM topics WHERE uploaded_at IS NOT NULL"
            ).fetchall()
        return {r["id"] if isinstance(r, sqlite3.Row) else r[0] for r in rows}

    def update_topic_settings(self, topic_id: str, caption_position: Optional[str] = None,
                              voice: Optional[str] = None, quality: Optional[str] = None,
                               caption_mode: Optional[str] = None,
                                writing_model: Optional[str] = None,
                                script_model_choice: Optional[str] = None,
                                rendering_engine: Optional[str] = None,
                                 tts_engine: Optional[str] = None):
        fields, params = [], []
        # The old two-field API is still accepted so an older client does not
        # error, but both land in the single column.
        if writing_model is None:
            writing_model = script_model_choice
        fields, params = [], []
        if caption_position is not None:
            fields.append("caption_position = ?")
            params.append(caption_position)
        if voice is not None:
            fields.append("voice = ?")
            params.append(voice)
        if quality is not None:
            fields.append("quality = ?")
            params.append(quality)
        if caption_mode is not None:
            fields.append("caption_mode = ?")
            params.append(caption_mode)
        if writing_model is not None:
            fields.append("writing_model = ?")
            params.append(writing_model)
        if rendering_engine is not None:
            fields.append("rendering_engine = ?")
            params.append(rendering_engine)
        if tts_engine is not None:
            fields.append("tts_engine = ?")
            params.append(tts_engine)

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

    def delete_scene(self, topic_id: str, scene_number: int):
        """Delete a scene so it never renders. Returns counts for the UI.

        Also removes its media files and cancels its still-outstanding
        image/TTS jobs (a render only ever sees DB rows, so dropping the
        row is what excludes it from the video).
        """
        from pathlib import Path as _Path
        with self._conn() as conn:
            row = conn.execute(
                "SELECT image_path, audio_path FROM scenes WHERE topic_id = ? AND scene_number = ?",
                (topic_id, scene_number)).fetchone()
            if not row:
                return {"deleted": False}
            remaining = conn.execute(
                "SELECT COUNT(*) FROM scenes WHERE topic_id = ?", (topic_id,)).fetchone()[0]
            if remaining <= 1:
                return {"deleted": False, "error": "cannot delete the last scene"}
            conn.execute("DELETE FROM scenes WHERE topic_id = ? AND scene_number = ?",
                         (topic_id, scene_number))
            jobs = conn.execute(
                """UPDATE job_queue SET status='cancelled', cancel_requested=1,
                   completed_at=COALESCE(completed_at, strftime('%s','now'))
                   WHERE topic_id = ? AND status IN ('waiting', 'active')
                   AND job_type IN ('generate_images', 'generate_tts')
                   AND json_extract(payload, '$.scene.scene_number') = ?""",
                (topic_id, scene_number)).rowcount
        removed = []
        for p in (row["image_path"], row["audio_path"]):
            try:
                if p and _Path(p).is_file():
                    _Path(p).unlink()
                    removed.append(_Path(p).name)
            except OSError:
                pass
        return {"deleted": True, "files_removed": removed, "jobs_cancelled": jobs}

    def set_script_model(self, topic_id: str, model: Optional[str]):
        with self._conn() as conn:
            conn.execute("UPDATE topics SET script_model = ? WHERE id = ?", (model, topic_id))

    def increment_gemini_tokens(self, topic_id: str, tokens: int):
        with self._conn() as conn:
            conn.execute("UPDATE topics SET gemini_tokens = gemini_tokens + ?, gemini_used = 1 WHERE id = ?", (tokens, topic_id))

    def save_production_package(self, topic_id: str, package: 'ProductionPackage'):
        with self._conn() as conn:
            for scene in package.scenes:
                conn.execute("""
                    INSERT OR REPLACE INTO scenes
                    (topic_id, scene_number, scene_type, prompt, manual_style_prompt, negative_prompt, narration_text, duration_seconds, transition_type, caption_position, visual_spec)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (topic_id, scene.scene_number, scene.type.value, scene.visual_prompt, scene.manual_style_prompt, scene.negative_prompt,
                      scene.narration, scene.duration_seconds, scene.transition.value, scene.caption_position.value,
                      json.dumps(scene.visual_spec) if scene.visual_spec else None))

            conn.execute("""
                UPDATE topics SET status = 'scripted', updated_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (topic_id,))

    def update_scene_image(self, topic_id: str, scene_number: int, image_path: str,
                            alt_images: Optional[dict] = None):
            """Record a scene's picture, plus any other shapes it was drawn in.

            `alt_images` maps an aspect name to a path. It is written whole
            rather than merged here, so a caller that regenerates one shape
            while keeping another has to pass the full set -- which is the
            caller's business, not this layer's.
            """
            with self._conn() as conn:
                if alt_images is None:
                    conn.execute("UPDATE scenes SET image_path = ? WHERE topic_id = ? AND scene_number = ?",
                                (image_path, topic_id, scene_number))
                else:
                    conn.execute(
                        "UPDATE scenes SET image_path = ?, alt_images = ? "
                        "WHERE topic_id = ? AND scene_number = ?",
                        (image_path, json.dumps(alt_images), topic_id, scene_number))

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
                "UPDATE topics SET status='cancelled', updated_at=CURRENT_TIMESTAMP, completed_at=CURRENT_TIMESTAMP "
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
                    "UPDATE topics SET status='cancelled', updated_at=CURRENT_TIMESTAMP, completed_at=CURRENT_TIMESTAMP "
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
        from src.video.ffmpeg_builder import silent_spawn_kwargs
        try:
            out = subprocess.run(
                ["nvidia-smi",
                 "--query-gpu=name,utilization.gpu,memory.total,memory.used,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=10,
                # nvidia-smi is a console program and this runs on the
                # dashboard poll, so without this a window flashes every few
                # seconds.
                **silent_spawn_kwargs(),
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

    STAGES = ("script", "generate_images", "generate_tts", "render_video", "publish")

    def get_topic_jobs(self, topic_id: str) -> List[dict]:
        """Every job for a topic with derived duration, newest last."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, job_type, status, attempts, max_attempts, error,
                       created_at, started_at, completed_at, cancel_requested,
                       progress_done, progress_total, progress_step,
                       progress_note, progress_at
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
            done, total = d.get("progress_done") or 0, d.get("progress_total") or 0
            d["progress_pct"] = (
                round(min(100, done / total * 100)) if total else None
            )
            out.append(d)
        return out

    def set_job_progress(self, job_id: str, done: int = 0, total: int = 0,
                         step: Optional[str] = None, note: Optional[str] = None):
        """Publish where a long job is, so the UI can show it moving.

        Cheap enough to call after every step: one indexed UPDATE on a column
        pair the API already returns, so a poll or websocket push carries the
        new note without any extra plumbing.
        """
        import time as _t
        with self._conn() as conn:
            conn.execute(
                "UPDATE job_queue SET progress_done = ?, progress_total = ?, "
                "progress_step = ?, progress_note = ?, progress_at = ? WHERE id = ?",
                (done, total, step, note, _t.time(), job_id),
            )

    def get_active_job(self, topic_id: str) -> Optional[dict]:
        """The job a topic is currently sitting on, with its progress."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id, job_type, status, started_at, running_sec, "
                "progress_done, progress_total, progress_step, progress_note "
                "FROM (SELECT *, CAST(strftime('%s','now') AS REAL) - started_at "
                "AS running_sec FROM job_queue) "
                "WHERE topic_id = ? AND status = 'active' ORDER BY started_at DESC LIMIT 1",
                (topic_id,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        done, total = d.get("progress_done") or 0, d.get("progress_total") or 0
        d["progress_pct"] = round(min(100, done / total * 100)) if total else None
        return d

    def get_topic_stage_summary(self, topic_id: str) -> list:
        """Per-stage rollup so the UI can render a stepper without recomputing."""
        jobs = self.get_topic_jobs(topic_id)
        summary = []
        for stage in self.STAGES:
            mine = [j for j in jobs if j["job_type"] == stage]
            if not mine:
                summary.append({"stage": stage, "total": 0, "completed": 0,
                                "failed": 0, "active": 0, "waiting": 0,
                                "cancelled": 0, "state": "pending",
                                "seconds": 0, "running_sec": None})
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
            summary.append({"stage": stage, "total": len(mine), "state": state, **counts,
                              "seconds": round(sum(j["duration_sec"] or 0 for j in mine), 1),
                              "running_sec": max([j["running_sec"] or 0 for j in mine] or [0]) or None})
        return summary

    def get_topic_outputs(self, topic_id: str) -> dict:
        """Which media actually exists on disk for a topic.

        The DB can claim a path that was never written (a failed render, a
        deleted file), so the UI must not trust the column alone.
        """
        import os as _os
        out_root = self.output_dir
        topic = self.get_topic(topic_id)
        # Topic.platforms is already decoded to a list by _row_to_topic.
        platforms = topic.platforms if topic else []

        # output/<niche>/<topic-id>/, with the old flat layout as a fallback so
        # topics rendered before the niche folders still resolve.
        niche = re.sub(r"[^0-9A-Za-z _.\-]", " ", (topic.niche if topic else "") or "")
        niche = re.sub(r"\s+", " ", niche).strip(" ._-").lower() or "general"
        flat_dir = Path(out_root) / topic_id
        topic_dir = Path(out_root) / niche / topic_id
        if not topic_dir.exists() and flat_dir.exists():
            topic_dir = flat_dir

        def probe(path: Path) -> Optional[dict]:
            try:
                if not path.is_file():
                    return None
                st = path.stat()
                return {
                    "name": path.name,
                    "size_mb": round(st.st_size / 1e6, 2),
                    "modified": st.st_mtime,
                    "url": f"/output/{path.relative_to(Path(out_root)).as_posix()}",
                }
            except OSError:
                return None

        topic = self.get_topic(topic_id)
        # Topic.platforms is already decoded to a list by _row_to_topic.
        platforms = topic.platforms if topic else []

        videos = []
        for p in platforms:
            # The file is named after the topic now, so match on the platform
            # rather than on a fixed name. Old renders kept the old name, so
            # fall back to it.
            matches = sorted(topic_dir.glob(f"*{p}*.mp4"))
            info = probe(matches[0]) if matches else probe(topic_dir / f"final_{p}.mp4")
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

        return {"topic_dir": str(topic_dir), "videos": videos, "scenes": scenes,
                "thumbnail": probe(topic_dir / "thumbnail.jpg")}

    def get_topic_status_counts(self) -> dict:
        """Topic counts per status, for filter chips and bulk-action targeting."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM topics GROUP BY status"
            ).fetchall()
        counts = {r["status"]: r["c"] for r in rows}
        counts["all"] = sum(counts.values())
        return counts

    def get_topic_status_counts(self) -> dict:
        """Topic counts per status, for filter chips and bulk-action targeting."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM topics GROUP BY status"
            ).fetchall()
        counts = {r["status"]: r["c"] for r in rows}
        counts["all"] = sum(counts.values())
        return counts

    # ---------- Queue writes (shared by API approve/retry paths) ----------

    def add_job(self, job_type: str, topic_id: str, payload: dict) -> str:
        """Enqueue one job unless an identical waiting/active one exists."""
        import time as _time
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id FROM job_queue WHERE topic_id = ? AND job_type = ? "
                "AND payload = ? AND status IN ('waiting', 'active')",
                (topic_id, job_type, json.dumps(payload)),
            ).fetchone()
            if row:
                return row["id"]
            job_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO job_queue (id, job_type, topic_id, payload, status, max_attempts)
                   VALUES (?, ?, ?, ?, 'waiting', 3)""",
                (job_id, job_type, topic_id, json.dumps(payload)),
            )
            return job_id

    @staticmethod
    def scene_job_payload(scene: "Scene") -> dict:
        """Translate a DB scene row into the worker's per-scene job payload."""
        return {"scene": {
            "scene_number": scene.scene_number,
            "visual_prompt": scene.prompt,
            "narration": scene.narration_text,
            "manual_style_prompt": scene.manual_style_prompt,
        }}

    def approve_topic(self, topic_id: str) -> int:
        """Release an awaiting-approval topic into image+TTS fan-out. Returns jobs added."""
        topic = self.get_topic(topic_id)
        if not topic or topic.status != "awaiting_approval":
            return 0
        scenes = self.get_scenes(topic_id)
        if not scenes:
            return 0
        n = 0
        for s in scenes:
            payload = self.scene_job_payload(s)
            self.add_job("generate_images", topic_id, payload)
            self.add_job("generate_tts", topic_id, payload)
            n += 2
        self.update_topic_status(topic_id, "generating_images")
        return n

    def retry_stage(self, topic_id: str, stage: str, force: bool = False) -> dict:
        """Requeue one pipeline stage. Returns {'jobs': [...], 'status': ...}.

        By default only scenes missing that asset are requeued. With
        force=True every scene is redone with a fresh random seed offset,
        so a bad-but-present image actually gets replaced instead of kept.
        """
        import random as _random
        topic = self.get_topic(topic_id)
        if not topic:
            return {"jobs": [], "status": None}
        jobs: list = []
        if stage == "script":
            jobs.append(self.add_job("script", topic_id, {
                "niche": topic.niche, "topic": topic.topic_text, "platforms": topic.platforms}))
            self.update_topic_status(topic_id, "queued")
        elif stage in ("images", "tts"):
            job_type = "generate_images" if stage == "images" else "generate_tts"
            key = "image_path" if stage == "images" else "audio_path"
            for s in self.get_scenes(topic_id):
                if not force and getattr(s, key):
                    continue
                payload = self.scene_job_payload(s)
                if force:
                    payload["seed_nonce"] = _random.randrange(1, 1_000_000_000)
                jobs.append(self.add_job(job_type, topic_id, payload))
            if jobs:
                self.update_topic_status(topic_id, "generating_images" if stage == "images" else "generating_tts")
        elif stage == "render":
            scenes = self.get_scenes(topic_id)
            if scenes and all(s.image_path and s.audio_path for s in scenes):
                jobs.append(self.add_job("render_video", topic_id, {}))
                self.update_topic_status(topic_id, "rendering")
            else:
                return {"jobs": [], "status": topic.status, "error": "assets incomplete"}
        else:
            return {"jobs": [], "status": topic.status, "error": f"unknown stage: {stage}"}
        return {"jobs": jobs, "status": self.get_topic(topic_id).status}

    # ---------- Cost ----------

    def get_topic_cost(self, topic_id: str) -> dict:
        """Per-video cost: GPU-time from job durations + Gemini tokens."""
        from src.utils.config import settings
        topic = self.get_topic(topic_id)
        if not topic:
            return {}
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT job_type,
                          SUM(CASE WHEN started_at AND completed_at
                                   THEN completed_at - started_at ELSE 0 END) AS secs,
                          COUNT(*) AS n
                   FROM job_queue WHERE topic_id = ? GROUP BY job_type""",
                (topic_id,),
            ).fetchall()
        stages = {r["job_type"]: {"seconds": round(r["secs"] or 0, 1), "jobs": r["n"]} for r in rows}
        gpu_hours = sum(v["seconds"] for v in stages.values()) / 3600
        gpu_usd = gpu_hours * settings.gpu_usd_per_hour
        llm_usd = (topic.gemini_tokens / 1e6) * settings.gemini_usd_per_mtok
        return {
            "topic_id": topic_id,
            "stages": stages,
            "gemini_tokens": topic.gemini_tokens,
            "gpu_hours": round(gpu_hours, 3),
            "gpu_usd": round(gpu_usd, 4),
            "llm_usd": round(llm_usd, 4),
            "total_usd": round(gpu_usd + llm_usd, 4),
            "stored_usd": topic.cost_usd,
        }

    def set_topic_cost(self, topic_id: str, cost_usd: float):
        with self._conn() as conn:
            conn.execute("UPDATE topics SET cost_usd = ? WHERE id = ?", (cost_usd, topic_id))

    # ---------- Suggestions inbox ----------

    def add_suggestions(self, niche: str, topics: List[str], source: str = "ai") -> dict:
        """File mined ideas in the inbox, skipping what is already there.

        Returns a report -- {"added": n, "duplicates": [...]} -- rather than a
        count, because the caller needs to answer two different questions: how
        many ideas landed, and which subjects were refused. The miner fills a
        batch by asking for more until it has enough, so it excludes the
        refused subjects on the next call instead of being handed them again.
        Each refused entry carries the text so the caller can name it.
        """
        added, duplicates = 0, []
        with self._conn() as conn:
            # What is already in the inbox, so a mined line can be judged
            # against it. Without this the only check is exact text equality,
            # and a reworded version of a line that is already sitting there
            # gets added a second time.
            existing = [
                r["topic_text"] if isinstance(r, sqlite3.Row) else r[0]
                for r in conn.execute(
                    "SELECT topic_text FROM suggestions WHERE niche = ?", (niche,))
            ]
            # Topics already made count as duplicates too. The miner is told
            # about them in its prompt, but a model that rewords an idea it was
            # shown produces a line that is not in the inbox and not in this
            # list either, so it landed in the inbox and became a second reel
            # about the same thing. `_same_topic` already decides what "same"
            # means for the queue; this reuses it for the inbox.
            for row in conn.execute(
                    "SELECT topic_text FROM topics WHERE niche = ? "
                    "AND status != 'deleted' ORDER BY created_at DESC LIMIT 200",
                    (niche,)):
                text = row["topic_text"] if isinstance(row, sqlite3.Row) else row[0]
                if text:
                    existing.append(text)
            for t in topics:
                t = (t or "").strip()
                if not t:
                    continue
                if t in existing:
                    duplicates.append({
                        "topic_text": t,
                        "existing_id": self._find_suggestion_id(conn, niche, t),
                    })
                    continue
                # A paraphrase of an idea already filed. `_same_topic` is the
                # same helper `create_topic` uses, so the inbox and the topic
                # queue cannot disagree about what "already made" means.
                near = next((e for e in existing if _same_topic(e, t)), None)
                if near is not None:
                    duplicates.append({
                        "topic_text": t,
                        "existing_id": self._find_suggestion_id(conn, niche, near),
                    })
                    continue
                conn.execute(
                    "INSERT INTO suggestions (id, niche, topic_text, source, status) "
                    "VALUES (?, ?, ?, ?, 'new')",
                    (str(uuid.uuid4()), niche, t, source))
                existing.append(t)
                added += 1
        return {"added": added, "duplicates": duplicates}

    @staticmethod
    def _find_suggestion_id(conn, niche: str, topic_text: str) -> Optional[str]:
        row = conn.execute(
            "SELECT id FROM suggestions WHERE niche = ? AND topic_text = ?",
            (niche, topic_text)).fetchone()
        if not row:
            return None
        return row["id"] if isinstance(row, sqlite3.Row) else row[0]

    def get_mined_subjects(self, niche: str) -> List[str]:
        """Subjects already made or already suggested for this niche.

        What the idea miner needs before it can be told not to repeat itself.
        Two sources, because each one alone is not enough:

          - suggestions still in the inbox, so pressing "mine ideas" twice
            does not return the same unused batch
          - topics already queued or finished, so an idea that was consumed
            through the topic queue rather than the inbox is not offered again

        Capped, because the prompt is sent to the model and a thousand lines
        of history pushes out the request itself.
        """
        subjects: List[str] = []
        with self._conn() as conn:
            for row in conn.execute(
                    "SELECT topic_text FROM suggestions WHERE niche = ? "
                    "ORDER BY created_at DESC LIMIT 200", (niche,)):
                subjects.append(row["topic_text"] if isinstance(row, sqlite3.Row) else row[0])
            for row in conn.execute(
                    "SELECT topic_text FROM topics WHERE niche = ? "
                    "AND status != 'deleted' ORDER BY created_at DESC LIMIT 200",
                    (niche,)):
                subjects.append(row["topic_text"] if isinstance(row, sqlite3.Row) else row[0])
        # Newest first, and each subject only once.
        seen, out = set(), []
        for s in subjects:
            k = (s or "").strip()
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(k)
        return out

    def get_suggestions(self, niche: Optional[str] = None, status: str = "new") -> List[dict]:
        with self._conn() as conn:
            q = "SELECT * FROM suggestions WHERE 1=1"
            params: list = []
            if status:
                q += " AND status = ?"
                params.append(status)
            if niche:
                q += " AND niche = ?"
                params.append(niche)
            q += " ORDER BY created_at DESC LIMIT 100"
            return [dict(r) for r in conn.execute(q, params).fetchall()]

    def use_suggestion(self, suggestion_id: str, **topic_kwargs) -> Optional[str]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM suggestions WHERE id = ?", (suggestion_id,)).fetchone()
            if not row or row["status"] != "new":
                return None
        topic_id = self.create_topic(row["niche"], row["topic_text"],
                                     topic_kwargs.get("platforms", ["tiktok", "youtube_shorts", "instagram_reels"]),
                                     topic_kwargs.get("caption_position", "bottom"),
                                     topic_kwargs.get("voice"),
                                     topic_kwargs.get("require_approval", False),
                                     quality=topic_kwargs.get("quality", "balanced"),
                                     caption_mode=topic_kwargs.get("caption_mode", "karaoke"),
                                     writing_model=topic_kwargs.get("writing_model", "auto"),
                                     # Dropping this here is what made a chosen
                                     # engine silently become the default one.
                                     rendering_engine=topic_kwargs.get("rendering_engine"))
        with self._conn() as conn:
            conn.execute("UPDATE suggestions SET status = 'used', used_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (suggestion_id,))
        return topic_id

    def dismiss_suggestion(self, suggestion_id: str):
        with self._conn() as conn:
            conn.execute("UPDATE suggestions SET status = 'dismissed' WHERE id = ?", (suggestion_id,))

    def pop_suggestion(self, niche: str) -> Optional[dict]:
        """Oldest new suggestion for autopilot (marks it used on topic creation)."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM suggestions WHERE niche = ? AND status = 'new' "
                "ORDER BY created_at ASC LIMIT 1", (niche,)).fetchone()
            return dict(row) if row else None

    # ---------- Autopilot schedules ----------

    def create_schedule(self, data: dict) -> str:
        sid = str(uuid.uuid4())
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO schedules (id, niche, platforms, caption_position, voice,
                                          require_approval, run_at, videos_per_day, active)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (sid, data["niche"], json.dumps(data.get("platforms", ["tiktok"])),
                 data.get("caption_position", "middle"), data.get("voice"),
                 1 if data.get("require_approval") else 0,
                 data.get("run_at", "09:00"), data.get("videos_per_day", 1),
                 1 if data.get("active", True) else 0))
        return sid

    def get_schedules(self, active_only: bool = False) -> List[dict]:
        with self._conn() as conn:
            q = "SELECT * FROM schedules"
            if active_only:
                q += " WHERE active = 1"
            q += " ORDER BY run_at"
            rows = conn.execute(q).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["platforms"] = json.loads(d["platforms"])
            d["require_approval"] = bool(d["require_approval"])
            d["active"] = bool(d["active"])
            out.append(d)
        return out

    def update_schedule(self, sid: str, data: dict) -> bool:
        fields, params = [], []
        for key in ("niche", "caption_position", "voice", "run_at"):
            if key in data and data[key] is not None:
                fields.append(f"{key} = ?")
                params.append(data[key])
        if "platforms" in data:
            fields.append("platforms = ?")
            params.append(json.dumps(data["platforms"]))
        for key in ("require_approval", "active"):
            if key in data:
                fields.append(f"{key} = ?")
                params.append(1 if data[key] else 0)
        if "videos_per_day" in data:
            fields.append("videos_per_day = ?")
            params.append(data["videos_per_day"])
        if not fields:
            return False
        params.append(sid)
        with self._conn() as conn:
            cur = conn.execute(f"UPDATE schedules SET {', '.join(fields)} WHERE id = ?", params)
            return cur.rowcount > 0

    def delete_schedule(self, sid: str):
        with self._conn() as conn:
            conn.execute("DELETE FROM schedules WHERE id = ?", (sid,))

    def mark_schedule_run(self, sid: str, date_str: str):
        with self._conn() as conn:
            conn.execute("UPDATE schedules SET last_run_date = ? WHERE id = ?", (date_str, sid))

    # ---------- Gemini quota guard ----------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM kv_settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    # Session defaults, set once from the one-click launcher so a whole batch
    # of topics can be produced without touching the UI. A topic's own pinned
    # value always wins; these only fill in the "auto" case.
    DEFAULT_WRITING_MODEL = "default_writing_model"
    DEFAULT_QUALITY = "default_quality"
    DEFAULT_CAPTION_MODE = "default_caption_mode"
    DEFAULT_RENDERING_ENGINE = "default_rendering_engine"

    def get_session_default(self, key: str) -> Optional[str]:
        """The launcher-set default for a topic field, or None.

        Stored as JSON so "unset" and "set to empty" stay distinguishable:
        clearing the default writes "null", which reads back as None.
        """
        raw = self.get_setting(key)
        if raw is None:
            return None
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return raw or None
        return value or None

    def set_session_default(self, key: str, value: Optional[str]):
        # Plain value, not JSON-encoded: the settings API serves this kv raw
        # to the frontend, which exact-matches option values, so a quoted
        # value ("comfyui_remotion") would read fine in Python and still
        # show nothing selected in the UI. Read keeps the fallback that
        # accepts both shapes.
        self.set_setting(key, "" if value is None else str(value))

    def resolve_default_writing_model(self, pinned: Optional[str]) -> str:
        """The writing model a new topic should use.

        A topic pinned to something other than "auto" keeps it. Otherwise the
        launcher's choice applies, and with no choice set the chain picks its
        own order.
        """
        if pinned and pinned != "auto":
            return pinned
        return self.get_session_default(self.DEFAULT_WRITING_MODEL) or "auto"

    def set_setting(self, key: str, value: str):
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO kv_settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
                (key, str(value)))

    def _quota_limit(self) -> int:
        from src.utils.config import settings
        try:
            return int(self.get_setting("gemini_daily_request_limit",
                                        str(settings.gemini_daily_request_limit)))
        except (TypeError, ValueError):
            return settings.gemini_daily_request_limit

    def _quota_row(self, conn, today: str):
        row = conn.execute("SELECT * FROM daily_llm WHERE date = ?", (today,)).fetchone()
        if not row:
            conn.execute("INSERT INTO daily_llm (date) VALUES (?)", (today,))
            row = conn.execute("SELECT * FROM daily_llm WHERE date = ?", (today,)).fetchone()
        return row

    def is_gemini_enabled(self) -> bool:
        """False when today's quota is exhausted or a 429 disabled it (resets daily)."""
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            row = self._quota_row(conn, today)
            if row["gemini_disabled"]:
                return False
            return (row["gemini_requests"] or 0) < self._quota_limit()

    def record_gemini_use(self, tokens: int = 0):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                "UPDATE daily_llm SET gemini_requests = gemini_requests + 1, "
                "gemini_tokens = gemini_tokens + ? WHERE date = ?",
                (tokens, today))

    def disable_gemini_today(self, reason: str):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                "UPDATE daily_llm SET gemini_disabled = 1, disabled_reason = ? WHERE date = ?",
                (reason[:200], today))

    def get_llm_quota(self) -> dict:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            row = self._quota_row(conn, today)
            keys = set(row.keys())
            disabled = bool(row["gemini_disabled"])
            limit = self._quota_limit()
            enabled = (not disabled
                       and (row["gemini_requests"] or 0) < limit)
            kilo_disabled = bool(row["kilo_disabled"]) if "kilo_disabled" in keys else False
            return {
                "date": today,
                "gemini_requests": row["gemini_requests"] or 0,
                "gemini_tokens": row["gemini_tokens"] or 0,
                "daily_limit": limit,
                "gemini_enabled": enabled,
                "disabled_reason": row["disabled_reason"],
                "fallback": "ollama (llama3.1:8b)",
                "kilo": {
                    "requests": row["kilo_requests"] or 0 if "kilo_requests" in keys else 0,
                    "tokens": row["kilo_tokens"] or 0 if "kilo_tokens" in keys else 0,
                    "enabled": not kilo_disabled,
                    "disabled_reason": row["kilo_disabled_reason"] if "kilo_disabled_reason" in keys else None,
                },
                "groq": self.link_block(row, keys, "groq"),
            }

    def is_kilo_enabled(self) -> bool:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            row = self._quota_row(conn, today)
            if "kilo_disabled" not in set(row.keys()):
                return True
            return not bool(row["kilo_disabled"])

    def record_kilo_use(self, tokens: int = 0):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                "UPDATE daily_llm SET kilo_requests = kilo_requests + 1, "
                "kilo_tokens = kilo_tokens + ? WHERE date = ?",
                (tokens, today))

    def disable_kilo_today(self, reason: str):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                "UPDATE daily_llm SET kilo_disabled = 1, kilo_disabled_reason = ? WHERE date = ?",
                (reason[:200], today))

    def set_groq_enabled_today(self, enabled: bool):
        self.set_link_enabled_today("groq", enabled)

    def set_kilo_enabled_today(self, enabled: bool):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                "UPDATE daily_llm SET kilo_disabled = ?, kilo_disabled_reason = ? WHERE date = ?",
                (0 if enabled else 1, None if enabled else "disabled manually from dashboard", today))

    # ---------- Generic per-link usage guard (groq etc.) ----------

    def _link_cols(self, conn, prefix: str) -> set:
        try:
            return {r[1] for r in conn.execute("PRAGMA table_info(daily_llm)").fetchall()}
        except Exception:
            return set()

    def is_link_enabled(self, prefix: str) -> bool:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            row = self._quota_row(conn, today)
            keys = set(row.keys())
            if f"{prefix}_disabled" not in keys:
                return True
            return not bool(row[f"{prefix}_disabled"])

    def record_link_use(self, prefix: str, tokens: int = 0):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                f"UPDATE daily_llm SET {prefix}_requests = {prefix}_requests + 1, "
                f"{prefix}_tokens = {prefix}_tokens + ? WHERE date = ?",
                (tokens, today))

    def disable_link_today(self, prefix: str, reason: str):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                f"UPDATE daily_llm SET {prefix}_disabled = 1, {prefix}_disabled_reason = ? WHERE date = ?",
                (reason[:200], today))

    def set_link_enabled_today(self, prefix: str, enabled: bool):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                f"UPDATE daily_llm SET {prefix}_disabled = ?, {prefix}_disabled_reason = ? WHERE date = ?",
                (0 if enabled else 1, None if enabled else "disabled manually from dashboard", today))

    def link_block(self, row, keys: set, prefix: str) -> dict:
        return {
            "requests": row[f"{prefix}_requests"] or 0 if f"{prefix}_requests" in keys else 0,
            "tokens": row[f"{prefix}_tokens"] or 0 if f"{prefix}_tokens" in keys else 0,
            "enabled": not bool(row[f"{prefix}_disabled"]) if f"{prefix}_disabled" in keys else True,
            "disabled_reason": row[f"{prefix}_disabled_reason"] if f"{prefix}_disabled_reason" in keys else None,
        }

    def is_groq_enabled(self) -> bool:
        return self.is_link_enabled("groq")

    def record_groq_use(self, tokens: int = 0):
        self.record_link_use("groq", tokens)

    def disable_groq_today(self, reason: str):
        self.disable_link_today("groq", reason)

    def set_groq_enabled_today(self, enabled: bool):
        self.set_link_enabled_today("groq", enabled)

    def set_gemini_enabled_today(self, enabled: bool):
        """Manual override from the dashboard (clears/sets today's disabled flag)."""
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            self._quota_row(conn, today)
            conn.execute(
                "UPDATE daily_llm SET gemini_disabled = ?, disabled_reason = ? WHERE date = ?",
                (0 if enabled else 1, None if enabled else "disabled manually from dashboard", today))

    def reset_llm_quota_today(self):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO daily_llm (date) VALUES (?) "
                "ON CONFLICT(date) DO UPDATE SET gemini_requests = 0, gemini_tokens = 0, "
                "gemini_disabled = 0, disabled_reason = NULL, "
                "kilo_requests = 0, kilo_tokens = 0, "
                "kilo_disabled = 0, kilo_disabled_reason = NULL, "
                "groq_requests = 0, groq_tokens = 0, "
                "groq_disabled = 0, groq_disabled_reason = NULL",
                (today,))

    # ---------- Publishing: channels & publications ----------

    SUPPORTED_PLATFORMS = ("youtube", "tiktok", "facebook", "instagram")

    def upsert_channel(self, platform: str, label: str, account_id: Optional[str] = None,
                       access_token: Optional[str] = None, refresh_token: Optional[str] = None,
                       expires_at: Optional[float] = None, scopes: Optional[List[str]] = None) -> str:
        from src.utils.tokens import encrypt_token
        with self._conn() as conn:
            row = conn.execute("SELECT id FROM channels WHERE platform = ? AND label = ?",
                               (platform, label)).fetchone()
            if row:
                cid = row["id"]
                conn.execute(
                    """UPDATE channels SET account_id = COALESCE(?, account_id),
                       access_token = COALESCE(?, access_token),
                       refresh_token = COALESCE(?, refresh_token),
                       expires_at = COALESCE(?, expires_at),
                       scopes = COALESCE(?, scopes),
                       last_error = NULL, updated_at = CURRENT_TIMESTAMP
                       WHERE id = ?""",
                    (account_id,
                     encrypt_token(access_token) if access_token else None,
                     encrypt_token(refresh_token) if refresh_token else None,
                     expires_at,
                     json.dumps(scopes) if scopes is not None else None,
                     cid))
                return cid
            cid = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO channels (id, platform, label, account_id, access_token,
                                         refresh_token, expires_at, scopes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (cid, platform, label, account_id,
                 encrypt_token(access_token), encrypt_token(refresh_token),
                 expires_at, json.dumps(scopes or [])))
            return cid

    def get_channels(self, platform: Optional[str] = None, active_only: bool = False) -> List[dict]:
        with self._conn() as conn:
            q = "SELECT id, platform, label, account_id, scopes, active, last_error, expires_at, created_at FROM channels WHERE 1=1"
            params: list = []
            if platform:
                q += " AND platform = ?"
                params.append(platform)
            if active_only:
                q += " AND active = 1"
            q += " ORDER BY platform, label"
            out = []
            for r in conn.execute(q, params).fetchall():
                d = dict(r)
                d["scopes"] = json.loads(d["scopes"] or "[]")
                d["active"] = bool(d["active"])
                d["connected"] = d["account_id"] is not None
                out.append(d)
            return out

    def get_channel_tokens(self, channel_id: str) -> Optional[dict]:
        """Full row incl. DECRYPTED tokens. Never expose via list endpoints."""
        from src.utils.tokens import decrypt_token
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM channels WHERE id = ?", (channel_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["access_token"] = decrypt_token(d["access_token"])
            d["refresh_token"] = decrypt_token(d["refresh_token"])
            d["scopes"] = json.loads(d["scopes"] or "[]")
            return d

    def set_channel_active(self, channel_id: str, active: bool) -> bool:
        with self._conn() as conn:
            cur = conn.execute("UPDATE channels SET active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                               (1 if active else 0, channel_id))
            return cur.rowcount > 0

    def set_channel_error(self, channel_id: str, error: Optional[str]):
        with self._conn() as conn:
            conn.execute("UPDATE channels SET last_error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (error[:500] if error else None, channel_id))

    def set_channel_access_token(self, channel_id: str, access_token: str,
                                 expires_at: Optional[float]) -> None:
        """Persist a refreshed access token by id.

        Refreshing used to go through `upsert_channel(platform, label)`, which
        keys on the label: a renamed channel, or a label the caller guessed
        wrong, would quietly create a second row instead of updating this one.
        """
        from src.utils.tokens import encrypt_token
        with self._conn() as conn:
            conn.execute(
                "UPDATE channels SET access_token = ?, expires_at = ?, "
                "last_error = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (encrypt_token(access_token), expires_at, channel_id))

    def failed_publications_for_channel(self, channel_id: str,
                                        limit: int = 10) -> List[dict]:
        """Uploads this channel never got out, one per video.

        `remote_id IS NULL` is what makes a re-upload safe: a post that got as
        far as an id was published, and re-queueing it would duplicate the
        video. Rows still marked 'uploading' are included because a dead token
        leaves them stuck there forever, but rows with a live publish job are
        skipped so an in-flight upload is not queued twice. Duplicate records
        for the same video (a retry that failed again) collapse to the newest.
        """
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT id, topic_id, platform FROM publications
                   WHERE channel_id = ? AND status IN ('failed', 'uploading')
                     AND remote_id IS NULL
                     AND NOT EXISTS (
                       SELECT 1 FROM job_queue j
                       WHERE j.topic_id = publications.topic_id
                         AND j.job_type = 'publish'
                         AND j.status IN ('waiting', 'active'))
                   ORDER BY created_at DESC""",
                (channel_id,)).fetchall()
        out: List[dict] = []
        seen = set()
        for row in rows:
            key = (row["topic_id"], row["platform"])
            if key in seen:
                continue  # same video, older failed row: one upload is enough
            seen.add(key)
            out.append(dict(row))
            if len(out) >= limit:
                break
        return out

    def delete_channel(self, channel_id: str):
        with self._conn() as conn:
            conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))

    def record_publication(self, topic_id: str, platform: str, channel_id: Optional[str]) -> str:
        with self._conn() as conn:
            pid = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO publications (id, topic_id, platform, channel_id, status) "
                "VALUES (?, ?, ?, ?, 'queued')",
                (pid, topic_id, platform, channel_id))
            return pid

    def update_publication(self, pub_id: str, status: str, remote_id: Optional[str] = None,
                           remote_url: Optional[str] = None, error: Optional[str] = None):
        with self._conn() as conn:
            conn.execute(
                """UPDATE publications SET status = ?, remote_id = COALESCE(?, remote_id),
                   remote_url = COALESCE(?, remote_url), error = ?,
                   completed_at = CASE WHEN ? IN ('posted','failed') THEN CURRENT_TIMESTAMP ELSE completed_at END
                   WHERE id = ?""",
                (status, remote_id, remote_url, error[:1000] if error else None, status, pub_id))

    def get_publications(self, topic_id: str) -> List[dict]:
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM publications WHERE topic_id = ? ORDER BY created_at", (topic_id,)).fetchall()]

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
            caption_position=row["caption_position"] if "caption_position" in keys and row["caption_position"] else "bottom",
            voice=row["voice"] if "voice" in keys else None,
            require_approval=bool(row["require_approval"]) if "require_approval" in keys and row["require_approval"] else False,
            reference_images=json.loads(row["reference_images"]) if "reference_images" in keys and row["reference_images"] else [],
            cost_usd=row["cost_usd"] if "cost_usd" in keys and row["cost_usd"] else 0.0,
            quality=(row["quality"] if "quality" in keys and row["quality"] else "balanced"),
            caption_mode=(row["caption_mode"] if "caption_mode" in keys and row["caption_mode"] else "karaoke"),
            script_model=row["script_model"] if "script_model" in keys else None,
            writing_model=_resolve_writing_model(row, keys),
            uploaded_at=row["uploaded_at"] if "uploaded_at" in keys else None,
            rendering_engine=row["rendering_engine"] if "rendering_engine" in keys and row["rendering_engine"] else "comfyui",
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
            word_timestamps=json.loads(row["word_timestamps"]) if row["word_timestamps"] else [],
            visual_spec=(json.loads(row["visual_spec"])
                         if "visual_spec" in keys and row["visual_spec"] else None)
        )