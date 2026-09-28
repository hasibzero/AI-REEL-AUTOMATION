import asyncio
import json
import os
import random
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Optional, List
import logging

from src.llm.client import LLMManager
from src.llm.models import Scene, ProductionPackage
from src.image_gen.comfy_client import ComfyClient
from src.tts.service import TTSService
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput
from src.db.repository import TopicRepository
from src.style_bible.loader import load_style_bible, build_style_summary
from src.queue.tasks import JobType, NEXT_JOB

logger = logging.getLogger(__name__)


class SQLiteQueue:
    """Simple SQLite-based job queue"""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_queue_table()
    
    def _init_queue_table(self):
        with sqlite3.connect(self.db_path) as conn:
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
                    error TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_job_queue_status ON job_queue(status)")
    
    def add_job(self, job_type: str, topic_id: str, payload: dict, priority: int = 0) -> str:
        job_id = str(uuid.uuid4())
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO job_queue (id, job_type, topic_id, payload, status, max_attempts)
                VALUES (?, ?, ?, ?, 'waiting', 3)
            """, (job_id, job_type, topic_id, json.dumps(payload)))
        return job_id
    
    def get_next_job(self, worker_id: str) -> Optional[dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Atomic claim: update status and return job
            row = conn.execute("""
                UPDATE job_queue 
                SET status = 'active', started_at = strftime('%s', 'now'), attempts = attempts + 1
                WHERE id = (
                    SELECT id FROM job_queue 
                    WHERE status = 'waiting' 
                    ORDER BY created_at ASC 
                    LIMIT 1
                )
                RETURNING *
            """).fetchone()
            if row:
                return dict(row)
        return None
    
    def complete_job(self, job_id: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE job_queue SET status = 'completed', completed_at = strftime('%s', 'now')
                WHERE id = ?
            """, (job_id,))
    
    def fail_job(self, job_id: str, error: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE job_queue SET status = 'failed', completed_at = strftime('%s', 'now'), error = ?
                WHERE id = ?
            """, (error, job_id))
    
    def requeue_job(self, job_id: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE job_queue SET status = 'waiting', started_at = NULL
                WHERE id = ?
            """, (job_id,))


