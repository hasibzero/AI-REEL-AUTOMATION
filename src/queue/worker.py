import asyncio
import json
import logging
import math
import os
import random
import re
import shutil
import sqlite3
import subprocess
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
    opening_is_skippable,
    grounded_visual_prompt,
    scene_gap,
    script_word_count,
    visual_is_echo,
    visual_is_unrelated,
    word_count,
)
from src.image_gen.comfy_client import ComfyClient
from src.image_gen.profiles import (
    DEFAULT_SHAPE,
    distinct_shapes,
    resolve_profile,
    resolve_profile_for_shape,
    shape_of,
)
from src.publish.clients import CLIENTS, build_caption

# A topic asks for its output platforms by their render names ("facebook_reels",
# "instagram_reels", "youtube_shorts"), while the publishers and the channels
# table are keyed by the provider ("facebook", "instagram", "youtube"). Without
# this map every auto-publish looks up a platform that has no client and logs
# "No publisher", which reads as "not connected" rather than "name mismatch".
PUBLISH_PLATFORM_ALIAS = {
    "facebook_reels": "facebook",
    "instagram_reels": "instagram",
    "instagram_feed_4x5": "instagram",
    "instagram_square": "instagram",
    "youtube_shorts": "youtube",
}
from src.llm.opencode_client import OpencodeClient
from src.tts.service import TTSService
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput, platform_size
from src.db.repository import TopicRepository
from src.db.sqlite_util import connect as sqlite_connect
from src.style_bible.loader import (
    load_style_bible, build_style_summary, build_writing_brief, visual_directives,
)
from src.embeddings.rag_pipeline import create_rag_pipeline
from src.analysis.quality_scorer import create_quality_scorer
from src.analysis.toxicity_filter import create_toxicity_filter
from src.queue.tasks import JobType, NEXT_JOB
from src.utils.config import settings
from src.utils.cancellation import JobCancelled
from src.queue.resilience import (
    StageError,
    dependency_down,
    is_transient,
    retry_delay,
    wrap,
)

logger = logging.getLogger(__name__)

# How long to hold a job when the service it needs is unreachable. Long enough
# that a ComfyUI restart does not cost an attempt, short enough that a real
# outage is still visible on the dashboard within a minute.
_SERVICE_POLL_S = 20.0

# UI labels ("top"/"middle"/"bottom"/"mixed") -> renderer positions
CAPTION_OVERRIDE = {"top": "upper_third", "middle": "center", "bottom": "lower_third"}

# "People think X" framing: a line that reports what an unnamed crowd believes
# before it gets to the fact. It is banned in the brief because it wastes a
# whole scene on background and makes every topic sound the same, but models
# fall back to it whenever they lack a concrete detail, so the gate checks it
# rather than trusting the instruction alone.
CROWD_OPINION_RE = re.compile(
    r"\b(?:(?:most|many|some|a lot of|the majority of)\s+)?people\s+"
    r"(?:think|thinks|believe|believes|assume|assumes|say|says|reckon)\b"
    r"|\beveryone\s+(?:thinks|believes|assumes|knows|says)\b"
    r"|\bwe(?:'ve|\s+have)\s+all\s+(?:been\s+told|heard)\b"
    r"|\byou(?:'ve|\s+have)\s+(?:probably\s+|likely\s+|surely\s+)?"
    r"(?:heard|been\s+told|read)\b"
    r"|\byou\s+(?:might|may)\s+think\b"
    r"|\bcontrary\s+to\s+(?:popular\s+belief|common\s+belief|what)\b"
    r"|\bcommon\s+(?:wisdom|knowledge|belief)\b"
    r"|\bpopular\s+belief\b"
    r"|\bit(?:'s|\s+is)\s+(?:often\s+|commonly\s+)?said\s+that\b"
    r"|\bthey\s+say\b"
    r"|\bsociety\s+(?:says|tells\s+us)\b"
    r"|\bwidely\s+(?:believed|thought|assumed)\b",
    re.IGNORECASE)


def crowd_opinion(text: str) -> str:
    """The crowd-opinion phrase in `text`, or "" when the line states a fact."""
    match = CROWD_OPINION_RE.search(text or "")
    return match.group(0) if match else ""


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


def _json_blocks(text: str) -> list:
    """Every balanced {...} or [...] block in the text, longest first.

    A truncated payload has no closing brace, so the balanced-block scan misses
    it; _loads_relaxed handles that case separately.
    """
    blocks = []
    for opener, closer in (("{", "}"), ("[", "]")):
        depth, start = 0, None
        for i, ch in enumerate(text):
            if ch == opener:
                if depth == 0:
                    start = i
                depth += 1
            elif ch == closer and depth:
                depth -= 1
                if depth == 0 and start is not None:
                    blocks.append(text[start:i + 1])
    return sorted(set(blocks), key=len, reverse=True)


def _loads_relaxed(text: str):
    """json.loads, then json_repair, then the widest block, then a repair of
    a payload that was cut off part-way."""
    try:
        return json.loads(text)
    except Exception:
        pass

    try:
        import json_repair
    except ImportError:
        # Optional convenience: without it the serializer still recovers a
        # fenced or truncated object through _json_blocks/_close_open, just
        # not an ambiguous one. A missing optional dependency must never turn
        # a good script into "no model met the brief".
        logger.warning("json_repair is not installed; using the strict parser")
        json_repair = None
    for candidate in [text] + _json_blocks(text):
        if json_repair is None:
            break
        try:
            data = json_repair.loads(candidate)
        except Exception:
            continue
        if isinstance(data, (dict, list)) and data:
            return data

    # Truncated: a token limit cut the response mid-object. Close what is open
    # and let the repair recover the scenes that did arrive, so validation can
    # report a scene count instead of the topic dying on a parse error.
    repaired = _close_open(text)
    if repaired:
        if json_repair is None:
            try:
                data = json.loads(repaired)
            except Exception:
                data = None
        else:
            try:
                data = json_repair.loads(repaired)
            except Exception:
                data = None
        if isinstance(data, (dict, list)) and data:
            logger.warning(
                "LLM response was truncated; salvaged %d top-level item(s)",
                len(data))
            return data
    return None


def _close_open(text: str) -> str:
    """Append the closing braces a truncated response is missing."""
    for opener, closer in (("[", "]"), ("{", "}")):
        idx = text.rfind(opener)
        if idx == -1:
            continue
        tail = text[idx:]
        depth = tail.count(opener) - tail.count(closer)
        if depth > 0:
            return text + (closer * depth)
    return ""


