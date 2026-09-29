import asyncio
import json
import os
import random
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Optional, List
import logging

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent.parent / ".env")
except ImportError:
    pass

from src.llm.client import LLMManager
from src.llm.models import (
    MAX_LINE_WORDS,
    MIN_LINE_WORDS,
    MIN_SCENES,
    MIN_SCRIPT_SENTENCE,
    MIN_SCRIPT_WORDS,
    MIN_USEFUL_PROMPT,
    PROMPT_QUALITY_TAIL,
    ProductionPackage,
    Scene,
    _coerce_int,
    _text as _clean_text,
    content_words,
    dedupe_sentences,
    is_placeholder,
    merge_scenes,
    normalize_package,
    scene_gap,
    script_word_count,
    visual_is_echo,
    visual_is_unrelated,
    word_count,
)
from src.image_gen.comfy_client import ComfyClient
from src.image_gen.profiles import resolve_profile
from src.tts.service import TTSService
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput
from src.db.repository import TopicRepository
from src.db.sqlite_util import connect as sqlite_connect
from src.style_bible.loader import (
    load_style_bible, build_style_summary, visual_directives,
)
from src.queue.tasks import JobType, NEXT_JOB
from src.utils.config import settings
from src.utils.cancellation import JobCancelled

logger = logging.getLogger(__name__)

# UI labels ("top"/"middle"/"bottom"/"mixed") -> renderer positions
CAPTION_OVERRIDE = {"top": "upper_third", "middle": "center", "bottom": "lower_third"}


def _duplicate_scenes(scenes, threshold: float = 0.8) -> list:
    """Scenes whose image prompt repeats an earlier one: (number, earlier_number).

    Small models often reuse one motif for two lines, which shows up on screen
    as the same artwork twice in a row.
    """
    seen = []
    duplicates = []
    for scene in scenes:
        if scene.needs_visual or not scene.visual_prompt:
            continue
        words = content_words(_base_visual(scene.visual_prompt))
        if not words:
            continue
        for earlier_number, earlier_words in seen:
            overlap = len(words & earlier_words) / len(words | earlier_words)
            if overlap >= threshold:
                duplicates.append((scene.scene_number, earlier_number))
                break
        else:
            seen.append((scene.scene_number, words))
    return duplicates


def _duplicate_narrations(scenes, threshold: float = 0.7) -> list:
    """Scenes whose spoken line repeats an earlier one: (number, earlier_number).

    The voice then says the same sentence twice, which reads as a mistake.
    Compared on stemmed content words with the overlap coefficient (shared /
    smaller), so a later line that merely restates an earlier one counts even
    when the earlier line is longer.
    """
    seen = []
    duplicates = []
    for scene in scenes:
        if scene.needs_narration or not scene.narration:
            continue
        words = content_words(scene.narration)
        if len(words) < 3:
            continue
        for earlier_number, earlier_words in seen:
            smaller, larger = (
                (words, earlier_words)
                if len(words) <= len(earlier_words)
                else (earlier_words, words)
            )
            if smaller and len(smaller & larger) / len(smaller) >= threshold:
                duplicates.append((scene.scene_number, earlier_number))
                break
        else:
            seen.append((scene.scene_number, words))
    return duplicates


def _base_visual(visual_prompt: str) -> str:
    """Picture prompt without our own 'depicting:' anchor tail.

    Anchors are appended after failed repairs, so comparing raw prompts
    dilutes real repeats: the same heart with three different tails looks
    like three pictures to Jaccard, but renders as one.
    """
    return re.sub(r",?\s*depicting:.*$", "", visual_prompt or "", flags=re.IGNORECASE).strip()


def _visual_repeats(visual_prompt: str, earlier_visuals: list, threshold: float = 0.8) -> bool:
    """True when a picture prompt is essentially one already used."""
    words = content_words(_base_visual(visual_prompt))
    if not words:
        return False
    for earlier in earlier_visuals:
        earlier_words = content_words(_base_visual(earlier))
        if not earlier_words:
            continue
        if len(words & earlier_words) / len(words | earlier_words) >= threshold:
            return True
    return False


def _anchored_visual(narration: str, style=None, topic_text: str = "") -> str:
    """Last-resort picture prompt, built from the line's own subject words.

    This used to return a fixed sentence, "…illustrating this spoken line: X",
    which was the reason half the renders came out unrelated: every scene got
    the same wrapper, and a wrapper is not a picture. What is written here is
    assembled from the concrete nouns the line is about, so even the fallback
    is about the topic -- and it is logged, so a topic that needed it is
    visible instead of silently shipping placeholder art.
    """
    from src.style_bible.loader import visual_directives
    if not isinstance(style, dict):
        style = None
    medium = (visual_directives(style)["medium"]
              if style else "object-based surreal fine-art scene")
    _medium, _figures = _visual_terms(style)
    from src.llm.models import distinctive_words, _stem
    keys = distinctive_words(narration, 6) or distinctive_words(topic_text, 4)
    # distinctiveness works on stems, but a prompt needs the real word: the
    # stem of "invoice" is "invoic", which is not a thing anyone can picture.
    nouns = [
        w for w in re.findall(r"[a-z][a-z'-]+", (narration or topic_text).lower())
        if _stem(w) in keys
    ][:6]
    subject = ", ".join(nouns) if nouns else "abstract sculptural forms"
    logger.warning(
        "FALLBACK visual prompt: no model returned a usable picture prompt, "
        "assembled from the line's subject words (%s)", subject)
    return (
        f"{medium[0].upper() + medium[1:]}, {subject} as the single central "
        f"object, one material and one light, negative space around it"
        f"{PROMPT_QUALITY_TAIL}"
    )[:900]


def _visual_terms(style) -> tuple:
    """(medium phrase, figure rule) for visual-writing requests, per style."""
    from src.style_bible.loader import visual_directives
    if not style:
        return ("object-based surreal fine-art scene",
                "No people, no faces, no letters or text in the image")
    d = visual_directives(style)
    if "cartoon" in d["medium"]:
        return ("cinematic educational vector cartoon scene",
                "Simplified cartoon figures allowed, never photorealistic "
                "people, no readable text or letters in the image")
    return ("object-based surreal fine-art scene",
            "No people, no faces, no letters or text in the image")