class PipelineWorker:
    def __init__(self, worker_id: str):
        self.worker_id = worker_id
        self.db_path = os.getenv("DB_PATH", "H:/AI REEL/data/topics.db")
        self.queue = SQLiteQueue(self.db_path)
        self.llm = LLMManager(
            primary=None,
            fallback=None
        )
        self.comfy = ComfyClient(os.getenv("COMFYUI_URL", "http://localhost:8188"))
        self.tts = TTSService()
        self.repo = TopicRepository(self.db_path)
        self.output_dir = Path(os.getenv("OUTPUT_DIR", "H:/AI REEL/output"))
        self.music_dir = Path(os.getenv("MUSIC_DIR", "H:/AI REEL/music"))

    async def start(self):
        # Initialize LLM clients
        from src.llm.client import GeminiClient, OllamaClient
        gemini_key = os.getenv("GEMINI_API_KEY")
        if gemini_key:
            self.llm.primary = GeminiClient(gemini_key)
        self.llm.fallback = OllamaClient(os.getenv("OLLAMA_URL", "http://localhost:11434"))
        
        logger.info(f"Worker {self.worker_id} started")
        
        # Main loop
        try:
            while True:
                job = self.queue.get_next_job(self.worker_id)
                if job:
                    await self.process_job(job)
                else:
                    await asyncio.sleep(2)  # Poll interval
        except KeyboardInterrupt:
            logger.info(f"Worker {self.worker_id} stopping")
        except Exception as e:
            logger.error(f"Worker error: {e}")

    async def process_job(self, job: dict):
        job_id = job["id"]
        topic_id = job["topic_id"]
        job_type = JobType(job["job_type"])
        payload = json.loads(job["payload"])
        
        logger.info(f"Worker {self.worker_id} processing {job_type.value} for topic {topic_id}")
        
        # Update topic worker
        with sqlite3.connect(self.db_path) as conn:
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
            
            self.queue.complete_job(job_id)
            await self._enqueue_next(topic_id, job_type, payload)
            
        except Exception as e:
            logger.error(f"Job {job_id} failed: {e}")
            self.queue.fail_job(job_id, str(e))
            # Update topic status
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("UPDATE topics SET status = 'failed', error_message = ? WHERE id = ?", (str(e), topic_id))
            raise

    async def _do_script(self, topic_id: str, data: dict):
        topic = await self.repo.get_topic(topic_id)
        if not topic:
            raise ValueError(f"Topic {topic_id} not found")
        
        style = load_style_bible(topic.niche)
        style_summary = build_style_summary(style)
        
        prompt = self._load_prompt("master_pipeline.md", 
            niche=topic.niche, 
            topic=topic.topic_text,
            platforms=json.loads(topic.platforms),
            style_bible_summary=style_summary
        )
        
        result = await self.llm.complete(prompt, system="")
        
        # Track token usage
        await self.repo.increment_gemini_tokens(topic_id, result.tokens_used)
        await self.repo.add_gemini_tokens(result.tokens_used)
        
        package = ProductionPackage.model_validate_json(result.content)
        
        # Save production package
        await self.repo.save_production_package(topic_id, package)
        
        # Update topic status
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'scripted' WHERE id = ?", (topic_id,))
        
        # Enqueue parallel image+tts jobs per scene
        for scene in package.scenes:
            scene_data = scene.model_dump()
            self.queue.add_job("generate_images", topic_id, {"scene": scene_data})
            self.queue.add_job("generate_tts", topic_id, {"scene": scene_data})

    async def _do_images(self, topic_id: str, data: dict):
        scene = data["scene"]
        topic = await self.repo.get_topic(topic_id)
        style = load_style_bible(topic.niche)
        seed = self.comfy._deterministic_seed(topic_id, scene["scene_number"])
        
        image_dir = self.output_dir / topic_id / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        
        manual_prompt = scene.get("manual_style_prompt")
        
        image_path = await self.comfy.generate(
            scene["visual_prompt"], 
            seed, 
            style, 
            image_dir,
            f"scene_{scene['scene_number']:02d}",
            manual_prompt_override=manual_prompt
        )
        
        await self.repo.update_scene_image(topic_id, scene["scene_number"], image_path)
        
        await self._check_images_complete(topic_id)

    async def _do_tts(self, topic_id: str, data: dict):
        scene = data["scene"]
        topic = await self.repo.get_topic(topic_id)
        output_path = self.output_dir / topic_id / "audio" / f"scene_{scene['scene_number']:02d}.wav"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        result = await self.tts.synthesize(
            scene["narration"], 
            topic.niche, 
            output_path
        )
        
        await self.repo.update_scene_audio(
            topic_id, 
            scene["scene_number"], 
            result.audio_path, 
            result.duration, 
            result.word_timestamps
        )
        
        await self._check_tts_complete(topic_id)

    async def _do_render(self, topic_id: str, data: dict):
        topic = await self.repo.get_topic(topic_id)
        scenes = await self.repo.get_scenes(topic_id)
        style = load_style_bible(topic.niche)
        
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'rendering' WHERE id = ?", (topic_id,))
        
        for platform in json.loads(topic.platforms):
            builder = FFmpegBuilder(style, platform)
            scene_inputs = [
                SceneInput(
                    image_path=s.image_path,
                    audio_path=s.audio_path,
                    caption_text=s.narration_text,
                    duration=s.duration_seconds,
                    transition=s.transition_type,
                    caption_position=s.caption_position,
                    word_timestamps=s.word_timestamps
                )
                for s in scenes
            ]
            output_path = self.output_dir / topic_id / f"final_{platform}.mp4"
            builder.render(scene_inputs, str(output_path), music_path=self._pick_music(topic.niche))
        
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'done', output_path = ? WHERE id = ?", (topic_id, topic_id))
        
        await self.repo.increment_completed_topic(topic.niche)

    async def _check_images_complete(self, topic_id: str):
        scenes = await self.repo.get_scenes(topic_id)
        if all(s.image_path for s in scenes):
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("UPDATE topics SET status = 'generating_tts' WHERE id = ?", (topic_id,))

    async def _check_tts_complete(self, topic_id: str):
        scenes = await self.repo.get_scenes(topic_id)
        if all(s.audio_path for s in scenes):
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("UPDATE topics SET status = 'generating_images' WHERE id = ?", (topic_id,))

    def _enqueue_next(self, topic_id: str, completed_job: JobType, data: dict):
        next_jobs = NEXT_JOB.get(completed_job, [])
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
        prompt_path = Path("src/llm/prompts") / filename
        if prompt_path.exists():
            with open(prompt_path) as f:
                template = f.read()
            for key, value in kwargs.items():
                template = template.replace(f"{{{{{key}}}}}", str(value))
            return template
        return ""


async def main():
    import sys
    worker_id = sys.argv[1] if len(sys.argv) > 1 else f"worker-{os.getpid()}"
    worker = PipelineWorker(worker_id)
    await worker.start()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