def _unwrap_scenes(data: dict) -> dict:
    """Find the scenes array, whether it is at the top level or nested.

    Models wrap the package in an envelope key often enough that a response
    with perfectly good scenes in it was being thrown away as "not a JSON
    object" downstream.
    """
    if isinstance(data.get("scenes"), list):
        return data
    for key in ("result", "output", "data", "package", "response", "answer",
                "script", "metadata", "production_package", "content"):
        nested = data.get(key)
        if isinstance(nested, dict) and isinstance(nested.get("scenes"), list):
            merged = {k: v for k, v in data.items() if k != key}
            merged.update(nested)
            return merged
        if isinstance(nested, list) and nested and isinstance(nested[0], dict):
            merged = {k: v for k, v in data.items() if k != key}
            merged["scenes"] = nested
            return merged
    return data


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
    if "ink" in d["medium"] or "watercolour" in d["medium"]:
        return ("hand-drawn ink and watercolour scene",
                "One person allowed and a close-up face is welcome, ink and "
                "wash only, no readable text or letters in the image")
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
            # Sequential topics: a topic runs start-to-finish before the next
            # begins.
            #
            # The "current" topic is the oldest one that still has live work,
            # and its age is measured over ALL of its jobs, not the live ones.
            # Measuring only live jobs made the ordering key move as work
            # completed: a topic whose oldest jobs had just finished suddenly
            # looked newer, and a still-waiting topic overtook it. A run was
            # observed as 2,0,1,2,3 -- topic 2 interrupted halfway and resumed
            # later, which is exactly the interleaving this is meant to
            # prevent. The key is now fixed when the topic is created, so the
            # order of topics cannot change while a queue is draining.
            #
            # topic_id breaks ties: created_at has second resolution, so a
            # batch queued in one second ties, and SQLite is free to order a
            # tie any way it likes.
            row = conn.execute("""
                UPDATE job_queue
                SET status = 'active', started_at = strftime('%s', 'now'), attempts = attempts + 1
                WHERE id = (
                    SELECT j.id FROM job_queue j
                    WHERE j.status = 'waiting' AND COALESCE(j.cancel_requested, 0) = 0
                    AND j.topic_id = (
                        SELECT q.topic_id FROM job_queue q
                        WHERE EXISTS (
                            SELECT 1 FROM job_queue w
                            WHERE w.topic_id = q.topic_id
                            AND w.status IN ('waiting', 'active')
                            AND COALESCE(w.cancel_requested, 0) = 0
                        )
                        GROUP BY q.topic_id
                        ORDER BY MIN(q.created_at) ASC, q.topic_id ASC
                        LIMIT 1
                    )
                    ORDER BY j.created_at ASC, j.rowid ASC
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


# No console windows on Windows: renders run for minutes and every spawned
# console program (npx, node, Remotion's bundled ffmpeg) would otherwise
# flash -- or park -- a terminal on the taskbar for the whole render.
def _silent_spawn_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


# The engines that draw their own scenes, so a topic on one of them never has
# a ComfyUI image and must not be waited on. Every gate that asks "do we have
# images yet" reads this one set: three gates drifted apart once already, and
# the symptom was a topic whose voice finished and whose render never queued.
NO_IMAGE_ENGINES = frozenset({"remotion_pure", "pillow"})


def engine_needs_images(engine: str | None) -> bool:
    """False for the engines that draw their own scenes."""
    return (engine or "") not in NO_IMAGE_ENGINES


class PipelineWorker:
    def __init__(self, worker_id: str):
        self.worker_id = worker_id
        self.db_path = settings.db_path
        # Set for the duration of a job so _report() can publish progress
        # against that job's row; None the rest of the time.
        self._progress = None
        self.queue = SQLiteQueue(self.db_path)
        self.repo = TopicRepository(self.db_path)
        self.llm = LLMManager(
            primary=None,
            fallback=None,
            # Shared settings store: the daily Gemini quota guard, and the
            # record of which links were answering, so a restart does not
            # re-pay for a gateway that was timing out.
            quota_store=self.repo,
            call_timeout=180.0,
        )
        self.comfy = ComfyClient(settings.comfyui_url)
        self.tts = TTSService()
        self.output_dir = Path(settings.output_dir)
        self.music_dir = Path(settings.music_dir)

    async def start(self):
        # LLM chain, fastest first. Groq answers this prompt in about 10
        # seconds; the Kilo gateway's free 550B model timed out at 90s on every
        # model in its list, and with one call per script that dead time was paid
        # by every topic before the chain reached a link that works. It sits
        # last, ahead of nothing, so it is only tried when the paid links fail.
        # Gemini's free tier is quota'd per day and local Ollama is the offline
        # floor, so both sit ahead of it.
        from src.llm.client import GeminiClient, GroqClient, KiloClient, OllamaClient
        from src.llm.localai_client import LocalAIClient
        from src.llm.llamacpp_client import LlamaCppClient
        from src.llm.koboldcpp_client import KoboldCppClient
        from src.llm.opencode_client import OpencodeClient
        chain = []
        local_names = []
        # opencode first. gpt-oss-120b is 4.2s against its 11.5s and is
        # faster, but measured on the family niche it cannot hold the voice:
        # asked for first person it wrote "Wood absorbs moisture" and "research
        # shows unused furniture signals". muse-spark gave "I left the gate
        # unlocked. / I sat by the window." for the same brief. A niche whose
        # whole point is a particular voice is worth 7 seconds, and Groq stays
        # second for anything that does not care.
        if settings.opencode_model or settings.opencode_api_key:
            # One link per configured model. The free model list rotates, and
            # a retired id fails every call, so a single name meant one
            # deprecation took the whole link -- and the chain -- down.
            for name in (settings.opencode_model_list or [""]):
                chain.append(OpencodeClient(
                    model=name,
                    local_url=settings.opencode_local_url,
                    local_password=settings.opencode_server_password,
                    api_key=settings.opencode_api_key,
                    hosted_url=settings.opencode_base_url,
                    timeout=settings.opencode_timeout))
                logger.info(f"LLM chain link {len(chain)}: opencode "
                            f"({name or 'default'}) -- first")
        else:
            logger.warning("opencode not configured; skipping that link")
        # LocalAI / LM Studio / Jan.ai (OpenAI-compatible local inference)
        if settings.localai_base_url:
            chain.append(LocalAIClient(
                base_url=settings.localai_base_url,
                api_key=settings.localai_api_key,
                model=settings.localai_model,
            ))
            local_names.append(f"localai:{settings.localai_model}")
            logger.info(f"LLM chain link {len(chain)}: LocalAI ({settings.localai_model})")
        else:
            logger.warning("LocalAI not configured; skipping that link")
        # llama.cpp direct binding (in-process GGUF, no server)
        if settings.llamacpp_model_path:
            chain.append(LlamaCppClient(
                model_path=settings.llamacpp_model_path,
                n_gpu_layers=settings.llamacpp_n_gpu_layers,
            ))
            local_names.append(f"llamacpp:{Path(settings.llamacpp_model_path).stem}")
            logger.info(f"LLM chain link {len(chain)}: llama.cpp ({settings.llamacpp_model_path})")
        else:
            logger.warning("llama.cpp not configured; skipping that link")
        # KoboldCPP (GGUF with remote GPU offloading support)
        if settings.koboldcpp_url:
            chain.append(KoboldCppClient(
                base_url=settings.koboldcpp_url,
                model=settings.koboldcpp_model,
            ))
            local_names.append(f"koboldcpp:{settings.koboldcpp_model}")
            logger.info(f"LLM chain link {len(chain)}: KoboldCPP ({settings.koboldcpp_model})")
        else:
            logger.warning("KoboldCPP not configured; skipping that link")
        # Groq has 7000 ITPM limit — too low for full script prompt (style bible + master pipeline).
        # Kept for mining (shorter prompts) via API chain; not used for script generation.
        # if settings.groq_api_key:
        #     chain.append(GroqClient(settings.groq_api_key,
        #                             model=settings.groq_model,
        #                             base_url=settings.groq_base_url,
        #                             timeout=settings.groq_timeout))
        #     logger.info(f"LLM chain link {len(chain)}: Groq ({settings.groq_model})")
        # else:
        #     logger.warning("GROQ_API_KEY not set; skipping Groq link")
        if settings.gemini_api_key:
            # Gemini has strict 20 req/day free quota. NOT in automatic chain.
            # Only used when explicitly pinned from UI. Prevents quota exhaustion
            # from killing the whole pipeline.
            pass
            # chain.append(GeminiClient(settings.gemini_api_key, model=settings.gemini_model))
            # logger.info(f"LLM chain link {len(chain)}: Gemini ({settings.gemini_model}) -- PINNED ONLY")
        else:
            logger.warning("GEMINI_API_KEY not set; skipping Gemini link")
        # One link per Ollama model, in the configured order, so every model
        # you have pulled is available to pin a topic to and each is tried
        # before the chain gives up. Passing the name is not optional: without
        # it the client falls back to its own hardcoded default, which is how
        # the chain ended up using one specific llama build while five other
        # installed models were never reachable.
        for name in settings.ollama_model_list:
            chain.append(OllamaClient(settings.ollama_url, model=name))
            local_names.append(f"ollama:{name}")
            logger.info(f"LLM chain link {len(chain)}: Ollama ({name})")
        # Kilo gateway consistently times out (tested at 90s+ on all models).
        # Omitted from chain; Groq + Opencode + Gemini + Ollama provide coverage.
        # if settings.kilo_api_key and settings.kilo_model:
        #     chain.append(KiloClient(settings.kilo_api_key, model=settings.kilo_model))
        #     logger.info(f"LLM chain link {len(chain)}: Kilo ({settings.kilo_model})"
        #                 f" -- last, every model in it timed out when measured")
        self.llm.links = chain
        self.llm.primary, self.llm.fallback, self.llm.tertiary = (
            chain[0], chain[1] if len(chain) > 1 else None,
            chain[2] if len(chain) > 2 else None,
        )
        # The ordered names the script stage should ask for, one by one, when a
        # model answers but does not meet the brief. The chain is the same
        # list, in the same order, so pinning and fallback cannot disagree.
        self.script_model_candidates = [
            getattr(link, "model_name", None) or type(link).__name__
            for link in chain
        ]
        # The local links (Ollama) are NOT in the automatic retry queue's
        # candidate list. They are pinned deliberately from the UI: a topic the
        # user pinned to an Ollama model still gets one, and a manual
        # stage-button regeneration can still pin one, but the automated
        # pipeline asks only the hosted links. Old behaviour: a script brief a
        # hosted model missed ran through 40+ minutes of local model timeouts
        # before it reported anything, and the answer it finally shipped was
        # rarely better.
        self.local_llm_names = local_names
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
            await self._run_stage(job, job_type, topic_id, payload)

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
            # Retry inside the job rather than handing it straight back to the
            # queue. A dropped connection or an LLM that answered with prose
            # must not throw away the half hour of generation behind this
            # stage, and requeueing loses the job's place in the topic's
            # sequence: the wait is cheaper and the ordering is exact.
            error = e if isinstance(e, StageError) else wrap(job_type.value, e)
            attempt = int(job.get("attempts") or 1)
            max_attempts = int(job.get("max_attempts") or 3)

            if error.transient and attempt < max_attempts:
                # If the service this stage needs is down, waiting for it to
                # come back beats spending an attempt on a certain failure.
                down = await dependency_down(job_type.value)
                if down:
                    logger.warning(
                        "Job %s: %s is unreachable, holding until it returns",
                        job_id[:8], down)
                    self._note_retry(topic_id, job_type,
                                     f"waiting for {down} to come back")
                    await asyncio.sleep(_SERVICE_POLL_S)
                    self._requeue_for_retry(job_id, job_type, payload)
                    return
                delay = retry_delay(attempt)
                logger.warning(
                    "Job %s attempt %d/%d failed (%s); retrying in %.0fs",
                    job_id[:8], attempt, max_attempts, error, delay)
                self._note_retry(topic_id, job_type, f"retrying in {delay:.0f}s: {error}")
                await asyncio.sleep(delay)
                # Images are deterministic, so a blind repeat of the same seed
                # can produce the same bad picture. The nonce shifts the seed
                # so a retry is a genuinely new attempt.
                self._requeue_for_retry(job_id, job_type, payload)
                return

            logger.error(
                "Job %s failed permanently after %d attempt(s): %s",
                job_id[:8], attempt, error)
            self.queue.fail_job(job_id, str(error))
            self._note_retry(topic_id, job_type, f"failed: {error}", done=True)
            # Only fail the topic if no jobs are left to process for it;
            # otherwise a single scene failure would kill an active pipeline.
            with sqlite_connect(self.db_path) as conn:
                remaining = conn.execute(
                    "SELECT COUNT(*) FROM job_queue WHERE topic_id = ? "
                    "AND status IN ('waiting', 'active')",
                    (topic_id,)).fetchone()[0]
                if remaining == 0:
                    conn.execute("UPDATE topics SET status = 'failed', error_message = ?, completed_at = CURRENT_TIMESTAMP WHERE id = ?", (str(error), topic_id))
            # Don't re-raise: job failure must not kill the worker process
            # (the next job would fail the same way).

    async def _run_stage(self, job: dict, job_type: JobType, topic_id: str, payload: dict):
        """Dispatch one job to its stage, reporting progress for the script."""
        job_id = job["id"]
        if job_type == JobType.SCRIPT:
            self._progress = lambda done, total, step, note: self.repo.set_job_progress(
                job["id"], done, total, step, note
            )
            await self._do_script(topic_id, payload)
            self._progress = None
        elif job_type == JobType.GENERATE_IMAGES:
            await self._do_images(topic_id, payload)
        elif job_type == JobType.GENERATE_TTS:
            await self._do_tts(topic_id, payload)
        elif job_type == JobType.RENDER_VIDEO:
            await self._do_render(topic_id, payload)
        elif job_type == JobType.LOCALIZE:
            await self._do_localize(topic_id, payload)
        elif job_type == JobType.PUBLISH:
            await self._do_publish(topic_id, payload)
        self._progress = None

    def _requeue_for_retry(self, job_id: str, job_type: JobType, payload: dict):
        """Return the job to 'waiting' with a fresh seed for image retries."""
        data = dict(payload)
        if job_type == JobType.GENERATE_IMAGES:
            nonce = int(data.get("seed_nonce") or 0) + 1
            data["seed_nonce"] = nonce
            with sqlite_connect(self.db_path) as conn:
                conn.execute(
                    "UPDATE job_queue SET payload = ?, status = 'waiting', "
                    "started_at = NULL WHERE id = ?", (json.dumps(data), job_id))
            return
        self.queue.requeue_job(job_id)

    def _note_retry(self, topic_id: str, job_type: JobType, note: str, done: bool = False):
        """Say on the topic what the stage is doing, so a wait is not a mystery.

        The dashboard shows one status per topic. Without this a job that is
        retrying looks identical to a job that is hung, and the difference is
        the difference between waiting and intervening.
        """
        try:
            status = self.repo.get_topic(topic_id)
            step = {
                JobType.SCRIPT: "writing script",
                JobType.GENERATE_IMAGES: "generating images",
                JobType.GENERATE_TTS: "generating voice",
                JobType.RENDER_VIDEO: "rendering video",
                JobType.PUBLISH: "publishing",
            }.get(job_type, job_type.value)
            with sqlite_connect(self.db_path) as conn:
                if not done and status and status.status not in ("done", "failed", "cancelled"):
                    conn.execute("UPDATE topics SET status = ? WHERE id = ?", (step, topic_id))
        except Exception as e:  # status text must never fail a job
            logger.debug(f"could not note retry state: {e}")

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

        # RAG: Retrieve relevant context for factual grounding
        rag_context = ""
        if settings.rag_enabled:
            try:
                rag = create_rag_pipeline(
                    db_path=settings.rag_db_path,
                    embedding_model=settings.rag_embedding_model,
                    top_k=settings.rag_top_k,
                )
                rag_context = rag.get_context(topic.topic_text, topic.niche)
                if rag_context:
                    self._report(0, 4, "rag", f"retrieved {len(rag_context)} chars of context")
            except Exception as e:
                logger.warning(f"RAG retrieval failed: {e}")

        system_prompt, prompt = self._load_prompt_parts("master_pipeline.md",
            niche=topic.niche,
            topic=topic.topic_text,
            platforms=topic.platforms,
            style_bible_summary=style_summary,
            visual_style_block=visual_style_block,
            visual_example=directives["example"],
        )

        # Inject RAG context into prompt if available
        if rag_context:
            prompt = f"{rag_context}\n\n{prompt}"

        # A niche may bring its own voice -- a family reel is told, not
        # presented -- which overrides the general tone without rewriting the
        # shared rules the prompt already carries.
        niche_writing = build_writing_brief(style)
        if niche_writing:
            system_prompt = f"{system_prompt}\n\n{niche_writing}"

        self._report(1, 2, "writing script and image prompts",
                     f"asking {getattr(topic, 'writing_model', None) or 'the chain'}")
        # A model that answers but breaks the brief is a model-quality signal,
        # and the fix is a different model -- which is exactly what the chain
        # is for. Asking them one after another stopped being the way, though:
        # ten candidates at up to 90s each, and the ones timed out were the
        # ten that would never have answered at all, made a script take
        # 437s before it said so.
        #
        # Now the chain is raced in small waves. Every candidate in a wave is
        # asked at the same moment (`walk=False` so each call answers from
        # exactly the link it names), the whole wave is waited for, and the
        # first VALID package in chain order wins. Chain order, not finishing
        # order, decides the writer: opencode sits first on purpose (per the
        # niche-voice note at the chain build), so a link that is merely
        # faster must not steal the pen from it. A lot of dead links pruned
        # before this means a wave is never dominated by timeouts. The
        # ceiling is one wave's timeout; the script writer is the
        # highest-priority link that came back usable.
        candidates = self._script_model_candidates(topic)
        candidates = self._prune_script_candidates(
            candidates, getattr(topic, "writing_model", None) or "")
        wave_size = int(os.getenv("SCRIPT_RACE_WAVE", "4") or 4)
        package = None
        winner_model = ""
        last_error: Exception | None = None
        answered: set[str] = set()

        async def ask(model_name: str):
            """One pinned link, one answer, and what came back from it."""
            result = await self.llm.complete(prompt, system=system_prompt,
                                             model=model_name, walk=False)
            answered.add(result.model)
            self.repo.increment_gemini_tokens(topic_id, result.tokens_used)
            self.repo.add_gemini_tokens(result.tokens_used)
            # The model is recorded by the winner, further down. Writing it
            # here meant every racer that answered -- including the ones that
            # lost on chain order, and ones that answered a minute later --
            # overwrote the label, so a topic written by opencode was credited
            # to whichever slower link replied last.
            self._report(1, 2, "writing script and image prompts",
                         f"answered by {result.model} in {len(result.content)} chars")
            data = self._parse_package_json(self._extract_json(result.content))
            candidate = normalize_package(data)
            # Off-topic picture prompts are repaired here, on the answer each
            # model already gave, instead of being a reason to reject the
            # script.
            await self._repair_scene_prompts(candidate, result.model)
            # Fragment lines are lengthened the same way: a two-word line is
            # a repair of last resort, not a whole model to go hunting for.
            await self._lengthen_narrations(candidate, result.model)
            # "People think..." lines are rewritten on the same answer: the
            # shape is banned by the brief, and one sentence is not worth
            # walking to the next model for.
            await self._strip_crowd_openers(candidate, result.model)
            self._validate_package(candidate, result.model,
                                   niche=topic.niche,
                                   topic_text=topic.topic_text)
            
            # Quality gate: score script for hook, retention, clarity
            if settings.quality_gate_enabled:
                try:
                    scorer = create_quality_scorer()
                    quality = scorer.score_script(candidate)
                    self._report(1, 2, "quality_gate", f"hook={quality['hook_strength']:.2f} retention={quality['retention_prediction']:.2f} clarity={quality['clarity']:.2f}")
                    if quality["hook_strength"] < settings.quality_min_hook:
                        raise StageError(
                            f"Quality gate failed: weak hook ({quality['hook_strength']:.2f} < {settings.quality_min_hook})",
                            transient=True,
                            advice="try a different model or retry"
                        )
                    if quality["issues"]:
                        logger.info(f"Quality issues detected: {quality['issues']}")
                except StageError:
                    raise
                except Exception as e:
                    logger.warning(f"Quality scoring failed: {e}")
            
            # Toxicity filter
            if settings.toxicity_filter_enabled:
                try:
                    toxicity = create_toxicity_filter()
                    full_text = " ".join(s.narration for s in candidate.scenes if s.narration)
                    tox_result = toxicity.check(full_text)
                    if tox_result.get("toxic"):
                        raise StageError(
                            f"Toxicity filter failed: score={tox_result['score']:.2f}",
                            transient=False,
                            advice="script contains toxic content"
                        )
                except StageError:
                    raise
                except Exception as e:
                    logger.warning(f"Toxicity check failed: {e}")
            
            return result.model, candidate

        queue = list(candidates)
        while queue and package is None:
            wave, queue = queue[:wave_size], queue[wave_size:]
            tasks = {model_name: asyncio.ensure_future(ask(model_name))
                     for model_name in wave}
            results = await asyncio.gather(*tasks.values(), return_exceptions=True)
            # The wave was asked together but is used in chain order: the
            # first candidate that returned a valid package is the writer,
            # and failures (including still-invalid packages) only matter
            # for the error message if the whole wave (or chain) is dry.
            for model_name, outcome in zip(tasks, results):
                if isinstance(outcome, BaseException):
                    last_error = outcome
                    logger.warning(f"LLM call failed for {model_name}: {outcome}")
                    continue
                winner_model, package = outcome
                break

        if package is None:
            tried = ", ".join(answered) or ", ".join(candidates) or "none configured"
            raise StageError(
                f"No model on the chain met the brief. Tried: {tried}. "
                f"Last error: {last_error}",
                transient=False,
                advice="pin a different model for this topic, or retry -- a "
                       "free model is a different draw each time")
        self._report(2, 2, "saving", f"{len(package.scenes)} scenes, one call")
        logger.info(f"Script winner: {winner_model} (chain order)")
        self.repo.set_script_model(topic_id, winner_model)

        # Save production package
        self.repo.save_production_package(topic_id, package)
        self._report(2, 2, "done", f"{len(package.scenes)} scenes ready")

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

    def _script_model_candidates(self, topic) -> List[str]:
        """Which models to ask for a script, in order.

        A topic's pin goes first, because that is what the user chose. Then the
        rest of the chain in order, so a model that answers but breaks the brief
        hands over to a different one rather than failing the topic -- which is
        the behaviour the error message has always recommended by hand.

        Local (Ollama) links are excluded unless the topic is pinned to one:
        the automated queue-retry path asks only hosted links, and the local
        models are reachable by pinning a topic or regenerating a stage by
        hand. A local pin keeps the full chain order so the topic still always
        ends somewhere.
        """
        candidates = list(getattr(self, "script_model_candidates", None) or [])
        pin = (getattr(topic, "writing_model", None) or "").strip()
        if pin and pin != "auto":
            if pin in candidates:
                candidates = [pin] + [m for m in candidates if m != pin]
            else:
                candidates.insert(0, pin)
            return candidates
        local = set(getattr(self, "local_llm_names", None) or [])
        if local:
            candidates = [m for m in candidates if m not in local]
        return candidates

    def _prune_script_candidates(self, candidates: List[str],
                                 pin: str = "") -> List[str]:
        """Drop candidates whose link cannot answer right now.

        When the script was asked one link after another, a link that could
        never answer was cheap only in hope: each dead candidate still got a
        90s budget of being timed out. Racing makes every candidate a parallel
        slot, so a dead one is dead weight twice -- it burns the wave and the
        timeout. Candidates that map to a link which is quota-disabled or
        repeatedly failing are dropped; a topic pin survives pruning, since it
        is the user's explicit choice and `walk=False` reports honestly if it
        cannot answer. Unknown names stay, as they might belong to a link
        whose name differs between here and the manager.
        """
        pin = (pin or "").strip()
        pin = "" if pin == "auto" else pin
        kept = []
        for name in candidates:
            if pin and name == pin:
                kept.append(name)
                continue
            link = self.llm._preferred(name)
            if link is None:
                kept.append(name)
                continue
            link_name = getattr(link, "model_name", None) or type(link).__name__
            # Groq has strict 7000 ITPM limit; script prompt with style bible
            # exceeds it. Skip Groq for script generation.
            if "groq" in link_name.lower():
                logger.info(f"pruning {name}: Groq ITPM limit too low for script prompt")
                continue
            if not self.llm._is_enabled(link):
                logger.info(f"pruning {name}: disabled by quota or billing")
                continue
            if self.llm._known_unhealthy(link_name):
                logger.info(f"pruning {name}: failing repeatedly")
                continue
            kept.append(name)
        return kept or list(candidates)

    def _offending_scene_numbers(self, package) -> List[int]:
        """Scene numbers whose image prompt the relevance gate would reject.

        Three kinds: no prompt at all, the narration pasted back as the prompt
        (echo), and a prompt about something the line never mentions. This is
        the exact list _validate_package rejects on, so repairing it in place
        before validation makes the rejection unreachable for prompt problems.
        """
        out = []
        for s in package.scenes:
            if not s.visual_prompt or visual_is_echo(s.narration, s.visual_prompt) \
                    or visual_is_unrelated(s.narration, s.visual_prompt):
                out.append(s.scene_number)
        return out

    async def _lengthen_narrations(self, package, model: str) -> None:
        """Lengthen spoken lines that came back under the word floor.

        Same shape as the image-prompt repair: a scene whose narration is a
        fragment should not spend the whole model chain finding one that
        writes complete sentences. One extra call to the model that already
        answered asks ONLY for the thin scenes' lines, with the topic beside
        them so the lengthening stays on subject; anything that call fails on
        stays thin, and the validator then rejects this candidate (another
        racer may still win) rather than the topic being silently shipped
        worse writing.
        """
        thin = [s for s in package.scenes
                if word_count(s.narration) < MIN_SCRIPT_SENTENCE]
        if not thin:
            return
        numbers = [s.scene_number for s in thin]
        listing = "\n".join(
            f'{{"scene": {s.scene_number}, "line": {json.dumps((s.narration or "").strip()[:400])}}}'
            for s in thin)
        lengthen_system = (
            "You rewrite spoken lines for a narrated short video. "
            "Reply with JSON only.")
        lengthen_prompt = (
            "Each scene below has a spoken line too short to narrate. Expand "
            "each of those lines.\n"
            "Rules:\n"
            f"- {MIN_SCRIPT_SENTENCE} to {MAX_LINE_WORDS} spoken words.\n"
            "- Keep the exact meaning and the subject the line already has; "
            "add only what explanation naturally extends it.\n"
            "- Invent no new numbers, names or statistics.\n"
            "- Plain narration, one sentence. No list, no stage direction, "
            "no 'In today's world'.\n"
            'Reply: {"lines":[{"scene":N,"line":"..."}]} covering every '
            "scene listed, nothing else.\n\n" + listing)
        try:
            response = await self.llm.complete(
                lengthen_prompt, system=lengthen_system, model=model)
            data = json.loads(self._extract_json(response.content))
            entries = data.get("lines") if isinstance(data, dict) else data
            by_number = {s.scene_number: s for s in thin}
            for entry in (entries or []):
                if not isinstance(entry, dict):
                    continue
                try:
                    number = int(entry.get("scene"))
                except (TypeError, ValueError):
                    continue
                line = (entry.get("line") or "").strip()
                scene = by_number.get(number)
                # A rewrite is only accepted when it actually clears the
                # floor it was asked for, and stays one sane spoken line.
                if scene and line and len(line) < 400 \
                        and word_count(line) >= MIN_SCRIPT_SENTENCE:
                    was = (scene.narration or "").strip()
                    logger.info(
                        "Scene %d narration lengthened:\n    was: %s\n    now: %s",
                        number, was[:120], line[:120])
                    scene.narration = line
        except Exception as e:
            logger.warning(
                "Narration-lengthening call failed for scenes %s (%s)",
                numbers, e)

    async def _strip_crowd_openers(self, package, model: str) -> None:
        """Rewrite lines that frame the fact as what "people think".

        The brief bans this shape, but a model that cannot find a concrete
        detail reaches for it ("People think lightning never strikes twice"),
        and rejecting the whole package for one line spends the model chain to
        fix a sentence. The model that already answered is asked only for the
        offending lines, with the phrase it used named, and a rewrite is kept
        only when the phrase is gone and the line still clears the word floor.
        Anything left over is caught by the validator, so this can only make a
        candidate better, never launder a broken one through.
        """
        flagged = [s for s in package.scenes
                   if s.narration and crowd_opinion(s.narration)]
        if not flagged:
            return
        numbers = [s.scene_number for s in flagged]
        listing = "\n".join(
            f'{{"scene": {s.scene_number}, '
            f'"phrase": {json.dumps(crowd_opinion(s.narration))}, '
            f'"line": {json.dumps((s.narration or "").strip()[:400])}}}'
            for s in flagged)
        rewrite_system = (
            "You rewrite spoken lines for a narrated short video. "
            "Reply with JSON only.")
        rewrite_prompt = (
            "Each scene below tells the viewer what some unnamed crowd "
            "supposedly believes before it gets to the fact. Rewrite each "
            "line so it states the fact itself.\n"
            "Rules:\n"
            "- Delete the phrase given for that scene and every equivalent "
            "one: people think, most people believe, everyone assumes, you've "
            "probably heard, contrary to popular belief, common knowledge, "
            "they say, widely believed.\n"
            "- Keep the true claim the line was making and the same subject. "
            "Lead with the fact, the mechanism or the number.\n"
            "- Invent no new numbers, names, dates or statistics.\n"
            f"- {MIN_SCRIPT_SENTENCE} to {MAX_LINE_WORDS} spoken words, one "
            "sentence, plain narration. No list, no stage direction, no "
            "question.\n"
            "- A named, dated source is allowed when the old belief is the "
            "story (\"In 1850, doctors thought a fever was excess blood\"), "
            "but never an unnamed crowd.\n"
            'Reply: {"lines":[{"scene":N,"line":"..."}]} covering every '
            "scene listed, nothing else.\n\n" + listing)
        try:
            response = await self.llm.complete(
                rewrite_prompt, system=rewrite_system, model=model)
            data = json.loads(self._extract_json(response.content))
            entries = data.get("lines") if isinstance(data, dict) else data
            by_number = {s.scene_number: s for s in flagged}
            for entry in (entries or []):
                if not isinstance(entry, dict):
                    continue
                try:
                    number = int(entry.get("scene"))
                except (TypeError, ValueError):
                    continue
                line = (entry.get("line") or "").strip()
                scene = by_number.get(number)
                if not scene or not line or len(line) >= 400:
                    continue
                if crowd_opinion(line) or word_count(line) < MIN_SCRIPT_SENTENCE:
                    continue
                was = (scene.narration or "").strip()
                logger.info(
                    "Scene %d rewritten without crowd framing:\n"
                    "    was: %s\n    now: %s",
                    number, was[:120], line[:120])
                scene.narration = line
        except Exception as e:
            logger.warning(
                "Crowd-framing rewrite failed for scenes %s (%s)",
                numbers, e)

    async def _repair_scene_prompts(self, package, model: str) -> None:
        """Fix off-topic image prompts on the parsed package, in place.

        A rejection of the whole script because a few image prompts drifted
        threw away finished narrations and consumed the whole model chain.
        The narration is good and each of those scenes needs is a better
        sentence for its picture.

        Two stages, bounded to one extra LLM call total:

        1. A targeted rewrite asks for ONLY the offending scenes' prompts,
           with each scene's spoken line quoted, so the rewrite is grounded in
           what the scene is actually about instead of the whole topic.
        2. Anything the rewrite left broken (or the call itself failing --
           quota, timeout, malformed JSON) is grounded deterministically from
           the line's own words, so a scene never blocks the topic.

        Narration, scene counts and every other validated field are untouched,
        so the only change here is a picture sentence where the gate found one.
        """
        numbers = self._offending_scene_numbers(package)
        if not numbers:
            return
        by_number = {s.scene_number: s for s in package.scenes
                     if s.scene_number in numbers}
        listing = "\n".join(
            f'{{"scene": {s.scene_number}, "line": {json.dumps((s.narration or "").strip()[:400])}}}'
            for s in by_number.values())
        rewrite_system = (
            "You rewrite image prompts for a text-to-image generator. "
            "Reply with JSON only.")
        rewrite_prompt = (
            "Each scene below has an image prompt that does not match what its "
            "line says. Write a replacement image prompt for each scene.\n"
            "Rules:\n"
            "- Describe stills of exactly what the line talks about; at least "
            "one concrete thing the line names must appear.\n"
            "- Picture language only: objects, setting, lighting, angle. No "
            "words, letters or signage rendered in the image.\n"
            "- At most 30 words. No narration, no decoration words like "
            "beautiful or stunning.\n"
            'Reply: {"prompts":[{"scene":N,"image_prompt":"..."}]} covering '
            "every scene listed, nothing else.\n\n" + listing)
        repaired: dict[int, str] = {}
        try:
            response = await self.llm.complete(
                rewrite_prompt, system=rewrite_system, model=model)
            data = json.loads(self._extract_json(response.content))
            entries = data.get("prompts") if isinstance(data, dict) else data
            for entry in (entries or []):
                if not isinstance(entry, dict):
                    continue
                try:
                    number = int(entry.get("scene"))
                except (TypeError, ValueError):
                    continue
                text = (entry.get("image_prompt")
                        or entry.get("visual_prompt") or "").strip()
                if number in by_number and text:
                    repaired[number] = str(text)[:900]
        except Exception as e:
            logger.warning(
                "Prompt-rewrite call failed for scenes %s (%s); grounding "
                "from the lines instead", numbers, e)
        for number, text in repaired.items():
            scene = by_number[number]
            logger.info(
                "Scene %d image prompt rewritten to fit its line:\n"
                "    was: %s\n    now: %s",
                number, (scene.visual_prompt or "(empty)")[:120], text[:120])
            scene.visual_prompt = text
        for number in self._offending_scene_numbers(package):
            scene = by_number[number]
            fallback = grounded_visual_prompt(scene.narration, number)[:900]
            logger.warning(
                "Scene %d image prompt still rejected after repair; grounded "
                "from the line's own words:\n    was: %s\n    now: %s",
                number, (scene.visual_prompt or "(empty)")[:120], fallback[:120])
            scene.visual_prompt = fallback

    def _validate_package(self, package, model: str = "", niche: Optional[str] = None,
                          topic_text: str = ""):
        """Check the single response against everything the prompt asked for.

        No second call. Every rule here is stated in master_pipeline.md, so a
        response that breaks one means the model did not follow the brief:
        patching it here with more calls is what produced scripts that drifted
        off the topic, and placeholder art on top. Failing loudly says which
        rule was missed, and the topic can be retried or pointed at another
        model.

        When it does fail, the scenes concerned are printed. A rejection used
        to leave only the scene numbers, and nothing else: whether the gate had
        caught a real failure or was itself wrong could not be told from the
        log, so a misfiring rule and a weak model looked identical.
        """
        problems = []

        scenes = package.scenes
        if len(scenes) < MIN_SCENES:
            problems.append(f"{len(scenes)} scenes, {MIN_SCENES} required")

        thin = [s.scene_number for s in scenes
                if word_count(s.narration) < MIN_SCRIPT_SENTENCE]
        if thin:
            problems.append(f"scenes {thin} have fewer than {MIN_SCRIPT_SENTENCE} spoken words")

        words = script_word_count(package)
        if words < MIN_SCRIPT_WORDS:
            problems.append(f"{words} spoken words, {MIN_SCRIPT_WORDS} required")

        repeated = [n for n, _ in _duplicate_narrations(scenes)]
        if repeated:
            problems.append(f"scenes {repeated} repeat an earlier line")

        # The rewrite pass above removes this shape when it can. Whatever it
        # could not remove is still banned: the alternative is shipping a line
        # that spends its whole breath on an unnamed crowd.
        crowd = [s.scene_number for s in scenes if crowd_opinion(s.narration)]
        if crowd:
            problems.append(
                f"scenes {crowd} report what 'people think' instead of the fact")
            for s in scenes:
                if s.scene_number in crowd:
                    logger.warning(
                        "  crowd framing in scene %d: %s",
                        s.scene_number, s.narration[:150])

        no_prompt = [s.scene_number for s in scenes if not s.visual_prompt]
        if no_prompt:
            problems.append(f"scenes {no_prompt} have no image prompt")

        echoed = [s.scene_number for s in scenes
                  if s.visual_prompt and visual_is_echo(s.narration, s.visual_prompt)]
        if echoed:
            problems.append(f"scenes {echoed} copied their narration into the image prompt")

        off_topic = [s.scene_number for s in scenes
                     if s.visual_prompt and not visual_is_echo(s.narration, s.visual_prompt)
                     and visual_is_unrelated(s.narration, s.visual_prompt)]
        if off_topic:
            problems.append(f"scenes {off_topic} have image prompts unrelated to their line")
            # Print the offending pair. Without it the log names scene numbers
            # and nothing else, so whether the gate caught a real failure or is
            # itself misfiring cannot be told apart -- which is how a gate that
            # fires on every topic looks from the outside like a bad model.
            for s in scenes:
                if s.scene_number in off_topic:
                    logger.warning(
                        "  unrelated scene %d\n"
                        "    narration: %s\n"
                        "    prompt   : %s",
                        s.scene_number, s.narration[:150], s.visual_prompt[:150])

        repeats = [n for n, _ in _duplicate_scenes(scenes)]
        if repeats:
            problems.append(f"scenes {repeats} repeat an earlier image prompt")

        if problems:
            who = f" from {model}" if model else ""
            # An off-topic picture is a model-quality signal, and the fix is a
            # different model. That used to kill the topic here on the theory
            # that a model which wrote the wrong subject would write it again
            # -- but that reasoning is about re-asking the same model, and the
            # chain now holds several distinct ones. So this is transient, and
            # _do_script walks to the next model; only when every link has had
            # its turn does the topic fail, naming the models that were tried.
            off_topic_only = all("unrelated" in p for p in problems)
            advice = ("no model on the chain met the brief; pin a different "
                      "model for this topic" if off_topic_only
                      else "retry, or pin a different model for this topic")
            raise StageError(
                "One-call script did not meet the brief" + who + ": "
                + "; ".join(problems) + f". {advice}.",
                transient=True, advice=advice,
            )
        logger.info(
            "Single call OK: %d scenes, %d words, all prompts on-topic",
            len(scenes), words)
        opening = scenes[0].narration if scenes else ""
        if opening_is_skippable(opening):
            # Not fatal: a weak opening is a retention problem, not a broken
            # script, and failing the topic would throw away a finished one.
            logger.warning(
                "WEAK OPENING (likely to be scrolled past): %s", opening[:90])
        else:
            logger.info("Strong opening: %s", opening[:90])

    @staticmethod
    def _parse_package_json(raw: str) -> dict:
        """Turn whatever the model returned into a package dict.

        A response is not always the clean object the prompt asked for. The
        shapes that actually arrive: the object itself, a bare array of
        scenes, the object wrapped in an envelope key, JSON inside a markdown
        fence with prose around it, near-JSON with unquoted keys or trailing
        commas, and a payload the token limit cut off part-way through. Each
        is recovered here so a topic is not lost to something the model
        cannot control. Anything genuinely unusable names the shape it got.
        """
        text = (raw or "").strip()
        if not text:
            raise ValueError("LLM returned an empty response")

        data = _loads_relaxed(text)
        if data is None:
            raise ValueError(
                f"LLM did not return a JSON object (got {text[:80]!r})")

        if isinstance(data, list):
            # A bare array of scene objects is a common shape; wrap it.
            return {"scenes": data}
        if not isinstance(data, dict):
            raise ValueError(
                f"LLM returned {type(data).__name__}, not a JSON object "
                f"({text[:80]!r})")
        return _unwrap_scenes(data)

    def fanout_scene_jobs(self, topic_id: str, scenes):
        # The engines that draw their own scenes get no image stage: it would
        # only need ComfyUI for nothing. Script + TTS still come from the
        # shared pipeline, exactly like every other engine.
        topic = self.repo.get_topic(topic_id)
        needs_images = engine_needs_images(
            getattr(topic, "rendering_engine", None))
        for scene in scenes:
            scene_data = scene.model_dump() if hasattr(scene, "model_dump") else scene
            if needs_images:
                self.repo.add_job("generate_images", topic_id, {"scene": scene_data})
            self.repo.add_job("generate_tts", topic_id, {"scene": scene_data})

    async def _do_images(self, topic_id: str, data: dict):
        scene = data["scene"]
        topic = self.repo.get_topic(topic_id)
        style = load_style_bible(topic.niche)
        base_seed = self.comfy._deterministic_seed(topic_id, scene["scene_number"])
        # Retries carry a random nonce so a bad image is never regenerated
        # bit-identical; first runs stay deterministic for reproducibility.
        seed = (base_seed + int(data.get("seed_nonce") or 0)) % 0xFFFFFFFF
        
        topic = self.repo.get_topic(topic_id)
        image_dir = self.topic_dir(topic) / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        
        manual_prompt = scene.get("manual_style_prompt")
        refs = getattr(topic, "reference_images", None) or []
        reference_image = refs[0] if refs and Path(refs[0]).exists() else None

        # One picture per output SHAPE, not one per topic.
        #
        # A topic that asks for a reel and a square was generating only 9:16,
        # because the largest aspect won and the square video was then a crop
        # of a composition the model was never asked to draw. Each distinct
        # shape is drawn separately, and each platform is rendered from the one
        # that matches it.
        shapes = distinct_shapes(topic.platforms)
        if len(shapes) <= 1:
            shapes = [(DEFAULT_SHAPE, resolve_profile(
                topic.platforms, getattr(topic, "quality", None)))]
        else:
            shapes = [(name, resolve_profile_for_shape(
                name, getattr(topic, "quality", None)))
                for name in shapes]

        image_path = None
        alt_images = {}
        for shape_name, profile in shapes:
            suffix = "" if shape_name == DEFAULT_SHAPE else f"_{shape_name}"
            path = await self.comfy.generate(
                scene["visual_prompt"],
                # The same seed per shape, so the subject stays the same picture
                # re-framed rather than a different scene.
                seed,
                style,
                image_dir,
                f"scene_{scene['scene_number']:02d}{suffix}",
                manual_prompt_override=manual_prompt,
                cancel_check=lambda: self._cancel_requested(topic_id),
                profile=profile,
                reference_image=reference_image,
                scene_text=scene.get("narration") or "",
            )
            if shape_name == DEFAULT_SHAPE:
                image_path = path
            else:
                alt_images[shape_name] = path
            # Each shape is a separate picture, so each is staged; a reel with a
            # square alongside its 9:16 produces two files in the flat folder.
            await asyncio.to_thread(self._stage_image, path, topic_id)

        self.repo.update_scene_image(topic_id, scene["scene_number"],
                                     image_path, alt_images or None)
        
        await self._check_images_complete(topic_id)

    async def _do_tts(self, topic_id: str, data: dict):
        scene = data["scene"]
        topic = self.repo.get_topic(topic_id)
        output_path = self.topic_dir(topic) / "audio" / f"scene_{scene['scene_number']:02d}.wav"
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

    def _publish_for_upload(self, video_path: Path, niche: str | None = None) -> Path | None:
        """Put a finished video in the upload folder, grouped by niche.

        Everything a reel produces lives under output/<niche>/<topic-id>/ --
        images, audio, working subtitles, and the video. Uploading means finding
        the video in that pile, per platform, per topic. Grouping the finished
        reels by niche keeps each niche's set together -- science reels do not
        have to be sifted out of a pile of family ones -- while the filenames
        still carry the topic, so which reel it is stays obvious.

        The niche comes from the topic when the caller knows it, and is
        otherwise read back off the render path (output/<niche>/<topic-id>/),
        so a direct call without it still lands in the right folder.
        """
        src = Path(video_path)
        if niche is None:
            # .../<niche>/<topic-id>/<file>.mp4
            try:
                if src.parent.parent != src.parent:
                    niche = src.parent.parent.name
            except OSError:
                niche = None
        dest_dir = Path(settings.upload_dir) / (niche or "misc")
        return self._stage_flat(src, dest_dir)

    def _stage_image(self, image_path: Path | str, topic_id: str) -> Path | None:
        """Put a generated scene image in the flat folder for artwork.

        The topic id goes into the name. Scene images are named by ComfyUI as
        `<prefix>_<node>_<prefix>_<seed>.png` and only the first five digits of
        the seed are kept, so there are only 100000 distinct names per scene
        index across the whole library. Flattened under their own names, two
        topics would silently overwrite each other's pictures -- and unlike a
        video, whose name is the reel's title, nothing else in an image name
        says which topic it belongs to. Prefixing with the topic keeps the set
        complete and traceable back to its reel.
        """
        src = Path(image_path)
        if not src.name:
            return None
        prefix = (topic_id or "unknown").split("-")[0]
        return self._stage_flat(src, Path(settings.image_upload_dir),
                                f"{prefix}_{src.name}")

    def _stage_flat(self, src: Path, dest_dir: Path,
                    dest_name: str | None = None) -> Path | None:
        """Hard link a finished file into a flat folder, falling back to a copy.

        A hard link, not a copy: it is the same bytes on disk, so it costs
        nothing, and editing or deleting one name cannot damage the other.
        Where the filesystem will not link -- across volumes, or on FAT/exFAT
        -- it falls back to a copy, because a second copy is far better than no
        file in the folder the uploads come from.
        """
        try:
            if not src.exists():
                return None
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / (dest_name or src.name)
            if dest.exists():
                try:
                    dest.unlink()
                except OSError as e:
                    logger.warning(f"could not replace {dest.name}: {e}")
                    return dest if dest.exists() else None
            try:
                os.link(src, dest)
            except OSError:
                # Different volume, or a filesystem without links. Either way a
                # copy is the right answer.
                shutil.copy2(src, dest)
            return dest
        except Exception as e:
            # Never fail a render because the convenience folder could not be
            # written to. The file itself is already on disk.
            logger.warning(f"could not stage {src.name}: {e}")
            return None

    @staticmethod
    def _scene_image_for_shape(scene, shape: str) -> str:
        """The picture for a platform's shape, falling back to the 9:16 one.

        Older topics were only ever drawn at one aspect and have no alternates,
        so a missing entry is normal and the default is correct rather than an
        error to raise on. `remotion_pure` skips image generation entirely, so
        a scene can have no picture at all: "" (not null) is returned, which
        the Remotion CLI reads as "draw this scene from the script".
        """
        if shape == DEFAULT_SHAPE:
            return scene.image_path or ""
        alt = getattr(scene, "alt_images", None)
        if isinstance(alt, str):
            try:
                alt = json.loads(alt)
            except (TypeError, ValueError):
                alt = None
        if isinstance(alt, dict):
            path = alt.get(shape)
            if path and Path(path).exists():
                return path
        return scene.image_path or ""

    async def _do_render(self, topic_id: str, data: dict):
        topic = self.repo.get_topic(topic_id)
        scenes = self.repo.get_scenes(topic_id)
        style = load_style_bible(topic.niche)

        if not scenes:
            raise StageError(
                f"Topic {topic_id} has no scenes to render", transient=False,
                advice="the script stage produced no scenes; regenerate the script")

        # Check the assets before starting FFmpeg. A missing or empty input
        # makes ffmpeg fail with a line that does not name the real cause, and
        # the log's tail is where the cause is not. Naming the missing file
        # here is the difference between a fixable message and a mystery.
        #
        # Rendering engine is read first: the engines that draw their own
        # scenes have no ComfyUI image, so a missing one is not an error there.
        engine = getattr(topic, "rendering_engine", "comfyui") or "comfyui"
        require_images = engine_needs_images(engine)
        logger.info(f"Rendering topic {topic_id} with engine: {engine}")
        missing = []
        for s in scenes:
            checks = [("audio", s.audio_path)]
            if require_images:
                checks.append(("image", s.image_path))
            for label, path in checks:
                if not path or not Path(path).exists():
                    missing.append(f"scene {s.scene_number} {label}")
                    continue
                if Path(path).stat().st_size == 0:
                    missing.append(f"scene {s.scene_number} {label} is empty")
        if missing:
            raise StageError(
                "Cannot render: " + ", ".join(missing) + " missing or empty",
                transient=True,
                advice="these are generated per scene; the stage retries, "
                       "or delete the file to force a regeneration")

        with sqlite_connect(self.db_path) as conn:
            conn.execute("UPDATE topics SET status = 'rendering' WHERE id = ?", (topic_id,))

        for platform in topic.platforms:
            # Cancellation checkpoint between platform renders, so a cancel
            # stops the remaining encodes instead of finishing all of them.
            if self.queue.topic_cancelled(topic_id):
                logger.info(f"Render cancelled before platform '{platform}'")
                return
            output_path = self.topic_dir(topic) / self._final_filename(topic, platform)

            rendered = False
            if settings.video_gen_engine:
                # Opt-in motion clips (AnimateDiff / LTX / CogVideoX / Mochi).
                # Any failure falls back to the normal render engine so the
                # current static-image path is never lost.
                try:
                    await self._render_video_gen(topic, scenes, platform, output_path,
                                                 cancel_check=lambda: self._cancel_requested(topic_id))
                    rendered = True
                except Exception as e:
                    logger.warning(f"Video generation failed ({e}); using the normal render engine")
            if rendered:
                pass
            elif engine == "comfyui":
                await self._render_comfyui(topic, scenes, style, platform, output_path,
                                           cancel_check=lambda: self._cancel_requested(topic_id))
            elif engine == "comfyui_remotion":
                await self._render_remotion_cli(topic, scenes, platform, output_path,
                                                topic_id=topic_id,
                                                cancel_check=lambda: self._cancel_requested(topic_id))
            elif engine == "remotion":
                await self._render_remotion_cli(topic, scenes, platform, output_path,
                                                topic_id=topic_id,
                                                cancel_check=lambda: self._cancel_requested(topic_id))
            elif engine == "remotion_pure":
                await self._render_remotion_cli(topic, scenes, platform, output_path,
                                                topic_id=topic_id, pure=True,
                                                cancel_check=lambda: self._cancel_requested(topic_id))
            elif engine == "pillow":
                await self._render_pillow(topic, scenes, style, platform, output_path,
                                          cancel_check=lambda: self._cancel_requested(topic_id))
            elif engine == "moviepy":
                await self._render_moviepy(topic, scenes, style, platform, output_path,
                                           cancel_check=lambda: self._cancel_requested(topic_id))
            else:
                logger.warning(f"Unknown rendering engine '{engine}', falling back to comfyui")
                await self._render_comfyui(topic, scenes, style, platform, output_path,
                                           cancel_check=lambda: self._cancel_requested(topic_id))

            await asyncio.to_thread(self._publish_for_upload, output_path,
                                    getattr(topic, "niche", None))
            # Publish directly to platforms instead of via n8n.
            #
            # Two mappings matter here, and getting either wrong silently
            # skips a platform: the render platform names (a topic asks for
            # "facebook_reels") are not the publisher names ("facebook"),
            # and `get_channels` omits the token by design, so the real
            # credentials come from `get_channel_tokens`.
            try:
                publish_platforms = topic.platforms or ["facebook_reels"]
                for platform in publish_platforms:
                    client_key = PUBLISH_PLATFORM_ALIAS.get(platform, platform)
                    channels = self.repo.get_channels(client_key, active_only=True)
                    if not channels:
                        logger.warning(f"No active channel for {platform} "
                                       f"({client_key}), skipping publish")
                        continue
                    client_cls = CLIENTS.get(client_key)
                    if not client_cls:
                        logger.warning(f"No publisher for {client_key}")
                        continue
                    extra: dict = {}
                    if client_key == "instagram":
                        extra = self._instagram_media(topic_id, output_path)
                    for channel in channels:
                        tokens = self.repo.get_channel_tokens(channel["id"])
                        if not tokens or not tokens.get("access_token"):
                            logger.warning(f"Channel {channel['label']} has no "
                                           f"token, skipping")
                            continue
                        if client_key == "youtube":
                            # YouTube authenticates as the OAuth *app*, and the
                            # channel's credentials live in the dict handed to
                            # publish(). Constructing it from the channel tokens
                            # -- as this loop used to -- put the access token in
                            # the client-id slot, so every automatic upload
                            # refreshed against a nonexistent client and Google
                            # rejected it. Manual publishes were always right,
                            # which is why only scheduled ones failed.
                            client = client_cls(settings.google_client_id,
                                                settings.google_client_secret)
                        else:
                            client = client_cls(tokens["access_token"],
                                                tokens.get("refresh_token") or "")
                        try:
                            result = await client.publish(
                                channel=tokens,
                                video_path=str(output_path),
                                title=topic.topic_text,
                                description=build_caption(topic, scenes) if scenes else topic.topic_text,
                                repo=self.repo,
                                **extra,
                            )
                        except Exception as e:
                            # One platform failing must not stop the others: a
                            # dead YouTube token used to abort the whole loop,
                            # so the Facebook post that came after it never ran.
                            self.repo.set_channel_error(channel["id"], str(e))
                            logger.warning(f"Publish to {client_key} "
                                           f"({channel['label']}) failed: {e}")
                            continue
                        self.repo.set_channel_error(channel["id"], None)
                        logger.info(f"Published to {client_key} ({channel['label']}): {result.remote_id}")
            except Exception as e:
                logger.warning(f"Direct publish failed for {topic_id}: {e}")

        # Cover thumbnail (first scene image + topic title)
        try:
            cover_builder = FFmpegBuilder(style, topic.platforms[0] if topic.platforms else "tiktok")
            first_image = scenes[0].image_path if scenes else None
            if first_image:
                await asyncio.to_thread(
                    cover_builder.render_cover, first_image,
                    topic.topic_text[:80], str(self.topic_dir(topic) / "cover.jpg"))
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
            # error_message is cleared on success. It is written when a stage
            # fails and nothing was clearing it afterwards, so a topic that
            # failed once and was then retried successfully kept showing the
            # old red error next to status=done -- the page reading as though
            # something were still wrong with a finished reel.
            conn.execute(
                "UPDATE topics SET status = 'done', output_path = ?, "
                "error_message = NULL, completed_at = CURRENT_TIMESTAMP WHERE id = ?",
                (topic_id, topic_id))

        self.repo.increment_completed_topic(topic.niche)

        # Localization (opt-in): queue one LOCALIZE job after a finished render.
        if settings.translation_enabled:
            self._maybe_enqueue_localize(topic_id)

    # ------------------------------------------------------------------
    # Rendering engines
    # ------------------------------------------------------------------

    def _build_render_inputs(self, topic, scenes, platform: str) -> List[SceneInput]:
        """SceneInput list for FFmpegBuilder from DB scenes, for one platform."""
        override = CAPTION_OVERRIDE.get(getattr(topic, "caption_position", "mixed") or "mixed")
        shape = shape_of(platform)
        return [
            SceneInput(
                image_path=self._scene_image_for_shape(s, shape),
                audio_path=s.audio_path,
                caption_text=s.narration_text,
                duration=s.duration_seconds,
                transition=s.transition_type,
                caption_position=override or s.caption_position,
                word_timestamps=s.word_timestamps,
            )
            for s in scenes
        ]

    async def _render_comfyui(self, topic, scenes, style, platform: str,
                              output_path: Path, cancel_check=None) -> str:
        """Original pipeline: ComfyUI images through FFmpegBuilder."""
        scene_inputs = self._build_render_inputs(topic, scenes, platform)
        builder = FFmpegBuilder(style, platform)
        await asyncio.to_thread(
            builder.render, scene_inputs, str(output_path),
            music_path=self._pick_music(topic.niche),
            caption_mode=getattr(topic, "caption_mode", "word") or "word",
            cancel_check=cancel_check)
        return str(output_path)

    async def _render_pillow(self, topic, scenes, style, platform: str,
                             output_path: Path, cancel_check=None) -> str:
        """Pillow engine: draws every frame in Python, encodes with FFmpeg.

        No ComfyUI and no image files: the script's `visual_spec` is the scene
        description, Pillow draws it, NumPy supplies the animated glow and the
        progress ring, and FFmpeg does the NVENC encode.
        """
        from src.video.pillow_renderer import (PillowRenderer, PillowScene,
                                               SceneStyle, DEFAULT_PALETTE,
                                               _hex_to_rgb)
        from src.video.pillow_spec import parse_visual_spec, spec_has_content

        shape = shape_of(platform)
        # The topic-level position (top/middle/bottom); "mixed" keeps the
        # per-scene AI choice. Read here, not per scene, so every engine
        # honours the same setting the topic page offers.
        override = CAPTION_OVERRIDE.get(
            getattr(topic, "caption_position", "mixed") or "mixed")
        typo = style.get("typography", {}) if isinstance(style, dict) else {}
        colors = typo.get("colors", {}) if isinstance(typo, dict) else {}
        v = style.get("visual_identity", {}) if isinstance(style, dict) else {}
        palette_bg = ((v.get("palette") or {}).get("background")
                      if isinstance(v, dict) else None) or colors.get("primary") or "#08111F"

        pal = dict(DEFAULT_PALETTE)
        pal["accent"] = _hex_to_rgb(colors.get("accent") or "#F39C12")
        pal["primary"] = _hex_to_rgb(colors.get("primary") or "#FFFFFF")
        pal["secondary"] = _hex_to_rgb(colors.get("secondary") or "#E8F4FD")
        pal["background"] = _hex_to_rgb(palette_bg)

        scene_style = SceneStyle(
            palette=pal,
            font_size=float(typo.get("font_size", 84) or 84),
            line_font_scale=float(typo.get("line_font_scale", 0.7) or 0.7),
            min_font_size=float(typo.get("min_font_size", 46) or 46),
            max_caption_lines=int(typo.get("max_caption_lines", 4) or 4),
            stroke_width=float((typo.get("stroke") or {}).get("width", 3) or 3),
            stroke_color=_hex_to_rgb((typo.get("stroke") or {}).get("color", "#000000")),
            letter_spacing=float(typo.get("letter_spacing", 0) or 0),
            bold=bool(typo.get("bold", True)),
        )

        # The spec comes from the script; when it is missing the scene still
        # renders, because the shapes below are drawn from the spec's own
        # defaults rather than from a picture file.
        pscenes = []
        for s in scenes:
            raw = self._scene_visual_spec(s)
            spec = parse_visual_spec(raw)
            if not spec_has_content(spec):
                # No spec: fall back to the derived diagram vocabulary the
                # same way the Remotion path does, so the reel still renders.
                spec = parse_visual_spec(_fallback_spec(s))
            pscenes.append(PillowScene(
                scene_number=s.scene_number,
                narration=s.narration_text or "",
                duration=float(s.duration_seconds or 4),
                image_path=None,
                visual_spec={
                    "background": {"type": spec.background.type,
                                   "hue": spec.background.hue,
                                   "color": spec.background.color},
                    "elements": [el.__dict__ for el in spec.elements],
                },
                caption_position=override or s.caption_position or "center",
                word_timestamps=s.word_timestamps or [],
                scene_type=getattr(s, "scene_type", "fact"),
            ))

        renderer = PillowRenderer(
            width=platform_size(shape)[0],
            height=platform_size(shape)[1],
            fps=int(getattr(settings, "fps", 30) or 30),
            style=scene_style,
            encoder=(getattr(settings, "encoder", "auto") or "auto"),
            cancel_check=cancel_check,
        )
        await asyncio.to_thread(renderer.render, pscenes, str(output_path),
                                 self._pick_music(getattr(topic, "niche", "")),
                                 None,
                                 self._music_db(style))
        return str(output_path)

    async def _render_moviepy(self, topic, scenes, style, platform: str,
                               output_path: Path, cancel_check=None) -> str:
        """MoviePy engine: clip composition, encoded with FFmpeg."""
        scene_inputs = self._build_render_inputs(topic, scenes, platform)
        builder = FFmpegBuilder(style, platform)
        await asyncio.to_thread(
            builder.render, scene_inputs, str(output_path),
            music_path=self._pick_music(topic.niche),
            caption_mode=getattr(topic, "caption_mode", "word") or "word",
            cancel_check=cancel_check)
        return str(output_path)

    @staticmethod
    def _remotion_runner() -> List[str]:
        """Command to invoke the Remotion CLI.

        `npx` is `npx.cmd` on Windows, and asyncio's process spawn resolves
        executables by name only through the shell: handing it the bare string
        "npx" fails with WinError 2. The resolved path is spawned directly --
        NOT through `cmd /c`, because this install lives under "Program Files"
        and cmd.exe splits an unquoted path on its spaces. subprocess quotes
        argv entries itself, so the space in that path is safe as-is.
        """
        from shutil import which
        override = getattr(settings, "remotion_npx", None)
        npx = (which(override) if override else None) or which("npx") or which("pnpm")
        if not npx:
            # Last resort: let the shell resolve it on POSIX, and fail with a
            # message that names the cause on Windows.
            return ["npx", "tsx", "scripts/render.ts"]
        return [npx, "tsx", "scripts/render.ts"]

    @staticmethod
    def _scene_visual_spec(scene) -> Optional[dict]:
        """The scene's `visual_spec` as written by the script model.

        The repository returns it already decoded from JSON; anything that is
        not an object is dropped so one malformed scene cannot break a render.
        """
        spec = getattr(scene, "visual_spec", None)
        if isinstance(spec, dict):
            return spec
        if isinstance(spec, str):
            try:
                parsed = json.loads(spec)
            except (ValueError, TypeError):
                return None
            return parsed if isinstance(parsed, dict) else None
        return None

    @staticmethod
    def _fallback_spec(scene) -> dict:
        """A visual spec for a scene the script did not give one.

        Scripts written before the `visual_spec` field existed have nothing to
        draw from, and no renderer can invent the subject the line is about.
        What it can do is build a scene from what IS known -- the scene's own
        words and its position in the reel -- rather than stamp a fixed
        template on every scene.

        The generator is seeded from the narration, so:
          * two scenes with different lines get different shapes, positions,
            colours and motion, and
          * the same line always produces the same scene, on every render.

        Nothing here is a diagram: the shapes follow the words, and a scene
        whose line says a number gets a counted element, one that says
        something moves gets a drifting one.
        """
        narration = getattr(scene, "narration_text", "") or ""
        number = getattr(scene, "scene_number", 1) or 1
        kind = (getattr(scene, "scene_type", None) or "").lower()

        # A stable seed from the words themselves, so it is unique per scene
        # yet identical on every re-render.
        seed = 0
        for ch in f"{number}|{kind}|{narration}":
            seed = (seed * 31 + ord(ch)) & 0x7FFFFFFF

        def r(i: int) -> float:
            x = math.sin((seed + i * 977) * 12.9898) * 43758.5453
            return x - math.floor(x)

        def pick(items, i: int):
            return items[int(r(i) * len(items)) % len(items)]

        # The line's own weight decides how busy the frame is: a long line
        # earns more elements than a three-word hook.
        words = len(narration.split())
        n_el = 3 if words < 6 else (4 if words < 14 else 5)

        shapes = ["ring", "blob", "circle", "dot", "bar", "arc", "triangle",
                  "line", "ring", "blob"]
        if kind == "cta":
            shapes = ["triangle", "ring", "bar", "circle"]
        motions = ["pulse", "spin", "drift", "bob", "orbit", "sweep"]
        spreads = ["circle", "horizontal", "arc", "diagonal", "grid"]
        colors = ["accent", "secondary", "primary"]
        bg_types = ["gradient", "radial", "solid"]

        elements: list = []
        for i in range(n_el):
            shape = pick(shapes, i)
            el = {
                "shape": shape,
                "x": round(0.5 + (r(i * 7 + 1) - 0.5) * 0.3, 3),
                "y": round(0.34 + (r(i * 7 + 2) - 0.5) * 0.2, 3),
                "size": round(0.12 + r(i * 7 + 3) * 0.2, 3),
                "color": pick(colors, i * 3 + 5),
                "motion": pick(motions, i * 3 + 9),
                "speed": round(0.6 + r(i * 7 + 4) * 1.4, 2),
                "delay": round(r(i * 7 + 5) * 0.8, 2),
                "opacity": round(0.55 + r(i * 7 + 6) * 0.4, 2),
            }
            if shape in ("bar", "rect"):
                el["w"] = round(0.2 + r(i * 7 + 11) * 0.45, 3)
                el["h"] = round(0.03 + r(i * 7 + 12) * 0.05, 3)
            if shape == "line":
                el["w"] = round(0.2 + r(i * 7 + 13) * 0.4, 3)
            if shape == "ring" and i == 0:
                # One element the numbers can land on, so a scene with a real
                # figure in its line shows that figure rather than a generic dot.
                el["progress"] = 1.0
                el["thickness"] = 0.008
            if shape in ("circle", "dot", "ring", "blob") and r(i * 7 + 14) > 0.55:
                el["count"] = int(2 + r(i * 7 + 15) * 6)
                el["spread"] = pick(spreads, i * 3 + 21)
            elements.append(el)

        # A number spoken in the line becomes the counted headline; without
        # one the scene number stands in, so the frame still says which line
        # it is.
        m = re.search(r"\d[\d,]*", narration)
        headline = m.group(0).replace(",", "") if m else str(number)
        elements.append({
            "shape": "text", "text": headline, "x": 0.5,
            "y": round(0.56 + r(90) * 0.08, 3), "size": 0.1,
            "color": "primary", "textSize": "lg", "motion": "count",
            "value": float(re.sub(r"[^\d.]", "", headline) or number),
        })
        return {"background": {"type": pick(bg_types, 3),
                               "hue": round(r(4) * 360)},
                "elements": elements}

    async def _render_remotion_cli(self, topic, scenes, platform: str,
                                   output_path: Path, topic_id: str,
                                   pure: bool = False,
                                   cancel_check=None) -> str:
        """Render one platform video through the Remotion CLI.

        Builds the ProductionPackage JSON from the DB scenes (image, audio,
        narration, word_timestamps, duration, transition, caption position),
        writes it next to the topic's media, then runs the Remotion render
        script in the sibling `AI REEL REMOTION` project. `pure` asks the
        composition to draw its own scenes rather than use ComfyUI images.
        """
        remotion_dir = Path(getattr(settings, "remotion_dir",
                                    "H:/AI REEL REMOTION"))
        if not (remotion_dir / "package.json").exists():
            raise StageError(
                f"Remotion project not found at {remotion_dir}",
                transient=False,
                advice="set remotion_dir in .env to the 'AI REEL REMOTION' checkout")

        override = CAPTION_OVERRIDE.get(
            getattr(topic, "caption_position", "mixed") or "mixed")
        shape = shape_of(platform)
        package = {
            "niche": getattr(topic, "niche", "science"),
            "platform": platform,
            "caption_mode": (getattr(topic, "caption_mode", "karaoke") or "karaoke").lower(),
            "research": {},
            "script": {},
            "metadata": {
                "title": getattr(topic, "topic_text", ""),
                "topic_id": topic_id,
                "pure_mode": pure,
            },
            "music_path": self._pick_music(getattr(topic, "niche", "")),
            "scenes": [
                {
                    "scene_number": s.scene_number,
                    "type": getattr(s, "scene_type", "fact"),
                    "image_path": self._scene_image_for_shape(s, shape),
                    "audio_path": s.audio_path,
                    "narration": s.narration_text,
                    "duration_seconds": s.duration_seconds,
                    "transition": s.transition_type,
                    "caption_position": override or s.caption_position,
                    "word_timestamps": s.word_timestamps or [],
                    # The scene the script model composed. `remotion_pure`
                    # draws exactly this; the field is harmless elsewhere.
                    "visual_spec": self._scene_visual_spec(s),
                }
                for s in scenes
            ],
        }

        topic_dir = self.topic_dir(topic)
        topic_dir.mkdir(parents=True, exist_ok=True)
        script_path = topic_dir / f"_remotion-{platform}.json"
        script_path.write_text(json.dumps(package, ensure_ascii=False),
                                encoding="utf-8")

        # Encode to a temp name and rename on success: a cancelled or crashed
        # render must never leave a partial final_*.mp4 the outputs probe
        # would mistake for a finished video.
        tmp_dir = output_path.parent / "_remotion-partial"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_out = tmp_dir / output_path.name

        cmd = self._remotion_runner() + [
            f"--script={script_path}",
            f"--platform={platform}",
            f"--output={tmp_out}",
        ]
        if pure:
            cmd.append("--pure")

        logger.info(f"Remotion render for {topic_id} [{platform}]: {' '.join(cmd)}")
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(remotion_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            **_silent_spawn_kwargs())

        async def _watch_cancel() -> None:
            while proc.returncode is None:
                if cancel_check is not None and cancel_check():
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    return
                await asyncio.sleep(1.0)

        watcher = asyncio.create_task(_watch_cancel())
        try:
            timeout = float(getattr(settings, "remotion_timeout_s", 1800.0))
            raw_log, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            raise StageError(
                f"Remotion render timed out for {topic_id} [{platform}]",
                transient=True,
                advice="the render exceeded remotion_timeout_s; retry, or "
                        "check the Remotion project for a stuck Chromium")
        finally:
            watcher.cancel()

        log_tail = (raw_log or b"").decode("utf-8", "replace")[-2000:]
        if cancel_check is not None and cancel_check():
            raise JobCancelled(f"Remotion render cancelled for {topic_id} [{platform}]")
        if proc.returncode != 0:
            raise StageError(
                f"Remotion render failed for {topic_id} [{platform}] "
                f"(exit {proc.returncode}): {log_tail[-500:]}",
                transient=True,
                advice="transient Remotion/Chromium failures requeue; see "
                        "the Remotion log above for the cause")

        if tmp_out.exists():
            tmp_out.replace(output_path)
            try:
                tmp_dir.rmdir()
            except OSError:
                pass
        elif not output_path.exists():
            raise StageError(
                f"Remotion CLI exited 0 but produced no video for {topic_id} "
                f"[{platform}]",
                transient=True,
                advice="check the Remotion project output path handling")

        logger.info(f"Remotion render done for {topic_id} [{platform}]: {output_path.name}")
        return str(output_path)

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

    @staticmethod
    def _instagram_media(topic_id: str, video_path: Path,
                         cover: Path | None = None) -> dict:
        """Public URLs Meta's servers can fetch, or {} if none is configured.

        Instagram takes no upload: it is handed a URL and pulls the file
        itself, over public HTTPS. The tunnel app keeps PUBLIC_MEDIA_URL in
        .env equal to its current hostname, and that changes whenever the
        tunnel restarts -- so it is read per call instead of from the settings
        imported at worker start, which would need a restart mid-topic.
        """
        from src.utils.config import fresh_env_value, settings as _settings

        base = (fresh_env_value("PUBLIC_MEDIA_URL")
                or _settings.public_media_url or "").rstrip("/")
        if not base:
            logger.warning("Instagram needs a public https URL for the video; "
                           "PUBLIC_MEDIA_URL is not set (start the tunnel app)")
            return {}
        # A stable ASCII name, hard-linked beside the render. The rendered file
        # is named after the video title, and a title-derived URL with spaces
        # does not survive the tunnel: the API answers it correctly on
        # localhost, but the same path through cloudflared 404s. One fixed
        # name per topic also means re-publishing after a re-render cannot
        # hand Meta a URL for the previous cut.
        out_dir = Path(_settings.output_dir) / "_ig"
        out_dir.mkdir(parents=True, exist_ok=True)
        safe = out_dir / f"{topic_id}{video_path.suffix.lower() or '.mp4'}"
        try:
            if safe.stat().st_size != video_path.stat().st_size:
                safe.unlink()
        except OSError:
            pass
        if not safe.exists():
            try:
                os.link(video_path, safe)
            except OSError:
                shutil.copy2(video_path, safe)
        out = {"video_url": f"{base}/output/_ig/{safe.name}"}
        if cover is not None and Path(cover).exists():
            safe_cover = out_dir / f"{topic_id}.jpg"
            if not safe_cover.exists():
                try:
                    os.link(cover, safe_cover)
                except OSError:
                    shutil.copy2(cover, safe_cover)
            out["cover_url"] = f"{base}/output/_ig/{safe_cover.name}"
        return out

    async def _do_publish(self, topic_id: str, data: dict):
        from src.publish import rules
        from src.publish.clients import (CLIENTS, YouTubeClient, TikTokClient,
                                         PublishAuthError, PublishQuotaError)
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
        video_path = self._find_render_video(topic, platform)
        if video_path is None or not video_path.exists():
            raise FileNotFoundError(
                f"No rendered video for {topic_id} (expected something like "
                f"{self._final_filename(topic, platform)} in {self.topic_dir(topic)})")

        tags = self.PUBLISH_TAGS.get(platform, [])
        niche_tag = "#" + re.sub(r"[^a-z0-9]+", "", topic.niche.lower())
        title = (data.get("title") or topic.topic_text or "Untitled").strip()
        # A button press carries no caption, and a bare topic line is a weak
        # post. Fall back to the same caption the automatic path writes: the
        # hook, the payoff, a nudge and the niche tags.
        default_caption = (build_caption(topic, self.repo.get_scenes(topic_id))
                           or f"{topic.topic_text}\n\n{' '.join(tags + [niche_tag])}")
        description = (data.get("description") or default_caption).strip()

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
            kwargs.update(self._instagram_media(topic_id, video_path,
                                                cover=self.topic_dir(topic) / "cover.jpg"))

        try:
            result = await client.publish(channel, str(video_path), title, description,
                                          repo=self.repo,
                                          cancel_check=lambda: self._cancel_requested(topic_id),
                                          **kwargs)
        except PublishAuthError as e:
            # A dead refresh token is permanent: three attempts all fail the
            # same way, and the only fix is a reconnect. Say that on the
            # channel (the Channels page shows it) and on the topic, and skip
            # the retries.
            self.repo.set_channel_error(channel["id"], str(e))
            self.repo.update_publication(publication_id, "failed", error=str(e))
            raise StageError(
                f"{platform} publish needs a reconnect: {e}",
                transient=False,
                advice="Open Channels and connect the account again; then retry the publish.")
        except PublishQuotaError as e:
            # Not a failure of the video or the token: the API allowance for
            # the day is gone. Retrying in six seconds cannot help, and the
            # channel is fine, so the channel error is left untouched.
            self.repo.update_publication(publication_id, "failed", error=str(e))
            raise StageError(str(e), transient=False,
                             advice="Publish this video again after the quota resets.")
        except Exception as e:
            self.repo.set_channel_error(channel["id"], str(e))
            self.repo.update_publication(publication_id, "failed", error=str(e))
            raise
        self.repo.update_publication(publication_id, "posted",
                                     remote_id=result.remote_id, remote_url=result.remote_url)
        self.repo.set_channel_error(channel["id"], None)
        # The reel is now actually on the platform, so the "uploaded" tick the
        # person would otherwise have to set by hand belongs to it. Without
        # this the topic read as un-posted forever after a successful
        # automatic upload, which is the one state the tick exists to report.
        self.repo.set_uploaded(topic_id, True)
        # A publish retried after a reconnect must not leave the topic reading
        # "failed": the red error is about credentials that have just been
        # replaced, and the video is live. Only 'failed' is touched, so a
        # render or script failure elsewhere in the topic keeps its own state.
        with sqlite_connect(self.db_path) as conn:
            conn.execute(
                "UPDATE topics SET status = 'done', error_message = NULL, "
                "completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP) "
                "WHERE id = ? AND status = 'failed'", (topic_id,))
        logger.info(f"Posted {topic_id} to {platform}: {result.remote_url or result.remote_id}")

    async def _maybe_enqueue_render(self, topic_id: str):
        """Enqueue the render job once every scene has what this engine needs.

        Called after each image/TTS completion. Guarded against double
        enqueue: skips if a render job is already waiting/active, or if the
        topic already finished/failed.

        `remotion_pure` and `pillow` need no images -- their scenes are drawn
        from the script -- so only the voiceover has to land there. Reading
        the gate without that exemption is what left a Pillow topic talking
        forever with nothing queued.
        """
        scenes = self.repo.get_scenes(topic_id)
        if not scenes:
            return
        topic = self.repo.get_topic(topic_id)
        if engine_needs_images(getattr(topic, "rendering_engine", None)):
            ready = all(s.image_path and s.audio_path for s in scenes)
        else:
            ready = all(s.audio_path for s in scenes)
        if not ready:
            return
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

    def _maybe_enqueue_localize(self, topic_id: str) -> None:
        """Queue a LOCALIZE job once for a finished topic."""
        with sqlite_connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT id FROM job_queue WHERE topic_id = ? AND job_type = ? "
                "AND status IN ('waiting', 'active')",
                (topic_id, JobType.LOCALIZE.value)).fetchone()
        if row:
            return
        self.queue.add_job(JobType.LOCALIZE.value, topic_id, {})

    async def _do_localize(self, topic_id: str, data: dict):
        """Translate narration into TARGET_LANGUAGES and save JSON per language.

        Opt-in: runs only when translation_enabled is true. A failure is logged
        and never marks the finished topic as failed.
        """
        from src.i18n.translator import create_translator
        topic = self.repo.get_topic(topic_id)
        if not topic:
            return
        languages = [x.strip() for x in (settings.target_languages or "").split(",")
                     if x.strip()]
        if not languages:
            logger.warning("Localization is enabled but TARGET_LANGUAGES is empty")
            return
        scenes = self.repo.get_scenes(topic_id)
        try:
            translator = create_translator(engine=settings.translation_engine)
        except Exception as e:
            logger.warning(f"Localization skipped: {e}")
            return
        out_dir = self.topic_dir(topic) / "localizations"
        out_dir.mkdir(parents=True, exist_ok=True)
        for lang in languages:
            rows = []
            for s in scenes:
                text = (getattr(s, "narration_text", "") or
                        getattr(s, "narration", "") or "")
                try:
                    translated = await translator.atranslate_text(text, lang)
                except Exception as e:
                    logger.warning(
                        f"Localization {lang} failed for topic {topic_id}: {e}")
                    rows = []
                    break
                rows.append({"scene": s.scene_number, "text": translated})
            if rows:
                dest = out_dir / f"{lang}.json"
                dest.write_text(json.dumps(rows, ensure_ascii=False, indent=2),
                                encoding="utf-8")
                logger.info(f"Localized {topic_id} into {lang}: {dest}")

    async def _render_video_gen(self, topic, scenes, platform, output_path,
                                cancel_check=None):
        """Render a reel from generated motion clips instead of stills.

        Opt-in through settings.video_gen_engine. The caller falls back to the
        normal engine if this raises.
        """
        from src.video.video_gen_renderer import VideoGenRenderer
        engine = (settings.video_gen_engine or "").lower()
        if engine == "ltx":
            from src.video.ltx_client import LTXVideoClient as _Client
        elif engine == "cogvideox":
            from src.video.cogvideo_client import CogVideoXClient as _Client
        elif engine == "mochi":
            from src.video.mochi_client import MochiVideoClient as _Client
        elif engine == "animatediff":
            raise RuntimeError(
                "AnimateDiff runs through the ComfyUI workflow; set a renderer "
                "engine such as ltx, cogvideox or mochi")
        else:
            raise ValueError(f"Unknown video_gen_engine: {engine}")
        client = _Client(model_path=settings.video_gen_model_path)
        tdir = self.topic_dir(topic) / "video_gen"
        clips = []
        for s in scenes:
            if cancel_check is not None and cancel_check():
                return
            duration = float(getattr(s, "duration_seconds", 0) or 3.0)
            clip = tdir / f"scene_{s.scene_number:02d}.mp4"
            await client.generate(
                prompt=getattr(s, "visual_prompt", "") or getattr(s, "narration_text", "") or "",
                image=Path(s.image_path) if getattr(s, "image_path", None) else None,
                output=clip,
                duration=duration,
            )
            if clip.exists():
                clips.append({"path": clip, "duration": duration})
        if not clips:
            raise RuntimeError("video generation produced no clips")
        width, height = platform_size(platform)
        renderer = VideoGenRenderer(width=width, height=height)
        await asyncio.to_thread(
            renderer.render, clips, [s.audio_path for s in scenes],
            output_path, None, cancel_check)
        return str(output_path)

    @staticmethod
    def _niche_dirname(niche: str) -> str:
        """Folder name for a niche, safe on every filesystem."""
        name = re.sub(r"[^0-9A-Za-z _.\-]", " ", niche or "")
        name = re.sub(r"\s+", " ", name).strip(" ._-").lower()
        return name or "general"

    def topic_dir(self, topic) -> Path:
        """Where a topic's media lives: output/<niche>/<topic-id>/.

        Grouped by niche so the output folder is browsable -- assets, audio and
        renders for a whole niche sit together instead of being scattered
        across folders named after UUIDs.
        """
        return (self.output_dir / self._niche_dirname(getattr(topic, "niche", ""))
                / topic.id)

    def _find_render_video(self, topic, platform: str) -> Optional[Path]:
        """The mp4 to publish for a topic, whatever platform it was drawn for.

        A topic asks for its output platforms by render name, and only one 9:16
        reel is ever encoded per topic -- facebook reuses the reels master. So
        publishing to Facebook must not require a file literally named after
        Facebook: that made every "Post to Facebook Reels" fail with
        "No rendered video" on a topic that had a finished reel sitting right
        there, simply because it had been rendered for instagram_reels.

        Order of preference: the exact platform file, then any reel-shaped
        name, then any mp4 in the topic folder, then the pre-niche-folder path.
        """
        tdir = self.topic_dir(topic)
        exact = tdir / self._final_filename(topic, platform)
        if exact.exists():
            return exact
        candidates = [
            *sorted(tdir.glob(f"*{platform}*.mp4")),
            # Reel-shaped names from any platform: facebook accepts any 9:16.
            *sorted(p for p in tdir.glob("*.mp4")
                    if any(k in p.name.lower()
                           for k in ("reels", "reel", "tiktok", "shorts", "9x16"))),
            *sorted(tdir.glob("final_*.mp4")),
            *sorted(tdir.glob("*.mp4")),
            # Renders from before the niche folders existed.
            *sorted(self.output_dir.joinpath(topic.id).glob("*.mp4")),
        ]
        return next((p for p in candidates if p.exists()), None)

    @staticmethod
    def _final_filename(topic, platform: str) -> str:
        """A final video's name, carrying the topic so it is recognisable in a
        file listing.

        It was `final_tiktok.mp4` in a folder named after a UUID, which meant
        every reel needed the database to identify. The topic's own words come
        first, then the platform, and the id stays as the suffix so a folder
        still maps back to its topic.
        """
        def clean(text: str, limit: int) -> str:
            # Windows forbids these in a file name, and a slash or colon would
            # turn the topic into a path.
            text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text or "")
            text = re.sub(r"\s+", " ", text).strip(" .")
            text = re.sub(r"[^0-9A-Za-z _.\-']", "", text)
            if len(text) > limit:
                words = text[:limit].split()
                # A name ending in "than" or "a" reads as a broken sentence, so
                # drop the dangling word rather than the whole tail.
                if len(words) > 1 and words[-1].lower() in {
                        "a", "an", "the", "and", "or", "but", "than", "that",
                        "this", "with", "for", "to", "of", "in", "on", "at",
                        "from", "by", "is", "are", "was", "were", "as"}:
                    words = words[:-1]
                text = " ".join(words) or text[:limit]
            return text.strip(" ._-") or "untitled"

        name = clean(getattr(topic, "topic_text", ""), 60)
        return f"{name} - {platform} - {topic.id[:8]}.mp4"

    def _pick_music(self, niche: str) -> Optional[str]:
        music_dir = self.music_dir / niche
        if music_dir.exists():
            files = list(music_dir.glob("*.mp3")) + list(music_dir.glob("*.wav"))
            if files:
                return str(random.choice(files))
        return None

    @staticmethod
    def _music_db(style) -> float:
        """Music bed gain from the style bible, for engines that mix in Python.

        One number per bible keeps FFmpeg, Pillow and Remotion in step; a
        track's own loudness decides how far it has to come down, so the value
        belongs with the niche, not hardcoded in a filter.
        """
        try:
            return float(((style.get("audio") or {}).get("volume") or {})
                         .get("music", -18))
        except (AttributeError, TypeError, ValueError):
            return -18.0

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