class SQLiteQueue:
    """Simple SQLite-based job queue"""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_queue_table()
    
    def _init_queue_table(self):
        with sqlite_connect(self.db_path) as conn:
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
            # Migrate databases created before cancellation existed.
            cols = {r[1] for r in conn.execute("PRAGMA table_info(job_queue)")}
            if "cancel_requested" not in cols:
                conn.execute(
                    "ALTER TABLE job_queue ADD COLUMN cancel_requested INTEGER DEFAULT 0"
                )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_job_queue_status ON job_queue(status)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_job_queue_topic ON job_queue(topic_id)"
            )

    def add_job(self, job_type: str, topic_id: str, payload: dict, priority: int = 0) -> str:
        job_id = str(uuid.uuid4())
        with sqlite_connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO job_queue (id, job_type, topic_id, payload, status, max_attempts)
                VALUES (?, ?, ?, ?, 'waiting', 3)
            """, (job_id, job_type, topic_id, json.dumps(payload)))
        return job_id

    def is_cancelled(self, job_id: str) -> bool:
        with sqlite_connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT cancel_requested FROM job_queue WHERE id = ?", (job_id,)
            ).fetchone()
            return bool(row and row[0])

    def topic_cancelled(self, topic_id: str) -> bool:
        """True if any *outstanding* job for this topic is flagged to cancel.

        Only waiting/active rows count. Including finished ones would make a
        topic permanently poisoned: a single past cancel would silently
        cancel every job the topic ever runs again.
        """
        with sqlite_connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT 1 FROM job_queue WHERE topic_id = ? AND cancel_requested = 1 "
                "AND status IN ('waiting', 'active') LIMIT 1",
                (topic_id,),
            ).fetchone()
            return row is not None

    def mark_cancelled(self, job_id: str) -> None:
        with sqlite_connect(self.db_path) as conn:
            conn.execute(
                """
                UPDATE job_queue
                SET status='cancelled', completed_at=strftime('%s','now')
                WHERE id = ?
                """,
                (job_id,),
            )

    def reclaim_orphaned_jobs(self, min_age: int = 120) -> list:
        """Requeue 'active' jobs that no live worker is actually running.

        Mirrors TopicRepository.reclaim_orphaned_jobs but reads the heartbeat
        table directly, so the worker does not need a repository instance here.
        Decrementing attempts stops one crash from burning all retries.
        """
        import time as _t
        now = _t.time()
        with sqlite_connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            try:
                beats = conn.execute(
                    "SELECT current_job, last_seen FROM worker_heartbeats"
                ).fetchall()
            except sqlite3.OperationalError:
                return []
            claimed = set()
            for b in beats:
                if (now - b["last_seen"]) <= 60 and b["current_job"] and ":" in b["current_job"]:
                    jt, _, tid = b["current_job"].partition(":")
                    claimed.add((jt, tid))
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

    def get_next_job(self, worker_id: str) -> Optional[dict]:
        with sqlite_connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Atomic claim: update status and return job.
            # Jobs flagged for cancellation are never handed out.
            row = conn.execute("""
                UPDATE job_queue 
                SET status = 'active', started_at = strftime('%s', 'now'), attempts = attempts + 1
                WHERE id = (
                    SELECT id FROM job_queue 
                    WHERE status = 'waiting' AND COALESCE(cancel_requested, 0) = 0
                    ORDER BY created_at ASC 
                    LIMIT 1
                )
                RETURNING *
            """).fetchone()
            if row:
                return dict(row)
        return None
    
    def complete_job(self, job_id: str):
        with sqlite_connect(self.db_path) as conn:
            conn.execute("""
                UPDATE job_queue SET status = 'completed', completed_at = strftime('%s', 'now')
                WHERE id = ?
            """, (job_id,))
    
    def fail_job(self, job_id: str, error: str):
        with sqlite_connect(self.db_path) as conn:
            conn.execute("""
                UPDATE job_queue SET status = 'failed', completed_at = strftime('%s', 'now'), error = ?
                WHERE id = ?
            """, (error, job_id))
    
    def requeue_job(self, job_id: str):
        with sqlite_connect(self.db_path) as conn:
            conn.execute("""
                UPDATE job_queue SET status = 'waiting', started_at = NULL
                WHERE id = ?
            """, (job_id,))


class PipelineWorker:
    def __init__(self, worker_id: str):
        self.worker_id = worker_id
        self.db_path = settings.db_path
        # Set for the duration of a job so _report() can publish progress
        # against that job's row; None the rest of the time.
        self._progress = None
        self.queue = SQLiteQueue(self.db_path)
        self.llm = LLMManager(
            primary=None,
            fallback=None
        )
        self.comfy = ComfyClient(settings.comfyui_url)
        self.tts = TTSService()
        self.repo = TopicRepository(self.db_path)
        self.llm.quota_store = self.repo  # daily Gemini quota guard -> Ollama
        self.output_dir = Path(settings.output_dir)
        self.music_dir = Path(settings.music_dir)

    async def start(self):
        # LLM chain, best first: free gateway models, Gemini, Groq, and local
        # Ollama as the offline floor that always works.
        from src.llm.client import GeminiClient, GroqClient, KiloClient, OllamaClient
        chain = []
        if settings.kilo_api_key and settings.kilo_model:
            chain.append(KiloClient(settings.kilo_api_key, model=settings.kilo_model))
            logger.info(f"LLM chain link {len(chain)}: Kilo ({settings.kilo_model})")
        gemini_key = settings.gemini_api_key
        if gemini_key:
            chain.append(GeminiClient(gemini_key, model=settings.gemini_model))
            logger.info(f"LLM chain link {len(chain)}: Gemini ({settings.gemini_model})")
        else:
            logger.warning("GEMINI_API_KEY not set; skipping Gemini link")
        groq_key = settings.groq_api_key or os.getenv("GROQ_API_KEY", "")
        if groq_key:
            chain.append(GroqClient(groq_key, model=settings.groq_model,
                                    base_url=settings.groq_base_url,
                                    timeout=settings.groq_timeout))
            logger.info(f"LLM chain link {len(chain)}: Groq ({settings.groq_model})")
        else:
            logger.warning("GROQ_API_KEY not set; skipping Groq link")
        chain.append(OllamaClient(settings.ollama_url))
        logger.info(f"LLM chain link {len(chain)}: Ollama (offline fallback)")
        self.llm.links = chain
        self.llm.primary, self.llm.fallback, self.llm.tertiary = (
            chain[0], chain[1] if len(chain) > 1 else None,
            chain[2] if len(chain) > 2 else None,
        )
        # Publish the chain so the UI can offer a model picker with the models
        # this worker can actually serve, not the ones a key might exist for.
        try:
            self.repo.set_setting("llm_models",
                                  json.dumps(self.llm.describe_links()))
        except Exception as e:
            logger.warning(f"could not publish the model list: {e}")
        
        logger.info(f"Worker {self.worker_id} started")

        # Heartbeat so the dashboard can report worker liveness truthfully.
        async def _heartbeat():
            while True:
                try:
                    cur = getattr(self, "_current_job", None)
                    self.repo.record_worker_heartbeat(self.worker_id, cur)
                except Exception as e:
                    logger.debug(f"heartbeat error: {e}")
                await asyncio.sleep(15)

        asyncio.create_task(_heartbeat())

        # Main loop (never exits on transient errors; PM2 restarts only on crash)
        last_reclaim = 0.0
        while True:
            try:
                # Self-heal: a worker killed mid-job leaves its row in 'active'
                # forever, and get_next_job only selects 'waiting', so the whole
                # queue stalls. Reclaim anything no live worker is running.
                now = time.time()
                if now - last_reclaim > 30:
                    last_reclaim = now
                    try:
                        stale = self.queue.reclaim_orphaned_jobs()
                        if stale:
                            logger.warning(
                                f"Reclaimed {len(stale)} orphaned job(s) from a dead worker: "
                                f"{[s[:8] for s in stale]}"
                            )
                    except Exception as e:
                        logger.debug(f"reclaim check failed: {e}")

                job = self.queue.get_next_job(self.worker_id)
                if job:
                    self._current_job = f"{job['job_type']}:{job['topic_id'][:8]}"
                    try:
                        await self.process_job(job)
                    finally:
                        self._current_job = None
                else:
                    await asyncio.sleep(2)  # Poll interval
            except KeyboardInterrupt:
                logger.info(f"Worker {self.worker_id} stopping")
                break
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Worker loop error (continuing in 5s): {e}")
                await asyncio.sleep(5)

    async def process_job(self, job: dict):
        job_id = job["id"]
        topic_id = job["topic_id"]
        job_type = JobType(job["job_type"])
        payload = json.loads(job["payload"])

        logger.info(f"Worker {self.worker_id} processing {job_type.value} for topic {topic_id}")

        # A cancel can land between claiming and starting.
        if self.queue.is_cancelled(job_id) or self.queue.topic_cancelled(topic_id):
            logger.info(f"Job {job_id} cancelled before start")
            self.queue.mark_cancelled(job_id)
            self._mark_topic_cancelled(topic_id)
            return

        # Update topic worker
        with sqlite_connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET worker_id = ? WHERE id = ?", (self.worker_id, topic_id))
        
        try:
            if job_type == JobType.SCRIPT:
                self._progress = lambda done, total, step, note: self.repo.set_job_progress(
                    job_id, done, total, step, note
                )
                await self._do_script(topic_id, payload)
                self._progress = None
            elif job_type == JobType.GENERATE_IMAGES:
                await self._do_images(topic_id, payload)
            elif job_type == JobType.GENERATE_TTS:
                await self._do_tts(topic_id, payload)
            elif job_type == JobType.RENDER_VIDEO:
                await self._do_render(topic_id, payload)
            elif job_type == JobType.PUBLISH:
                await self._do_publish(topic_id, payload)
            self._progress = None

            # Cancellation requested while we were working: discard the result
            # rather than completing, so a cancelled topic stops advancing.
            if self.queue.is_cancelled(job_id) or self.queue.topic_cancelled(topic_id):
                logger.info(f"Job {job_id} cancelled during execution")
                self.queue.mark_cancelled(job_id)
                self._mark_topic_cancelled(topic_id)
                return

            self.queue.complete_job(job_id)
            self._enqueue_next(topic_id, job_type, payload)
            
        except JobCancelled as e:
            # Cooperative cancel observed mid-flight (e.g. ComfyUI interrupted).
            # Not a failure: don't retry, don't mark the topic failed.
            logger.info(f"Job {job_id} cancelled: {e}")
            self.queue.mark_cancelled(job_id)
            self._mark_topic_cancelled(topic_id)

        except Exception as e:
            logger.error(f"Job {job_id} failed: {e}")
            self.queue.fail_job(job_id, str(e))
            # Only fail the topic if no jobs are left to process for it;
            # otherwise a single scene failure would kill an active pipeline.
            with sqlite_connect(self.db_path) as conn:
                remaining = conn.execute(
                    "SELECT COUNT(*) FROM job_queue WHERE topic_id = ? "
                    "AND status IN ('waiting', 'active')",
                    (topic_id,)).fetchone()[0]
                if remaining == 0:
                    conn.execute("UPDATE topics SET status = 'failed', error_message = ?, completed_at = CURRENT_TIMESTAMP WHERE id = ?", (str(e), topic_id))
            # Don't re-raise: job failure must not kill the worker process
            # (PM2 would restart it and the next job would fail the same way).

    def _cancel_requested(self, topic_id: str) -> bool:
        """True once any job for this topic has been flagged for cancellation."""
        return self.queue.topic_cancelled(topic_id)

    def _report(self, done: int, total: int, step: str, note: str = ""):
        """Publish progress for the job in flight, if it can report any.

        The script stage is several model calls behind one "active" status,
        so without this it sits on "processing script" for minutes and looks
        hung. Best effort: progress must never be the thing that fails a job.
        """
        reporter = getattr(self, "_progress", None)
        if not reporter:
            return
        try:
            reporter(done, total, step, note)
        except Exception as e:  # progress is observability, not a dependency
            logger.debug(f"progress report failed: {e}")
        logger.info(f"  [{step}] {done}/{total} {note}".rstrip())

    def _mark_topic_cancelled(self, topic_id: str) -> None:
        """Cancel the topic and every job still outstanding for it."""
        with sqlite_connect(self.db_path) as conn:
            conn.execute(
                """
                UPDATE job_queue
                SET status = 'cancelled', completed_at = strftime('%s','now')
                WHERE topic_id = ? AND status IN ('waiting', 'active')
                """,
                (topic_id,),
            )
            conn.execute(
                "UPDATE topics SET status='cancelled', updated_at=CURRENT_TIMESTAMP, completed_at=CURRENT_TIMESTAMP "
                "WHERE id = ? AND status NOT IN ('done', 'cancelled')",
                (topic_id,),
            )

    async def _do_script(self, topic_id: str, data: dict):
        topic = self.repo.get_topic(topic_id)
        if not topic:
            raise ValueError(f"Topic {topic_id} not found")
        self._report(0, 4, "starting", f"reading {topic.niche} style")

        style = load_style_bible(topic.niche)
        style_summary = build_style_summary(style)
        directives = visual_directives(style)
        description = style.get("description", "")
        visual_style_block = (
            f"{directives['style_name']}\n"
            + (f"- {description}\n" if description else "")
            + f"- Medium: {directives['medium']}\n"
            f"- Approach: {directives['approach']}\n"
            f"- Figures: {directives['figure_rule']}\n"
            f"- Example: {directives['example']}"
        )

        system_prompt, prompt = self._load_prompt_parts("master_pipeline.md",
            niche=topic.niche,
            topic=topic.topic_text,
            platforms=topic.platforms,
            style_bible_summary=style_summary,
            visual_style_block=visual_style_block,
            visual_example=directives["example"],
        )

        self._report(1, 4, "writing script", "first pass, waiting on the model")
        result = await self.llm.complete(
            prompt, system=system_prompt,
            model=getattr(topic, "script_model_choice", None) or None)

        # Track token usage + which model wrote this script (shown in the UI)
        self.repo.increment_gemini_tokens(topic_id, result.tokens_used)
        self.repo.add_gemini_tokens(result.tokens_used)
        self.repo.set_script_model(topic_id, result.model)
        self._report(1, 4, "writing script", f"draft from {result.model} in {len(result.content)} chars")

        data = self._parse_package_json(self._extract_json(result.content))
        package = normalize_package(data)
        self._report(1, 4, "checking script", f"{len(package.scenes)} scenes drafted")

        # The model wrote the script and the picture prompts together, in one
        # response, so they share a theme. Only scenes that failed validation
        # are sent back for a rewrite: regenerating prompts that already work
        # is what used to throw the topic away and hand back generic art.
        package = await self._repair_thin_scenes(package, topic, style_summary, style=style)
        usable = sum(1 for s in package.scenes
                     if s.visual_prompt and not self._visual_is_missing(s))
        self._report(2, 4, "checking image prompts",
                     f"{usable}/{len(package.scenes)} written with the script")
        package = await self._write_scene_visuals(package, topic, style_summary, style=style)
        self._report(3, 4, "completing script", "checking length and scene count")
        package = await self._extend_scenes(package, topic, style_summary, style=style)

        # If most scenes had to be rebuilt, the chosen model cannot hold the
        # topic. Say so instead of quietly shipping assembled prompts.
        assembled = sum(
            1 for s in package.scenes
            if s.visual_prompt.startswith("Object-based")
            or s.visual_prompt.startswith("Cinematic")
            or s.visual_prompt.startswith("Clean")
        )
        if assembled:
            logger.error(
                "Topic %s: %d/%d image prompts were assembled without a model, "
                "the chosen model could not hold the topic",
                topic_id, assembled, len(package.scenes),
            )
        self._report(3, 4, "saving", f"{len(package.scenes)} scenes, {script_word_count(package)} words")

        # Save production package
        self.repo.save_production_package(topic_id, package)
        self._report(4, 4, "done", f"{len(package.scenes)} scenes ready")

        # Approval gate: hold here for human review instead of fanning out
        topic = self.repo.get_topic(topic_id)
        if topic.require_approval:
            with sqlite_connect(self.db_path) as conn:
                conn.execute("UPDATE topics SET status = 'awaiting_approval' WHERE id = ?", (topic_id,))
            logger.info(f"Topic {topic_id} awaiting approval")
            return

        # Update topic status
        with sqlite_connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'scripted' WHERE id = ?", (topic_id,))

        # Enqueue parallel image+tts jobs per scene
        self.fanout_scene_jobs(topic_id, package.scenes)

    async def _complete_json(self, prompt: str, system: str, attempts: int = 3,
                             context: str = "") -> dict:
        """Call the LLM and return parsed JSON, retrying malformed replies.

        A free gateway can answer 200 with a provider error envelope or with
        prose around the JSON. One bad reply should cost one retry, not the
        whole topic: a half-hour of image generation sits behind this call.
        """
        last_error: Exception | None = None
        current = prompt
        for attempt in range(1, attempts + 1):
            try:
                result = await self.llm.complete(current, system=system)
                return self._parse_package_json(self._extract_json(result.content))
            except Exception as e:
                last_error = e
                logger.warning(
                    "%sLLM reply %d/%d was unusable (%s)",
                    f"{context}: " if context else "", attempt, attempts, e,
                )
                current = (
                    prompt
                    + "\n\nYour previous reply could not be read as JSON. "
                    "Reply again with the JSON object only: no prose, no code "
                    "fences, no explanation."
                )
        raise last_error if last_error is not None else RuntimeError("LLM returned no JSON")

    def _parse_package_json(self, raw: str) -> dict:
        try:
            data = json.loads(raw)
        except Exception:
            # Small LLMs often emit near-valid JSON (trailing commas, prose).
            logger.warning("Strict JSON parse failed, trying json-repair")
            import json_repair
            data = json_repair.loads(raw)
        if isinstance(data, list):
            # A bare array of scene objects is a common shape; wrap it.
            return {"scenes": data}
        if not isinstance(data, dict):
            raise ValueError("LLM did not return a JSON object")
        return data

    async def _repair_thin_scenes(self, package, topic, style_summary: str, style=None):
        """Rewrite scenes the LLM left as placeholders.

        Free local models frequently copy the schema example's "..." instead of
        writing a real image prompt. Padding those would waste a multi-minute
        render on meaningless art, so ask for just the missing fields instead.
        """
        thin = [s for s in package.scenes if s.needs_narration]
        repeated_lines = _duplicate_narrations(package.scenes)
        if not thin and not repeated_lines:
            return package

        if thin:
            logger.warning(
                "LLM returned %d/%d scenes with placeholder narration, requesting rewrite",
                len(thin), len(package.scenes),
            )
        if repeated_lines:
            logger.warning(
                "Scenes %s repeat an earlier spoken line, requesting a different sentence",
                [n for n, _ in repeated_lines],
            )

        system_prompt, _ = self._load_prompt_parts("master_pipeline.md")
        repeat_of = dict(repeated_lines)
        # Scene models are unhashable, so dedupe on the scene number.
        wanted_numbers = {s.scene_number for s in thin} | set(repeat_of)
        wanted = [
            {
                "scene_number": s.scene_number,
                "type": s.type.value,
                "narration": s.narration,
                "needs_narration": s.needs_narration,
                "repeats_line_of_scene": repeat_of.get(s.scene_number),
            }
            for s in package.scenes if s.scene_number in wanted_numbers
        ]
        request = (
            f"TOPIC: {topic.topic_text}\n"
            f"NICHE: {topic.niche}\n"
            f"STYLE: {style_summary}\n\n"
            "For EACH scene below write the missing narration. Never output '...' or "
            "any placeholder.\n"
            "narration: 12 to 30 words, one or two spoken sentences about THIS topic. "
            "A short line is a failed line: add the consequence, the reason, or the "
            "detail that makes this line worth hearing. If the scene type is hook, it "
            "must be a bold wisdom statement, never a question; if it is the closing "
            "scene, end with a reflective payoff line, never a bare follow/subscribe "
            "ask. Set duration_seconds to about 2.5 words per second.\n"
            "If a scene lists repeats_line_of_scene, its narration is a duplicate of that "
            "earlier scene's line. Write a DIFFERENT sentence that says something new "
            "about the same topic, in different words. Never repeat a line.\n\n"
            f"SCENES: {json.dumps(wanted)}\n\n"
            'Reply with JSON only: {"scenes": [{"scene_number": 1, '
            '"narration": "...", "duration_seconds": 5.0}]}'
        )
        result = await self.llm.complete(request, system=system_prompt)
        data = self._parse_package_json(self._extract_json(result.content))

        filled = {}
        for raw_scene in data.get("scenes") or []:
            if not isinstance(raw_scene, dict):
                continue
            number = _coerce_int(raw_scene.get("scene_number"))
            if number is None:
                continue
            filled[number] = raw_scene

        repaired = []
        still_thin = []
        for scene in package.scenes:
            patch = filled.get(scene.scene_number)
            if patch and (scene.needs_narration or scene.scene_number in repeat_of):
                    narration = _clean_text(patch.get("narration"))
                    if not is_placeholder(narration):
                        scene.narration = dedupe_sentences(narration[:400])
                        if word_count(scene.narration) < MIN_SCRIPT_SENTENCE:
                            # Below the hard floor: keep the flag so the
                            # extension pass can lengthen it properly.
                            logger.warning(
                                "Scene %d: rewritten narration is only %d words",
                                scene.scene_number, word_count(scene.narration),
                            )
                        else:
                            scene.needs_narration = False
            if scene.needs_narration:
                still_thin.append(scene.scene_number)
            repaired.append(scene)

        # A repeated spoken line survives only if the package cannot afford to
        # lose the scene; otherwise the later scene is dropped and the rest
        # are renumbered. Hearing one sentence twice is worse than one fewer
        # beat.
        final = []
        seen_narrations: list = []
        for scene in repaired:
            if scene.needs_narration or not scene.narration:
                final.append(scene)
                continue
            words = content_words(scene.narration)
            repeated = False
            if len(words) >= 3:
                for earlier in seen_narrations:
                    smaller, larger = (
                        (words, earlier)
                        if len(words) <= len(earlier)
                        else (earlier, words)
                    )
                    if smaller and len(smaller & larger) / len(smaller) >= 0.7:
                        repeated = True
                        break
            if repeated and len([s for s in repaired if not s.needs_narration]) > MIN_SCENES:
                logger.warning(
                    "Dropping scene %d: spoken line still repeats an earlier one",
                    scene.scene_number,
                )
                continue
            if repeated:
                logger.warning(
                    "Scene %d: spoken line still repeats an earlier one, keeping "
                    "it to preserve the minimum scene count", scene.scene_number,
                )
            seen_narrations.append(words)
            final.append(scene)
        for index, scene in enumerate(final, start=1):
            scene.scene_number = index

        package.scenes = final
        if still_thin:
            raise ValueError(
                "LLM produced no usable narration for scenes "
                f"{still_thin}; refusing to render a wordless script"
            )
        return package

    @staticmethod
    def _visual_is_missing(scene) -> bool:
        """A scene needs a real image prompt if it has none, a placeholder, or
        the narration copied back into the prompt field."""
        if scene.needs_visual or not scene.visual_prompt or not scene.narration:
            return True
        return visual_is_echo(scene.narration, scene.visual_prompt)

    async def _write_scene_visuals(self, package, topic, style_summary: str,
                                   batch_size: int = 4, style=None):
        """Have the AI write one image prompt per finished narration line.

        Asking the script pass to invent pictures and the narration in the same
        breath is what produced generic art: the 8B model answers a large
        multi-part prompt with its example's motifs, so every scene ended up
        showing a clock or a sphere regardless of what the voice was saying.
        A narrow, per-scene call is the thing a small model is actually good
        at, and it makes the picture a function of that scene's line.
        """
        pending = [s for s in package.scenes if self._visual_is_missing(s)]
        if not pending:
            return package

        logger.info(
            "Rewriting image prompts for %d of %d scene(s) that failed validation",
            len(pending), len(package.scenes))
        system_prompt, _ = self._load_prompt_parts("master_pipeline.md")

        for start in range(0, len(pending), batch_size):
            batch = pending[start:start + batch_size]
            lines = [
                {"scene_number": s.scene_number, "narration": s.narration}
                for s in batch
            ]
            _medium, _figures = _visual_terms(style)
            request = (
                f"TOPIC: {topic.topic_text}\n"
                f"NICHE: {topic.niche}\n"
                f"VISUAL STYLE: {style_summary}\n\n"
                "Write ONE image prompt for EACH scene below, in the same order.\n"
                "The image prompt must illustrate the narration of that same scene. "
                "Build the picture from the concrete objects the sentence talks about: "
                "if the line is about the ocean holding carbon, the picture is about "
                "the ocean holding carbon, not a clock or an hourglass.\n"
                f"Format: 40-90 words, one {_medium} scene, "
                "comma-separated. Name the subject first, then its materials and "
                f"surface, then one light, then the camera. {_figures}, no "
                "letters or text in the image, and no '8k'/'masterpiece' filler.\n"
                "Every scene must show something different.\n\n"
                f"SCENES: {json.dumps(lines)}\n\n"
                'Reply with JSON only: {"prompts": [{"scene_number": 1, '
                '"visual_prompt": "..."}]}'
            )
            try:
                result = await self.llm.complete(
                    request, system=system_prompt,
                    model=getattr(topic, "prompt_model", None) or None)
                data = self._parse_package_json(self._extract_json(result.content))
            except Exception as e:
                # One bad batch must not throw away the script: the scenes in it
                # fall through to the per-scene retry below.
                logger.warning(
                    "Visual prompt batch %d-%d failed (%s)",
                    batch[0].scene_number, batch[-1].scene_number, e,
                )
                for scene in batch:
                    scene.needs_visual = True
                continue
            written = {}
            for entry in (data.get("prompts") or []) + (data.get("scenes") or []):
                if not isinstance(entry, dict):
                    continue
                number = _coerce_int(entry.get("scene_number"))
                if number is not None:
                    written[number] = _clean_text(entry.get("visual_prompt"))

            earlier: list = []
            for scene in batch:
                prompt = written.get(scene.scene_number, "")
                usable = (
                    not is_placeholder(prompt)
                    and len(prompt) >= MIN_USEFUL_PROMPT
                    and not visual_is_echo(scene.narration, prompt)
                    and not visual_is_unrelated(scene.narration, prompt)
                    and not _visual_repeats(prompt, earlier)
                )
                if usable:
                    scene.visual_prompt = prompt[:900]
                    scene.needs_visual = False
                    earlier.append(scene.visual_prompt)
                else:
                    scene.needs_visual = True
                    reason = (
                        "placeholder" if is_placeholder(prompt)
                        else "too short" if len(prompt) < MIN_USEFUL_PROMPT
                        else "narration copied into the prompt" if visual_is_echo(scene.narration, prompt)
                        else "not about this line" if visual_is_unrelated(scene.narration, prompt)
                        else "repeats an earlier scene"
                    )
                    logger.warning(
                        "Scene %d: image prompt rejected (%s)", scene.scene_number, reason
                    )

        retryable = [s for s in package.scenes if s.needs_visual]
        if retryable:
            self._retry_visual_prompts(retryable, package.scenes, topic, style_summary, style=style)
        for scene in package.scenes:
            if scene.needs_visual or not scene.visual_prompt:
                scene.visual_prompt = _anchored_visual(
                    scene.narration, style, topic.topic_text)
                scene.needs_visual = False
        return package

    async def _retry_visual_prompts(self, retryable, siblings, topic, style_summary: str, style=None):
        """One more focused attempt per prompt that failed validation."""
        if not retryable:
            return
        logger.info("Retrying %d image prompt(s) individually", len(retryable))
        system_prompt, _ = self._load_prompt_parts("master_pipeline.md")
        _medium, _figures = _visual_terms(style)

        for scene in retryable:
            used = [s.visual_prompt for s in siblings
                    if s.visual_prompt and s is not scene and not s.needs_visual]
            avoid = ""
            if used:
                avoid = ("\nSubjects already used in this reel, do not repeat them: "
                         f"{json.dumps([u[:60] for u in used[:3]])}")
            request = (
                f"TOPIC: {topic.topic_text}\nNICHE: {topic.niche}\n"
                f"STYLE: {style_summary}\n\n"
                f"The spoken line for this picture is:\n  \"{scene.narration}\"\n\n"
                "Write ONE image prompt that shows exactly what that line talks "
                f"about. Medium: {_medium}. Use the concrete "
                "objects from the line. 40-90 words, comma-separated: subject first, "
                f"then materials and surface, then one light, then the camera. {_figures}, "
                "no text in the image."
                f"{avoid}\n\n"
                'Reply with JSON only: {"visual_prompt": "..."}'
            )
            try:
                result = await self.llm.complete(
                    request, system=system_prompt,
                    model=getattr(topic, "prompt_model", None) or None)
                data = self._parse_package_json(self._extract_json(result.content))
            except Exception as e:  # one failed rewrite must not fail the topic
                logger.warning(
                    "Scene %d: visual prompt retry failed (%s)", scene.scene_number, e
                )
                continue

            prompt = _clean_text(data.get("visual_prompt"))
            if not prompt and isinstance(data.get("prompts"), list) and data["prompts"]:
                first = data["prompts"][0]
                if isinstance(first, dict):
                    prompt = _clean_text(first.get("visual_prompt"))
            if is_placeholder(prompt) or len(prompt) < MIN_USEFUL_PROMPT:
                continue
            if visual_is_echo(scene.narration, prompt):
                logger.warning(
                    "Scene %d: retry just echoed the narration", scene.scene_number
                )
                continue
            if visual_is_unrelated(scene.narration, prompt):
                logger.warning(
                    "Scene %d: retry still not about the line", scene.scene_number
                )
                continue
            if _visual_repeats(prompt, used):
                logger.warning(
                    "Scene %d: retry repeated an earlier subject", scene.scene_number
                )
                continue
            scene.visual_prompt = prompt[:900]
            scene.needs_visual = False

    async def _extend_scenes(self, package, topic, style_summary: str, attempts: int = 2, style=None):
        """Grow a thin script: more beats, and longer lines.

        The 8B frequently stops at 5 or 6 beats and writes six-word lines. Both
        make a short video, so the pass runs until there are MIN_SCENES scenes
        AND the script reaches MIN_SCRIPT_WORDS, adding beats first and
        re-asking for thin lines second.
        """
        if not scene_gap(package) and script_word_count(package) >= MIN_SCRIPT_WORDS:
            return package

        if scene_gap(package):
            logger.warning(
                "Script has %d scenes, %d short of the %d-scene minimum; extending",
                len(package.scenes), scene_gap(package), MIN_SCENES,
            )
        thin_lines = [s.scene_number for s in package.scenes
                      if word_count(s.narration) < MIN_LINE_WORDS]
        if thin_lines and not scene_gap(package):
            logger.warning(
                "Scenes %s are under %d words and the script is only %d words; "
                "asking for fuller lines", thin_lines, MIN_LINE_WORDS,
                script_word_count(package),
            )
        system_prompt, _ = self._load_prompt_parts("master_pipeline.md")
        _medium, _figures = _visual_terms(style)

        for attempt in range(1, attempts + 1):
            gap = scene_gap(package)
            thin = [
                {"scene_number": s.scene_number, "type": s.type.value,
                 "narration": s.narration}
                for s in package.scenes
                if word_count(s.narration) < MIN_LINE_WORDS
            ]
            if not gap and not thin:
                break

            written = [
                {"scene_number": s.scene_number, "type": s.type.value,
                 "narration": s.narration}
                for s in package.scenes
            ]
            beats = [
                "a new fact that is NOT in the lines above",
                "the mechanism: how this actually works",
                "the wider consequence of the fact",
                "a concrete example or comparison",
                "the reflective payoff that answers the hook",
            ]
            request = (
                f"TOPIC: {topic.topic_text}\nNICHE: {topic.niche}\n"
                f"STYLE: {style_summary}\n\n"
                f"The script so far has {len(package.scenes)} scenes and "
                f"{script_word_count(package)} words. A finished reel needs at least "
                f"{MIN_SCENES} scenes and {MIN_SCRIPT_WORDS} words.\n"
            )
            if gap:
                request += (
                    f"Write {gap} MORE scene(s) now, and nothing else. Each new "
                    "scene must say something none of the existing lines say, using "
                    f"one of these beats: {'; '.join(beats)}\n"
                )
            if thin:
                request += (
                    f"Also REWRITE the narration of these {len(thin)} scene(s) so each "
                    f"is {MIN_LINE_WORDS} to {MAX_LINE_WORDS} words: keep the same "
                    "point, add the reason or the consequence that makes it worth "
                    "hearing. Do not repeat any other line.\n"
                    f"SCENES TO REWRITE: {json.dumps(thin)}\n"
                )
            request += (
                "- have a visual_prompt of 40-90 words whose subject is the same thing "
                f"its narration talks about, in this medium: {_medium} "
                f"({_figures}, no text in image)\n"
                "- have a narration of 12 to 30 spoken words\n"
                "- set duration_seconds to about 2.5 words per second\n\n"
                f"EXISTING LINES: {json.dumps(written)}\n\n"
                'Reply with JSON only: {"scenes": [{"scene_number": 1, '
                '"narration": "...", "duration_seconds": 5.0}]}'
            )
            result = await self.llm.complete(request, system=system_prompt)
            data = self._parse_package_json(self._extract_json(result.content))
            incoming = [s for s in (data.get("scenes") or []) if isinstance(s, dict)]
            numbered = [s for s in incoming if _coerce_int(s.get("scene_number")) is not None]
            fresh = [s for s in incoming if _coerce_int(s.get("scene_number")) is None]

            # Rewrites come back keyed by scene_number, new beats unnumbered.
            for patch in numbered:
                number = _coerce_int(patch.get("scene_number"))
                scene = next((s for s in package.scenes if s.scene_number == number), None)
                narration = _clean_text(patch.get("narration"))
                if scene is None or is_placeholder(narration):
                    continue
                if word_count(narration) >= MIN_SCRIPT_SENTENCE:
                    scene.narration = dedupe_sentences(narration[:400])
                    scene.needs_narration = False
            if fresh:
                merge_scenes(package, fresh)
            elif not numbered:
                logger.warning("Script extension attempt %d returned nothing usable", attempt)
                continue

            if not scene_gap(package) and script_word_count(package) >= MIN_SCRIPT_WORDS:
                break
            logger.warning(
                "Script extension attempt %d: %d scenes, %d words",
                attempt, len(package.scenes), script_word_count(package),
            )

        if scene_gap(package):
            raise ValueError(
                f"Script only reached {len(package.scenes)} scenes after "
                f"{attempts} extension attempts; {MIN_SCENES} are required"
            )
        logger.info(
            "Script finished: %d scenes, %d words",
            len(package.scenes), script_word_count(package),
        )
        return package

    def fanout_scene_jobs(self, topic_id: str, scenes):
        for scene in scenes:
            scene_data = scene.model_dump() if hasattr(scene, "model_dump") else scene
            self.repo.add_job("generate_images", topic_id, {"scene": scene_data})
            self.repo.add_job("generate_tts", topic_id, {"scene": scene_data})

    async def _do_images(self, topic_id: str, data: dict):
        scene = data["scene"]
        topic = self.repo.get_topic(topic_id)
        style = load_style_bible(topic.niche)
        seed = self.comfy._deterministic_seed(topic_id, scene["scene_number"])
        
        image_dir = self.output_dir / topic_id / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        
        manual_prompt = scene.get("manual_style_prompt")
        profile = resolve_profile(topic.platforms, getattr(topic, "quality", None))
        refs = getattr(topic, "reference_images", None) or []
        reference_image = refs[0] if refs and Path(refs[0]).exists() else None

        image_path = await self.comfy.generate(
            scene["visual_prompt"],
            seed,
            style,
            image_dir,
            f"scene_{scene['scene_number']:02d}",
            manual_prompt_override=manual_prompt,
            cancel_check=lambda: self._cancel_requested(topic_id),
            profile=profile,
            reference_image=reference_image,
            scene_text=scene.get("narration") or "",
        )
        
        self.repo.update_scene_image(topic_id, scene["scene_number"], image_path)
        
        await self._check_images_complete(topic_id)

    async def _do_tts(self, topic_id: str, data: dict):
        scene = data["scene"]
        topic = self.repo.get_topic(topic_id)
        output_path = self.output_dir / topic_id / "audio" / f"scene_{scene['scene_number']:02d}.wav"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        result = await self.tts.synthesize(
            scene["narration"],
            topic.niche,
            output_path,
            voice_override=getattr(topic, "voice", None) or None,
            cancel_check=lambda: self._cancel_requested(topic_id),
        )
        
        self.repo.update_scene_audio(
            topic_id, 
            scene["scene_number"], 
            result.audio_path, 
            result.duration, 
            result.word_timestamps
        )
        
        await self._check_tts_complete(topic_id)

    async def _do_render(self, topic_id: str, data: dict):
        topic = self.repo.get_topic(topic_id)
        scenes = self.repo.get_scenes(topic_id)
        style = load_style_bible(topic.niche)
        
        with sqlite_connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'rendering' WHERE id = ?", (topic_id,))
        
        for platform in topic.platforms:
            # Cancellation checkpoint between platform renders, so a cancel
            # stops the remaining encodes instead of finishing all of them.
            if self.queue.topic_cancelled(topic_id):
                logger.info(f"Render cancelled before platform '{platform}'")
                return
            builder = FFmpegBuilder(style, platform)
            # Topic-level caption override (top/middle/bottom); "mixed" keeps per-scene AI choice
            override = CAPTION_OVERRIDE.get(getattr(topic, "caption_position", "mixed") or "mixed")
            scene_inputs = [
                SceneInput(
                    image_path=s.image_path,
                    audio_path=s.audio_path,
                    caption_text=s.narration_text,
                    duration=s.duration_seconds,
                    transition=s.transition_type,
                    caption_position=override or s.caption_position,
                    word_timestamps=s.word_timestamps
                )
                for s in scenes
            ]
            output_path = self.output_dir / topic_id / f"final_{platform}.mp4"
            await asyncio.to_thread(builder.render, scene_inputs, str(output_path),
                                    music_path=self._pick_music(topic.niche),
                                    caption_mode=getattr(topic, "caption_mode", "word")
                                    or "word",
                                    cancel_check=lambda: self._cancel_requested(topic_id))

        # Cover thumbnail (first scene image + topic title)
        try:
            cover_builder = FFmpegBuilder(style, topic.platforms[0] if topic.platforms else "tiktok")
            first_image = scenes[0].image_path if scenes else None
            if first_image:
                await asyncio.to_thread(
                    cover_builder.render_cover, first_image,
                    topic.topic_text[:80], str(self.output_dir / topic_id / "cover.jpg"))
        except Exception as e:
            logger.warning(f"Cover render failed for {topic_id}: {e}")

        # Snapshot per-video cost
        try:
            cost = self.repo.get_topic_cost(topic_id)
            self.repo.set_topic_cost(topic_id, cost.get("total_usd", 0.0))
            self.repo.add_gemini_tokens(0, cost.get("llm_usd", 0.0))
        except Exception as e:
            logger.warning(f"Cost snapshot failed for {topic_id}: {e}")

        with sqlite_connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'done', output_path = ?, completed_at = CURRENT_TIMESTAMP WHERE id = ?", (topic_id, topic_id))

        self.repo.increment_completed_topic(topic.niche)

    # Platform -> rendered file mapping (facebook reuses the reels master)
    PUBLISH_FILES = {
        "youtube": "final_youtube_shorts.mp4",
        "tiktok": "final_tiktok.mp4",
        "instagram": "final_instagram_reels.mp4",
        "facebook": "final_instagram_reels.mp4",
    }

    PUBLISH_TAGS = {
        "youtube": ["#Shorts"],
        "tiktok": ["#fyp"],
        "instagram": ["#reels"],
        "facebook": ["#reels"],
    }

    async def _do_publish(self, topic_id: str, data: dict):
        from src.publish import rules
        from src.publish.clients import CLIENTS, YouTubeClient, TikTokClient
        from src.utils.config import settings as _settings

        publication_id = data.get("publication_id")
        pubs = self.repo.get_publications(topic_id)
        pub = next((p for p in pubs if p["id"] == publication_id), None)
        if not pub:
            raise ValueError(f"Publication {publication_id} not found")
        platform = pub["platform"]
        self.repo.update_publication(publication_id, "uploading")

        channel = self.repo.get_channel_tokens(pub["channel_id"]) if pub["channel_id"] else None
        if not channel or not channel.get("access_token"):
            raise RuntimeError(f"No connected {platform} channel; connect it on the Channels page first")

        topic = self.repo.get_topic(topic_id)
        fname = self.PUBLISH_FILES.get(platform, f"final_{platform}.mp4")
        video_path = self.output_dir / topic_id / fname
        if not video_path.exists():
            # Fall back to any finished master for this topic
            alt = sorted(self.output_dir.joinpath(topic_id).glob("final_*.mp4"))
            if not alt:
                raise FileNotFoundError(f"No rendered video for {topic_id} (expected {fname})")
            video_path = alt[0]

        tags = self.PUBLISH_TAGS.get(platform, [])
        niche_tag = "#" + re.sub(r"[^a-z0-9]+", "", topic.niche.lower())
        title = (data.get("title") or topic.topic_text or "Untitled").strip()
        description = (data.get("description") or f"{topic.topic_text}\n\n{' '.join(tags + [niche_tag])}").strip()

        info, problems = rules.validate(platform, str(video_path), title, description)
        errors = rules.blocking_errors(problems)
        if errors:
            raise RuntimeError("Blocked by platform rules: " + "; ".join(errors))
        for p in problems:
            logger.warning(f"Publish warning [{platform}]: {p.message}")

        client_cls = CLIENTS[platform]
        if platform == "youtube":
            client = client_cls(_settings.google_client_id, _settings.google_client_secret)
        elif platform == "tiktok":
            client = client_cls()
        else:
            client = client_cls()
        kwargs: dict = {}
        if platform == "tiktok":
            kwargs["privacy"] = data.get("privacy", "SELF_ONLY")
        if platform == "youtube":
            kwargs["privacy"] = data.get("privacy", "public")
        if platform == "instagram":
            base = (_settings.public_media_url or "").rstrip("/")
            if base:
                kwargs["video_url"] = f"{base}/output/{topic_id}/{video_path.name}"
                cover = self.output_dir / topic_id / "cover.jpg"
                if cover.exists():
                    kwargs["cover_url"] = f"{base}/output/{topic_id}/cover.jpg"

        try:
            result = await client.publish(channel, str(video_path), title, description,
                                          repo=self.repo,
                                          cancel_check=lambda: self._cancel_requested(topic_id),
                                          **kwargs)
        except Exception as e:
            self.repo.set_channel_error(channel["id"], str(e))
            raise
        self.repo.update_publication(publication_id, "posted",
                                     remote_id=result.remote_id, remote_url=result.remote_url)
        self.repo.set_channel_error(channel["id"], None)
        logger.info(f"Posted {topic_id} to {platform}: {result.remote_url or result.remote_id}")

    async def _maybe_enqueue_render(self, topic_id: str):
        """Enqueue the render job once every scene has an image AND audio.

        Called after each image/TTS completion. Guarded against double
        enqueue: skips if a render job is already waiting/active, or if the
        topic already finished/failed.
        """
        scenes = self.repo.get_scenes(topic_id)
        if not scenes or not all(s.image_path and s.audio_path for s in scenes):
            return
        topic = self.repo.get_topic(topic_id)
        if not topic or topic.status in ("done", "failed", "rendering"):
            return
        with sqlite_connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT id FROM job_queue WHERE topic_id = ? AND job_type = ? "
                "AND status IN ('waiting', 'active')",
                (topic_id, JobType.RENDER_VIDEO.value),
            ).fetchone()
            if row:
                return
        self.queue.add_job(JobType.RENDER_VIDEO.value, topic_id, {})
        with sqlite_connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'rendering' WHERE id = ?", (topic_id,))
        logger.info(f"Topic {topic_id}: all assets ready, render enqueued")

    async def _check_images_complete(self, topic_id: str):
        scenes = self.repo.get_scenes(topic_id)
        if all(s.image_path for s in scenes):
            with sqlite_connect(self.db_path) as conn:
                conn.execute("UPDATE topics SET status = 'generating_tts' WHERE id = ?", (topic_id,))
        await self._maybe_enqueue_render(topic_id)

    async def _check_tts_complete(self, topic_id: str):
        scenes = self.repo.get_scenes(topic_id)
        if all(s.audio_path for s in scenes):
            with sqlite_connect(self.db_path) as conn:
                conn.execute("UPDATE topics SET status = 'generating_images' WHERE id = ?", (topic_id,))
        await self._maybe_enqueue_render(topic_id)

    def _enqueue_next(self, topic_id: str, completed_job: JobType, data: dict):
        next_jobs = NEXT_JOB.get(completed_job) or []
        for job_type in next_jobs:
            self.queue.add_job(job_type.value, topic_id, data)

    def _pick_music(self, niche: str) -> Optional[str]:
        music_dir = self.music_dir / niche
        if music_dir.exists():
            files = list(music_dir.glob("*.mp3")) + list(music_dir.glob("*.wav"))
            if files:
                return str(random.choice(files))
        return None

    def _load_prompt(self, filename: str, **kwargs) -> str:
        return self._load_prompt_parts(filename, **kwargs)[1]

    def _load_prompt_parts(self, filename: str, **kwargs) -> tuple[str, str]:
        """Render a prompt template into (system, user).

        Templates carry YAML frontmatter with optional `system:` and `user:`
        blocks. Sending that frontmatter verbatim inside the user message made
        small local models treat the schema example as the output format and
        copy its placeholder values, so the blocks are split properly.
        """
        prompt_path = Path(__file__).parent.parent / "llm" / "prompts" / filename
        if not prompt_path.exists():  # fallback to cwd-relative (dev runs)
            prompt_path = Path("src/llm/prompts") / filename
        if not prompt_path.exists():
            return "", ""

        template = prompt_path.read_text(encoding="utf-8")
        for key, value in kwargs.items():
            template = template.replace(f"{{{{{key}}}}}", str(value))

        system, user = "", template
        if template.startswith("---"):
            parts = template.split("---", 2)
            if len(parts) == 3:
                front, user = parts[1], parts[2]
                blocks: dict[str, str] = {}
                name: Optional[str] = None
                for line in front.splitlines():
                    match = re.match(r"^(\w+):\s*\|\s*$", line.strip())
                    if match:
                        name = match.group(1)
                        blocks[name] = ""
                        continue
                    if name and (line.startswith("  ") or not line.strip()):
                        blocks[name] += line.strip() + "\n"
                system = blocks.get("system", "").strip()
                user = blocks.get("user", user).strip() or user
        return system, user.strip()

    @staticmethod
    def _extract_json(content: str) -> str:
        """Strip markdown fences / prose around the JSON payload."""
        text = content.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        # Fall back to first { ... last } slice if prose surrounds JSON
        start, end = text.find("{"), text.rfind("}")
        if start > 0 and end > start:
            text = text[start:end + 1]
        return text.strip()


async def main():
    import sys
    worker_id = sys.argv[1] if len(sys.argv) > 1 else f"worker-{os.getpid()}"
    worker = PipelineWorker(worker_id)
    await worker.start()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
