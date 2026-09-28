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
    MIN_USEFUL_PROMPT,
    ProductionPackage,
    Scene,
    _coerce_int,
    _text as _clean_text,
    is_placeholder,
    normalize_package,
)
from src.image_gen.comfy_client import ComfyClient
from src.image_gen.profiles import resolve_profile
from src.tts.service import TTSService
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput
from src.db.repository import TopicRepository
from src.db.sqlite_util import connect as sqlite_connect
from src.style_bible.loader import load_style_bible, build_style_summary
from src.queue.tasks import JobType, NEXT_JOB
from src.utils.config import settings
from src.utils.cancellation import JobCancelled

logger = logging.getLogger(__name__)

# UI labels ("top"/"middle"/"bottom"/"mixed") -> renderer positions
CAPTION_OVERRIDE = {"top": "upper_third", "middle": "center", "bottom": "lower_third"}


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
        # Initialize LLM clients
        from src.llm.client import GeminiClient, OllamaClient
        gemini_key = settings.gemini_api_key
        if gemini_key:
            self.llm.primary = GeminiClient(gemini_key, model=settings.gemini_model)
            logger.info(f"Primary LLM: Gemini ({settings.gemini_model})")
        else:
            logger.warning("GEMINI_API_KEY not set; using Ollama only")
        self.llm.fallback = OllamaClient(settings.ollama_url)
        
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
                await self._do_script(topic_id, payload)
            elif job_type == JobType.GENERATE_IMAGES:
                await self._do_images(topic_id, payload)
            elif job_type == JobType.GENERATE_TTS:
                await self._do_tts(topic_id, payload)
            elif job_type == JobType.RENDER_VIDEO:
                await self._do_render(topic_id, payload)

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
                    conn.execute("UPDATE topics SET status = 'failed', error_message = ? WHERE id = ?", (str(e), topic_id))
            # Don't re-raise: job failure must not kill the worker process
            # (PM2 would restart it and the next job would fail the same way).

    def _cancel_requested(self, topic_id: str) -> bool:
        """True once any job for this topic has been flagged for cancellation."""
        return self.queue.topic_cancelled(topic_id)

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
                "UPDATE topics SET status='cancelled', updated_at=CURRENT_TIMESTAMP "
                "WHERE id = ? AND status NOT IN ('done', 'cancelled')",
                (topic_id,),
            )

    async def _do_script(self, topic_id: str, data: dict):
        topic = self.repo.get_topic(topic_id)
        if not topic:
            raise ValueError(f"Topic {topic_id} not found")
        
        style = load_style_bible(topic.niche)
        style_summary = build_style_summary(style)
        
        system_prompt, prompt = self._load_prompt_parts("master_pipeline.md",
            niche=topic.niche,
            topic=topic.topic_text,
            platforms=topic.platforms,
            style_bible_summary=style_summary
        )

        result = await self.llm.complete(prompt, system=system_prompt)

        # Track token usage
        self.repo.increment_gemini_tokens(topic_id, result.tokens_used)
        self.repo.add_gemini_tokens(result.tokens_used)

        data = self._parse_package_json(self._extract_json(result.content))
        package = normalize_package(data)
        package = await self._repair_thin_scenes(package, topic, style_summary)
        
        # Save production package
        self.repo.save_production_package(topic_id, package)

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

    def _parse_package_json(self, raw: str) -> dict:
        try:
            data = json.loads(raw)
        except Exception:
            # Small LLMs often emit near-valid JSON (trailing commas, prose).
            logger.warning("Strict JSON parse failed, trying json-repair")
            import json_repair
            data = json_repair.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("LLM did not return a JSON object")
        return data

    async def _repair_thin_scenes(self, package, topic, style_summary: str):
        """Rewrite scenes the LLM left as placeholders.

        Free local models frequently copy the schema example's "..." instead of
        writing a real image prompt. Padding those would waste a multi-minute
        render on meaningless art, so ask for just the missing fields instead.
        """
        thin = [s for s in package.scenes if s.needs_visual or s.needs_narration]
        if not thin:
            return package

        logger.warning(
            "LLM returned %d/%d scenes with placeholder content, requesting rewrite",
            len(thin), len(package.scenes),
        )

        system_prompt, _ = self._load_prompt_parts("master_pipeline.md")
        wanted = [
            {
                "scene_number": s.scene_number,
                "type": s.type.value,
                "narration": s.narration,
                "needs_visual_prompt": s.needs_visual,
                "needs_narration": s.needs_narration,
            }
            for s in thin
        ]
        request = (
            f"TOPIC: {topic.topic_text}\n"
            f"NICHE: {topic.niche}\n"
            f"STYLE: {style_summary}\n\n"
            "The previous attempt left placeholder text. For EACH scene below write "
            "complete, specific text. Never output '...' or any placeholder.\n"
            "visual_prompt: 40-90 words of surreal conceptual fine-art direction for "
            "Qwen-Image-2.1, comma-separated, naming materials, lighting, composition, "
            "camera and textures. No people, no faces, no text in image.\n"
            "narration: one spoken sentence, max 20 words.\n\n"
            f"SCENES: {json.dumps(wanted)}\n\n"
            'Reply with JSON only: {"scenes": [{"scene_number": 1, '
            '"visual_prompt": "...", "narration": "..."}]}'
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
            if patch:
                if scene.needs_visual:
                    prompt = _clean_text(patch.get("visual_prompt"))
                    if not is_placeholder(prompt) and len(prompt) >= MIN_USEFUL_PROMPT:
                        scene.visual_prompt = prompt[:900]
                        scene.needs_visual = False
                if scene.needs_narration:
                    narration = _clean_text(patch.get("narration"))
                    if not is_placeholder(narration):
                        scene.narration = narration[:300]
                        scene.needs_narration = False
            if scene.needs_visual:
                still_thin.append(scene.scene_number)
            repaired.append(scene)

        package.scenes = repaired
        if still_thin:
            raise ValueError(
                "LLM produced unusable visual prompts for scenes "
                f"{still_thin}; refusing to render placeholder art"
            )
        return package

    def fanout_scene_jobs(self, topic_id: str, scenes):
        """Enqueue parallel image+TTS jobs per scene (also used by /approve)."""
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
                                    music_path=self._pick_music(topic.niche))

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
            conn.execute("UPDATE topics SET status = 'done', output_path = ? WHERE id = ?", (topic_id, topic_id))

        self.repo.increment_completed_topic(topic.niche)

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
