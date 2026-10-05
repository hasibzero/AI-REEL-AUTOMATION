from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import json
import asyncio
import os
import hmac
import re
import logging
import uuid
from datetime import datetime
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent.parent.parent / ".env")
except ImportError:
    pass

from src.db.repository import TopicRepository, Topic, Scene
from src.db.sqlite_util import connect as sqlite_connect
from src.image_gen.profiles import NEGATIVE_TIER, QUALITY_TIERS

# The negative-prompt tier lives beside the others rather than inside
# QUALITY_TIERS, because it is not a size/step trade-off: it is the one setting
# that keeps negative conditioning alive, at a second UNet forward per step.
VALID_QUALITIES = sorted({*QUALITY_TIERS, "negative"})
from src.video.ffmpeg_builder import CAPTION_MODES, silent_spawn_kwargs
from src.style_bible.loader import build_comfy_prompt, build_mining_brief, load_style_bible
from src.publish.rules import RULES
from src.utils.config import settings

logger = logging.getLogger(__name__)

app = FastAPI(title="AI Reel API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Database path
DB_PATH = os.getenv("DB_PATH", "H:/AI REEL/data/topics.db")

# Pydantic models
class TopicCreate(BaseModel):
    niche: str
    topic_text: str
    platforms: List[str] = ["tiktok", "youtube_shorts", "instagram_reels"]
    caption_position: str = "bottom"  # top | middle | bottom | mixed (AI-varied)
    voice: Optional[str] = None
    require_approval: bool = False
    quality: str = "balanced"  # fast | balanced | high_detail
    caption_mode: str = "karaoke"  # karaoke (default) | word | sentence
    # "auto" follows the chain order; otherwise pin the model that writes this
    # topic. The script and the image prompts are one call, so one model does
    # both -- two selectors would suggest two models are involved.
    writing_model: str = "auto"

class TopicUpdate(BaseModel):
    status: Optional[str] = None
    error_message: Optional[str] = None

class StyleBibleUpdate(BaseModel):
    config: Dict[str, Any]

class SceneManualPromptUpdate(BaseModel):
    manual_style_prompt: Optional[str] = None

class TopicSettingsUpdate(BaseModel):
    caption_position: Optional[str] = None
    voice: Optional[str] = None
    quality: Optional[str] = None
    caption_mode: Optional[str] = None
    writing_model: Optional[str] = None
    # Accepted for older clients; both used to exist and now mean one thing.
    script_model_choice: Optional[str] = None
    prompt_model: Optional[str] = None

class SceneCaptionUpdate(BaseModel):
    caption_position: str

class ScheduleCreate(BaseModel):
    niche: str
    platforms: List[str] = ["tiktok"]
    caption_position: str = "middle"
    voice: Optional[str] = None
    require_approval: bool = False
    run_at: str = "09:00"
    videos_per_day: int = 1
    active: bool = True

class ScheduleUpdate(BaseModel):
    niche: Optional[str] = None
    platforms: Optional[List[str]] = None
    caption_position: Optional[str] = None
    voice: Optional[str] = None
    require_approval: Optional[bool] = None
    run_at: Optional[str] = None
    videos_per_day: Optional[int] = None
    active: Optional[bool] = None

class SuggestionGenerate(BaseModel):
    niche: str
    count: int = 10

class SuggestionUse(BaseModel):
    platforms: Optional[List[str]] = None
    caption_position: Optional[str] = None
    voice: Optional[str] = None
    require_approval: bool = False
    quality: str = "balanced"
    caption_mode: str = "karaoke"
    writing_model: str = "auto"

class ThumbnailRequest(BaseModel):
    text: Optional[str] = None
    scene_number: Optional[int] = None
    position: str = "top"  # top | middle | bottom
    style: str = "classic"  # classic | punch | outline

# Dependency
def get_repo():
    return TopicRepository(DB_PATH, output_dir=settings.output_dir)

# Simple SQLite-based job queue
def _ensure_queue_table(db: str):
    """Create job_queue if it is missing.

    Owned by the API because it is normally the first thing to touch the queue;
    the worker can start against a database that has no table yet. Both the
    duplicate check and the insert need it.
    """
    with sqlite_connect(db) as conn:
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


def enqueue_script_job(topic_id: str, niche: str, topic_text: str, platforms: List[str]):
    """Queue the script stage for a topic, without ever queueing it twice.

    Every caller -- create, retry, retry-stage, the scheduler, idea adoption --
    goes through here, so this is where the guard belongs.

    It used to insert unconditionally. Retrying a topic that had failed added a
    second script job, and the topic ended up with ten of them, each with three
    attempts: thirty calls to the LLM chain for one topic. That is what exhausted
    the rate limit, made every script fail in a second or two, and left the
    queue looking like it was scripting everything at once -- because a run that
    fails instantly hands the worker straight back to the next topic.

    A topic that already has a live script job now returns that job instead of
    adding another, and a cancelled one is revived rather than duplicated.
    """
    db = os.getenv("DB_PATH", "H:/AI REEL/data/topics.db")
    _ensure_queue_table(db)
    with sqlite_connect(db) as conn:
        live = conn.execute(
            "SELECT id, status FROM job_queue WHERE topic_id = ? AND job_type = 'script' "
            "AND status IN ('waiting', 'active') ORDER BY created_at ASC LIMIT 1",
            (topic_id,)).fetchone()
        if live:
            logger.info(
                "topic %s already has a live script job (%s, %s); not queueing another",
                topic_id[:8], live["id"][:8], live["status"])
            return live["id"]
        cancelled = conn.execute(
            "SELECT id FROM job_queue WHERE topic_id = ? AND job_type = 'script' "
            "AND status = 'cancelled' ORDER BY created_at DESC LIMIT 1",
            (topic_id,)).fetchone()
        if cancelled:
            # A cancel is a decision to put that job back on the queue, not to
            # write a second one beside it.
            conn.execute(
                "UPDATE job_queue SET status = 'waiting', error = NULL, "
                "attempts = 0, started_at = NULL, completed_at = NULL, "
                "cancel_requested = 0 WHERE id = ?", (cancelled["id"],))
            logger.info("revived cancelled script job %s for topic %s",
                        cancelled["id"][:8], topic_id[:8])
            return cancelled["id"]

    _insert_script_job(topic_id, niche, topic_text, platforms)


def _insert_script_job(topic_id: str, niche: str, topic_text: str, platforms: List[str]):
    """The unguarded insert, used only when no live job exists."""
    job_id = str(uuid.uuid4())
    payload = {
        "topic_id": topic_id,
        "niche": niche,
        "topic": topic_text,
        "platforms": platforms
    }
    with sqlite_connect(os.getenv("DB_PATH", "H:/AI REEL/data/topics.db")) as conn:
        conn.execute("""
            INSERT INTO job_queue (id, job_type, topic_id, payload, status, max_attempts)
            VALUES (?, 'script', ?, ?, 'waiting', 3)
        """, (str(uuid.uuid4()), topic_id, json.dumps(payload)))

# WebSocket connection manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        dead = []
        for connection in list(self.active_connections):
            try:
                await connection.send_json(message)
            except Exception:
                dead.append(connection)
        for c in dead:
            self.disconnect(c)
        return len(self.active_connections)

manager = ConnectionManager()

# Live updates. The worker writes to SQLite and never published anything, so the
# old broadcast path was dead. Poll a cheap change-token instead and push the
# real dashboard payload whenever it moves.
def _change_token() -> str:
    try:
        with sqlite_connect(settings.db_path) as conn:
            row = conn.execute(
                """
                SELECT
                  (SELECT COUNT(*) FROM topics) || ':' ||
                  (SELECT COUNT(*) FROM job_queue) || ':' ||
                  (SELECT COALESCE(SUM(attempts),0) FROM job_queue) AS token
                """
            ).fetchone()
            return row[0] if row else "0:0:0"
    except Exception:
        return "err"


async def _watch_changes():
    last = None
    while True:
        await asyncio.sleep(2)
        try:
            token = _change_token()
            if token != last:
                last = token
                if manager.active_connections:
                    repo = TopicRepository(settings.db_path)
                    payload = {
                        "type": "dashboard",
                        "overview": repo.get_dashboard_overview(),
                        "queue": repo.get_dashboard_queue(),
                        "activity": repo.get_dashboard_activity(8),
                        "workers": repo.get_worker_heartbeats(),
                    }
                    await manager.broadcast(payload)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug(f"watch loop error: {e}")


@app.on_event("startup")
async def _start_watcher():
    from src.utils.tokens import ensure_encryption_key
    try:
        if ensure_encryption_key("H:/AI REEL/.env"):
            logger.info("Generated TOKEN_ENCRYPTION_KEY for OAuth token storage")
    except Exception as e:
        logger.warning(f"Token encryption key setup failed: {e}")
    app.state.watcher = asyncio.create_task(_watch_changes())
    app.state.autopilot = asyncio.create_task(_autopilot_loop())


@app.on_event("shutdown")
async def _stop_watcher():
    for key in ("watcher", "autopilot"):
        task = getattr(app.state, key, None)
        if task:
            task.cancel()

# WebSocket
@app.websocket("/ws/topics")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        repo = TopicRepository(settings.db_path)
        await websocket.send_json({
            "type": "dashboard",
            "overview": repo.get_dashboard_overview(),
            "queue": repo.get_dashboard_queue(),
            "activity": repo.get_dashboard_activity(8),
            "workers": repo.get_worker_heartbeats(),
        })
        while True:
            await websocket.receive_text()  # keepalive
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        manager.disconnect(websocket)

# Topics API
@app.get("/api/topics")
async def list_topics(
    status: Optional[str] = None,
    niche: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    repo: TopicRepository = Depends(get_repo)
):
    topics = repo.get_topics(status=status, niche=niche, limit=limit, offset=offset)
    return {"topics": [t.__dict__ for t in topics], "total": len(topics)}

@app.post("/api/topics")
async def create_topic(topic: TopicCreate, repo: TopicRepository = Depends(get_repo)):
    if topic.caption_position not in ("top", "middle", "bottom", "mixed"):
        raise HTTPException(status_code=400, detail="caption_position must be top|middle|bottom|mixed")
    if topic.quality not in QUALITY_TIERS:
        raise HTTPException(status_code=400, detail=f"quality must be one of {VALID_QUALITIES}")
    if topic.caption_mode not in CAPTION_MODES:
        raise HTTPException(status_code=400, detail=f"caption_mode must be one of {CAPTION_MODES}")
    # "auto" means "whatever the launcher or the chain decided", so the session
    # defaults fill it in here. A topic pinned to a real model keeps it.
    writing_model = repo.resolve_default_writing_model(topic.writing_model)
    quality = repo.get_session_default(repo.DEFAULT_QUALITY) if topic.quality == "balanced" else topic.quality
    if quality not in QUALITY_TIERS:
        quality = topic.quality
    caption_mode = topic.caption_mode
    if caption_mode == "karaoke":
        caption_mode = (repo.get_session_default(repo.DEFAULT_CAPTION_MODE)
                        or caption_mode)
    if caption_mode not in CAPTION_MODES:
        caption_mode = topic.caption_mode
    topic_id = repo.create_topic(topic.niche, topic.topic_text, topic.platforms,
                                 topic.caption_position, topic.voice,
                                 topic.require_approval, quality=quality,
                                 caption_mode=caption_mode,
                                 writing_model=writing_model)
    
    # Enqueue script job to SQLite queue (replaces n8n webhook)
    try:
        enqueue_script_job(topic_id, topic.niche, topic.topic_text, topic.platforms)
        repo.update_topic_status(topic_id, "queued")
    except Exception as e:
        logger.error(f"Failed to enqueue script job: {e}")
        repo.update_topic_status(topic_id, "failed", error=str(e))
    
    return {"topic_id": topic_id, "status": "queued"}

@app.get("/api/topics/stats")
async def topic_stats(repo: TopicRepository = Depends(get_repo)):
    """Counts per status, for the filter chips."""
    return repo.get_topic_status_counts()


@app.get("/api/topics/{topic_id}")
async def get_topic(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    scenes = repo.get_scenes(topic_id)
    
    return {
        "topic": topic.__dict__,
        "scenes": [s.__dict__ for s in scenes]
    }

@app.post("/api/topics/{topic_id}/retry")
async def retry_topic(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    # Reset status and re-trigger via SQLite queue
    repo.update_topic_status(topic_id, "pending")
    
    try:
        enqueue_script_job(topic_id, topic.niche, topic.topic_text, topic.platforms)
        repo.update_topic_status(topic_id, "queued")
    except Exception as e:
        logger.error(f"Failed to enqueue retry job: {e}")
        repo.update_topic_status(topic_id, "failed", error=str(e))
    
    return {"topic_id": topic_id, "status": "queued"}

@app.delete("/api/topics/{topic_id}")
async def delete_topic(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    repo.update_topic_status(topic_id, "deleted")
    return {"topic_id": topic_id, "status": "deleted"}

@app.put("/api/topics/{topic_id}/settings")
async def update_topic_settings(
    topic_id: str,
    update: TopicSettingsUpdate,
    repo: TopicRepository = Depends(get_repo)
):
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if update.caption_position and update.caption_position not in ("top", "middle", "bottom", "mixed"):
        raise HTTPException(status_code=400, detail="caption_position must be top|middle|bottom|mixed")
    if update.quality and update.quality not in QUALITY_TIERS:
        raise HTTPException(status_code=400, detail=f"quality must be one of {VALID_QUALITIES}")
    if update.caption_mode and update.caption_mode not in CAPTION_MODES:
        raise HTTPException(status_code=400, detail=f"caption_mode must be one of {CAPTION_MODES}")
    if topic.status in ("rendering", "done"):
        raise HTTPException(status_code=409, detail="Too late to change settings: video already rendered")
    writing_model = update.writing_model or update.script_model_choice
    repo.update_topic_settings(topic_id, update.caption_position, update.voice,
                               update.quality, update.caption_mode,
                               writing_model)
    return {"topic_id": topic_id, "caption_position": update.caption_position,
            "voice": update.voice, "quality": update.quality,
            "caption_mode": update.caption_mode,
            "writing_model": writing_model}

@app.put("/api/topics/{topic_id}/scenes/{scene_number}/caption")
async def update_scene_caption(
    topic_id: str,
    scene_number: int,
    update: SceneCaptionUpdate,
    repo: TopicRepository = Depends(get_repo)
):
    scene = repo.get_scene(topic_id, scene_number)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    if update.caption_position not in ("center", "upper_third", "lower_third"):
        raise HTTPException(status_code=400, detail="caption_position must be center|upper_third|lower_third")
    repo.update_scene_caption(topic_id, scene_number, update.caption_position)
    return {"topic_id": topic_id, "scene_number": scene_number, "caption_position": update.caption_position}

@app.put("/api/topics/{topic_id}/scenes/{scene_number}/manual-prompt")
async def update_scene_manual_prompt(
    topic_id: str, 
    scene_number: int, 
    update: SceneManualPromptUpdate,
    repo: TopicRepository = Depends(get_repo)
):
    scene = repo.get_scene(topic_id, scene_number)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    
    with repo._conn() as conn:
        conn.execute("""
            UPDATE scenes SET manual_style_prompt = ? WHERE topic_id = ? AND scene_number = ?
        """, (update.manual_style_prompt, topic_id, scene_number))
    
    return {"topic_id": topic_id, "scene_number": scene_number, "manual_style_prompt": update.manual_style_prompt}

@app.delete("/api/topics/{topic_id}/scenes/{scene_number}")
async def delete_scene(topic_id: str, scene_number: int,
                       repo: TopicRepository = Depends(get_repo)):
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if topic.status == "rendering":
        raise HTTPException(status_code=409, detail="Cannot delete while rendering — cancel first")
    result = repo.delete_scene(topic_id, scene_number)
    if not result.get("deleted"):
        raise HTTPException(status_code=400 if result.get("error") else 404,
                            detail=result.get("error") or "Scene not found")
    return {"topic_id": topic_id, **result}

# ---------- Approval gate, stage retry, cost, export, references ----------

@app.post("/api/topics/{topic_id}/approve")
async def approve_topic(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if topic.status != "awaiting_approval":
        raise HTTPException(status_code=409, detail=f"Topic is '{topic.status}', not awaiting approval")
    jobs = repo.approve_topic(topic_id)
    return {"topic_id": topic_id, "status": "generating_images", "jobs_enqueued": jobs}


@app.post("/api/topics/{topic_id}/retry-stage/{stage}")
async def retry_stage(topic_id: str, stage: str, force: bool = False,
                      repo: TopicRepository = Depends(get_repo)):
    result = repo.retry_stage(topic_id, stage, force=force)
    if result.get("status") is None:
        raise HTTPException(status_code=404, detail="Topic not found")
    if result.get("error"):
        raise HTTPException(status_code=409, detail=result["error"])
    return {"topic_id": topic_id, **result}


@app.post("/api/topics/{topic_id}/scenes/{scene_number}/regenerate-image")
async def regenerate_scene_image(topic_id: str, scene_number: int,
                                 repo: TopicRepository = Depends(get_repo)):
    """Redo one scene's image with a fresh seed (old file removed first)."""
    import random as _random
    from pathlib import Path as _Path
    scene = repo.get_scene(topic_id, scene_number)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    if scene.image_path:
        try:
            if _Path(scene.image_path).is_file():
                _Path(scene.image_path).unlink()
        except OSError:
            pass
    payload = repo.scene_job_payload(scene)
    payload["seed_nonce"] = _random.randrange(1, 1_000_000_000)
    job_id = repo.add_job("generate_images", topic_id, payload)
    return {"topic_id": topic_id, "scene_number": scene_number, "job_id": job_id}


@app.get("/api/topics/{topic_id}/cost")
async def topic_cost(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    cost = repo.get_topic_cost(topic_id)
    if not cost:
        raise HTTPException(status_code=404, detail="Topic not found")
    return cost


@app.get("/api/llm/quota")
async def llm_quota(repo: TopicRepository = Depends(get_repo)):
    """Today's per-link usage plus live Ollama reachability."""
    data = repo.get_llm_quota()
    data["ollama"] = await _ollama_status()
    return data


# Ollama is started by hand, so it is usually simply not running. Probing it
# costs the full 3s client timeout every time, and the Settings page polls this
# endpoint -- so with Ollama off, every poll sat waiting three seconds to be
# told something already known.
#
# The answer is cached, and a failure backs off harder than a success: a service
# that just went down is worth rechecking soon, one that has been down for a
# while is not worth 3s per poll to keep discovering.
_OLLAMA_CACHE: Dict[str, Any] = {"at": 0.0, "value": None}
_OLLAMA_TTL_UP = 30.0
_OLLAMA_TTL_DOWN = 60.0


async def _ollama_status() -> dict:
    """Is the local fallback up, and with what models?

    Cached, because "is Ollama running" does not change between polls and the
    answer costs a timeout when the answer is no.
    """
    import time
    import httpx
    from src.utils.config import settings

    now = time.monotonic()
    cached = _OLLAMA_CACHE["value"]
    if cached is not None:
        ttl = _OLLAMA_TTL_UP if cached.get("reachable") else _OLLAMA_TTL_DOWN
        if now - _OLLAMA_CACHE["at"] < ttl:
            return cached

    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(f"{settings.ollama_url}/api/tags")
            r.raise_for_status()
            models = [m.get("name") for m in r.json().get("models", [])]
            result = {"reachable": True, "models": models}
    except Exception as e:
        result = {"reachable": False, "models": [], "error": type(e).__name__}
    _OLLAMA_CACHE["at"] = now
    _OLLAMA_CACHE["value"] = result
    return result


class LlmQuotaUpdate(BaseModel):
    daily_limit: Optional[int] = None
    enabled: Optional[bool] = None
    kilo_enabled: Optional[bool] = None
    groq_enabled: Optional[bool] = None


@app.put("/api/llm/quota")
async def update_llm_quota(update: LlmQuotaUpdate, repo: TopicRepository = Depends(get_repo)):
    """Edit the quota guard from the dashboard: daily limit and/or manual on/off."""
    if update.daily_limit is not None:
        if update.daily_limit < 1 or update.daily_limit > 10000:
            raise HTTPException(status_code=400, detail="daily_limit must be 1..10000")
        repo.set_setting("gemini_daily_request_limit", str(update.daily_limit))
    if update.enabled is not None:
        repo.set_gemini_enabled_today(update.enabled)
    if update.kilo_enabled is not None:
        repo.set_kilo_enabled_today(update.kilo_enabled)
    if update.groq_enabled is not None:
        repo.set_groq_enabled_today(update.groq_enabled)
    return repo.get_llm_quota()


@app.post("/api/llm/quota/reset")
async def reset_llm_quota(repo: TopicRepository = Depends(get_repo)):
    """Zero today's counters and re-enable Gemini."""
    repo.reset_llm_quota_today()
    return repo.get_llm_quota()


# ---------- Service control (PM2) ----------

ALLOWED_PM2_ACTIONS = {"start", "stop", "restart"}


def _run_pm2(action: str) -> dict:
    """Run `pm2 <action> all` synchronously in a thread. PM2 CLI exits fast;
    the actual process stop/restart happens after we return, so even
    `stop all` (which kills this API) normally still delivers its response
    inside uvicorn's shutdown grace period."""
    import subprocess
    try:
        r = subprocess.run(["pm2", action, "all"], capture_output=True,
                       text=True, timeout=120,
                       # pm2 is a console program; without this an action from
                       # the Settings page flashes a terminal for its whole run.
                       **silent_spawn_kwargs())
    except FileNotFoundError:
        raise HTTPException(status_code=409,
                            detail="PM2 is not installed or not on PATH")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="PM2 action timed out")
    return {"action": action, "returncode": r.returncode,
            "output": (r.stdout or "")[-2000:], "error": (r.stderr or "")[-1000:]}


# `pm2 jlist` costs about 2.7s because it starts a Node process to read the
# daemon. The dashboard polls it every 3s, so the answer is cached for a few
# seconds: still live, and no longer a subprocess launch per poll.
_PM2_CACHE: Dict[str, Any] = {"at": 0.0, "value": None}


@app.get("/api/system/processes")
async def system_processes():
    """Live PM2 process list for the Services card."""
    import subprocess
    import json as _json
    import time
    # `pm2 jlist` spawns a Node process and talks to the daemon, and it takes
    # about 2.7s. The dashboard polls this every 3 seconds, so it was starting a
    # Node process every 3 seconds forever, and the page sat waiting on it.
    # Process status changes on the order of minutes, so a short cache turns
    # the poll into a dictionary lookup; the answer is still live to within a
    # few seconds.
    now = time.monotonic()
    if _PM2_CACHE["value"] is not None and now - _PM2_CACHE["at"] < 4.0:
        return _PM2_CACHE["value"]

    try:
        r = subprocess.run(["pm2", "jlist"], capture_output=True,
                           text=True, timeout=30,
                           **silent_spawn_kwargs())
    except FileNotFoundError:
        result = {"managed": False, "processes": []}
        _PM2_CACHE.update(at=now, value=result)
        return result
    try:
        raw = _json.loads(r.stdout or "[]")
    except ValueError:
        result = {"managed": False, "processes": []}
        _PM2_CACHE.update(at=now, value=result)
        return result
    procs = []
    for p in raw:
        mon = p.get("monit") or {}
        procs.append({
            "name": p.get("name"),
            "status": (p.get("pm2_env") or {}).get("status", "unknown"),
            "uptime_ms": ((p.get("pm2_env") or {}).get("pm_uptime") or 0),
            "restarts": ((p.get("pm2_env") or {}).get("restart_time") or 0),
            "cpu": mon.get("cpu"),
            "memory_mb": round((mon.get("memory") or 0) / 1e6, 1),
        })
    result = {"managed": True, "processes": procs}
    _PM2_CACHE.update(at=now, value=result)
    return result


@app.post("/api/system/{action}")
async def system_action(action: str):
    """Restart / shut down / start all AI Reel services via PM2."""
    if action not in ALLOWED_PM2_ACTIONS:
        raise HTTPException(status_code=400,
                            detail=f"action must be one of {sorted(ALLOWED_PM2_ACTIONS)}")
    return await asyncio.to_thread(_run_pm2, action)


@app.post("/api/topics/{topic_id}/reference")
async def upload_reference(topic_id: str, file: UploadFile = File(...),
                           repo: TopicRepository = Depends(get_repo)):
    import shutil
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if topic.status in ("rendering", "done"):
        raise HTTPException(status_code=409, detail="Too late: video already rendered")
    ext = (Path(file.filename or "").suffix or ".png").lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="Only png/jpg/webp reference images")
    ref_dir = _topic_dir(settings.output_dir, topic) / "reference"
    ref_dir.mkdir(parents=True, exist_ok=True)
    dest = ref_dir / f"ref{ext}"
    with open(dest, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    refs = list(topic.reference_images or []) + [str(dest)]
    with repo._conn() as conn:
        conn.execute("UPDATE topics SET reference_images = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (json.dumps(refs), topic_id))
    return {"topic_id": topic_id, "reference_images": refs}


@app.get("/api/topics/{topic_id}/export")
async def export_topic(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    import zipfile
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    topic_dir = _topic_dir(settings.output_dir, topic)
    topic_dir.mkdir(parents=True, exist_ok=True)
    zip_path = topic_dir / "ai-reel-export.zip"
    scenes = repo.get_scenes(topic_id)
    package = {
        "topic": topic.__dict__,
        "cost": repo.get_topic_cost(topic_id),
        "scenes": [s.__dict__ for s in scenes],
    }
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("package.json", json.dumps(package, indent=2, default=str))
        if topic_dir.exists():
            for f in sorted(topic_dir.rglob("*")):
                if f.is_file() and f.name != zip_path.name:
                    zf.write(f, f.relative_to(topic_dir))
    return FileResponse(str(zip_path), media_type="application/zip",
                        filename=f"ai-reel-{topic_id[:8]}.zip")


# ---------- Suggestions inbox (trending-topic miner) ----------

@app.get("/api/suggestions")
async def list_suggestions(niche: Optional[str] = None, status: str = "new",
                           repo: TopicRepository = Depends(get_repo)):
    return {"suggestions": repo.get_suggestions(niche, status)}


async def _mine_ideas(niche: str, count: int, repo: TopicRepository) -> list:
    """Mine fresh topic ideas via the LLM chain. Raises HTTPException on failure."""
    from src.llm.client import GeminiClient, OllamaClient, LLMManager, GroqClient
    if not (settings.opencode_model or settings.opencode_api_key
            or settings.groq_api_key or settings.gemini_api_key):
        raise HTTPException(
            status_code=409,
            detail="No LLM configured (set OPENCODE_MODEL, GROQ_API_KEY or "
                   "GEMINI_API_KEY)")
    from src.llm.client import KiloClient
    from src.llm.opencode_client import OpencodeClient
    _chain = []
    # Same order as the worker: opencode first, since mining asks for more
    # ideas until the batch is full and a free model answering in 1.6s is
    # cheaper than a rate-limited paid link.
    # Groq first: measured 4.2s for a script against opencode's 11.5s on the
    # same job, so the paid link leads and the free one covers the gaps.
    if settings.groq_api_key:
        _chain.append(GroqClient(settings.groq_api_key, model=settings.groq_model))
    if settings.opencode_model or settings.opencode_api_key:
        _chain.append(OpencodeClient(
            model=settings.opencode_model,
            local_url=settings.opencode_local_url,
            local_password=settings.opencode_server_password,
            api_key=settings.opencode_api_key,
            hosted_url=settings.opencode_base_url,
            timeout=settings.opencode_timeout))
    if settings.groq_api_key:
        _chain.append(GroqClient(settings.groq_api_key, model=settings.groq_model))
    if settings.kilo_api_key and settings.kilo_model:
        _chain.append(KiloClient(settings.kilo_api_key, model=settings.kilo_model))
    if settings.gemini_api_key:
        _chain.append(GeminiClient(settings.gemini_api_key))
    _chain.append(OllamaClient(settings.ollama_url))
    llm = LLMManager(_chain[0], _chain[1] if len(_chain) > 1 else None,
                     _chain[2] if len(_chain) > 2 else None,
                     quota_store=repo, call_timeout=45.0,
                     links=_chain)
    prompt = (
        f"Write {max(1, min(count, 60))} opening lines for short-form videos "
        f"(TikTok / Reels / Shorts) in the niche '{niche}'.\n"
        f"Each line is the FIRST SENTENCE a viewer hears, not a wiki topic.\n"
        f"RULES for every line:\n"
        f"- Open on a claim, not a subject. Put the surprising fact in the first "
        f"three words; do not build up to it.\n"
        f"- One of: a specific number, a named thing, a cost, a time frame, or a "
        f"direct contrast between what people believe and what is true.\n"
        f"- 10 to 18 words. One sentence. No question mark anywhere.\n"
        f"- Never start with: 'What if', 'Did you know', 'Have you ever', 'Ever "
        f"wondered', 'In this video', 'Today we', 'Let that sink in', or a bare "
        f"subject like 'The history of'.\n"
        f"- Facts and knowledge only: things to explain and teach. NEVER reaction "
        f"topics (no reacting to videos, events, people, viral clips or other "
        f"creators; no opinion rants).\n"
        f"WEAK: 'Why octopuses have three hearts'\n"
        f"STRONG: 'Octopuses have three hearts, and two of them stop beating when "
        f"they swim'\n"
        f"Output one line per item, no numbering, no quotes, no hashtags."
    )
    # A niche may replace the brief above entirely.
    #
    # Family, Love & Life is why this exists. Told to supply facts, the miner
    # returns facts -- love lessons, family dynamics explained, what the
    # research says -- and no amount of guidance on how to write the script
    # changes what got mined. The brief governs the script; this governs what is
    # suggested in the first place, and the two have to agree.
    niche_mining = ""
    try:
        niche_mining = build_mining_brief(load_style_bible(niche), niche)
    except Exception:
        pass
    if niche_mining:
        prompt = niche_mining + "\n\n" + (
            f"Write {max(1, min(count, 60))} such opening lines. "
            f"Output one line per item, no numbering, no quotes, no hashtags.")
    try:
        result = await llm.complete(prompt, system="")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM failed: {e}")
    lines, dropped = [], 0
    for line in result.content.splitlines():
        line = re.sub(r"^[\d]+[.)\-\s]+", "", line.strip()).strip().strip("'\"")
        if not line:
            continue
        if len(line.split()) > 22:
            dropped += 1
            continue
        if not _opening_is_unskippable(line):
            dropped += 1
            continue
        lines.append(line)
    if dropped:
        logger.info(f"idea mining dropped {dropped} skippable or overlong opening(s)")
    return lines


# Openings that lose the viewer in the first second. The model is asked not to
# write these, and the ones that slip through are dropped, so "unskippable" is
# enforced rather than merely requested. One definition, shared with the script
# check in src.llm.models, so the two cannot drift apart.
def _opening_is_unskippable(line: str) -> bool:
    from src.llm.models import opening_is_skippable
    return not opening_is_skippable(line)


@app.post("/api/suggestions/generate")
async def generate_suggestions(req: SuggestionGenerate, repo: TopicRepository = Depends(get_repo)):
    lines = await _mine_ideas(req.niche, req.count, repo)
    added = repo.add_suggestions(req.niche, lines, source="ai")
    return {"niche": req.niche, "generated": len(lines), "added": added}


class AutopilotRun(BaseModel):
    niche: str
    count: int = 10
    platforms: List[str] = ["tiktok", "youtube_shorts", "instagram_reels"]
    caption_position: str = "bottom"
    # Word by word, the whole line, or the whole line with the spoken word
    # tinted. Every queued topic is created with this, so a batch comes out
    # consistent instead of each topic defaulting on its own.
    caption_mode: str = "karaoke"
    voice: Optional[str] = None
    require_approval: bool = False
    quality: str = "balanced"
    writing_model: str = "auto"


@app.post("/api/autopilot/run")
async def autopilot_run(req: AutopilotRun, repo: TopicRepository = Depends(get_repo)):
    """One-click batch: mine ideas for a niche and queue N topics back-to-back.

    The sequential queue guarantees topic 1 runs start-to-finish before
    topic 2 begins, so this endpoint just creates + enqueues everything.
    """
    count = max(1, min(req.count, 50))
    if req.quality not in QUALITY_TIERS:
        raise HTTPException(status_code=400, detail=f"quality must be one of {VALID_QUALITIES}")
    if req.caption_mode not in CAPTION_MODES:
        raise HTTPException(status_code=400,
                            detail=f"caption_mode must be one of {list(CAPTION_MODES)}")
    topic_ids: list = []
    mined_total = 0
    duplicates = 0
    # Up to 3 mining passes to fill the batch (dedup can eat repeats).
    for _ in range(3):
        if len(topic_ids) >= count:
            break
        lines = await _mine_ideas(req.niche, count - len(topic_ids), repo)
        mined_total += len(lines)
        repo.add_suggestions(req.niche, lines, source="ai")
        while len(topic_ids) < count:
            sug = repo.pop_suggestion(req.niche)
            if not sug:
                break
            topic_id = repo.create_topic(
                req.niche, sug["topic_text"], req.platforms,
                req.caption_position, req.voice,
                bool(req.require_approval),
                quality=req.quality,
                caption_mode=req.caption_mode,
                writing_model=(req.writing_model or "auto"))
            if not topic_id:
                break
            with repo._conn() as conn:
                conn.execute("UPDATE suggestions SET status='used', used_at=CURRENT_TIMESTAMP WHERE id=?",
                             (sug["id"],))
            # The miner is asked for more until it fills the batch, so it will
            # return ideas that are already queued or already finished. Counting
            # one of those as newly queued both under-fills the batch and
            # re-queues a script run over work already done.
            if repo.get_topic(topic_id).status not in ("pending",):
                duplicates += 1
                continue
            enqueue_script_job(topic_id, req.niche, sug["topic_text"], req.platforms)
            repo.update_topic_status(topic_id, "queued")
            topic_ids.append(topic_id)
    return {"niche": req.niche, "requested": count, "mined": mined_total,
            "queued": len(topic_ids), "topic_ids": topic_ids,
            "duplicates_skipped": duplicates,
            "caption_mode": req.caption_mode, "caption_position": req.caption_position}


@app.post("/api/suggestions/{suggestion_id}/use")
async def use_suggestion(suggestion_id: str, req: SuggestionUse = None,
                         repo: TopicRepository = Depends(get_repo)):
    with repo._conn() as conn:
        row = conn.execute("SELECT * FROM suggestions WHERE id = ?", (suggestion_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    platforms = req.platforms if req and req.platforms else ["tiktok", "youtube_shorts", "instagram_reels"]
    quality = req.quality if req and req.quality else "balanced"
    if quality not in QUALITY_TIERS:
        raise HTTPException(status_code=400, detail=f"quality must be one of {VALID_QUALITIES}")
    topic_id = repo.use_suggestion(
        suggestion_id, platforms=platforms,
        caption_position=req.caption_position if req and req.caption_position else "bottom",
        voice=req.voice if req else None,
        require_approval=req.require_approval if req else False,
        quality=quality,
        writing_model=(req.writing_model if req else "auto") or "auto")
    if not topic_id:
        raise HTTPException(status_code=409, detail="Suggestion already used or dismissed")
    enqueue_script_job(topic_id, row["niche"], row["topic_text"], platforms)
    repo.update_topic_status(topic_id, "queued")
    return {"topic_id": topic_id, "status": "queued"}


class SuggestionBulkUse(SuggestionUse):
    """Queue several mined ideas at once, all sharing one set of settings.

    One call rather than N, because each one is a separate round trip and a
    batch of twenty ideas should not be twenty requests. The settings apply to
    the whole batch, which is the point: choosing a voice, a shape and a
    caption style once and then picking twenty ideas is the way this is
    actually used.
    """
    suggestion_ids: List[str] = []


@app.post("/api/suggestions/bulk-use")
async def bulk_use_suggestions(req: SuggestionBulkUse,
                               repo: TopicRepository = Depends(get_repo)):
    """Queue a set of suggestions with one shared configuration."""
    if not req.suggestion_ids:
        raise HTTPException(status_code=400,
                            detail="No ideas selected")
    if len(req.suggestion_ids) > 100:
        raise HTTPException(status_code=400,
                            detail="At most 100 ideas at a time")
    platforms = req.platforms or ["tiktok", "youtube_shorts", "instagram_reels"]
    quality = req.quality or "balanced"
    if quality not in QUALITY_TIERS:
        raise HTTPException(status_code=400,
                            detail=f"quality must be one of {VALID_QUALITIES}")
    caption_mode = req.caption_mode or "karaoke"
    if caption_mode not in CAPTION_MODES:
        raise HTTPException(status_code=400,
                            detail=f"caption_mode must be one of {CAPTION_MODES}")

    queued, skipped, failed = [], [], []
    for sid in req.suggestion_ids:
        with repo._conn() as conn:
            row = conn.execute("SELECT * FROM suggestions WHERE id = ?",
                               (sid,)).fetchone()
        if not row:
            failed.append({"id": sid, "why": "not found"})
            continue
        topic_id = repo.use_suggestion(
            sid, platforms=platforms,
            caption_position=req.caption_position or "bottom",
            voice=req.voice or None,
            require_approval=bool(req.require_approval),
            quality=quality,
            caption_mode=caption_mode,
            writing_model=(req.writing_model or "auto"))
        if not topic_id:
            skipped.append({"id": sid, "topic_text": row["topic_text"],
                            "why": "already used or dismissed"})
            continue
        # create_topic returns the id of the topic that already existed when the
        # same idea is picked twice, so a topic that is not still pending was
        # already made. Queueing a script over it would run a second script for
        # a reel that exists.
        if (repo.get_topic(topic_id).status or "pending") != "pending":
            skipped.append({"id": sid, "topic_text": row["topic_text"],
                            "why": "this reel is already in the queue or finished"})
            continue
        enqueue_script_job(topic_id, row["niche"], row["topic_text"], platforms)
        repo.update_topic_status(topic_id, "queued")
        queued.append({"id": sid, "topic_id": topic_id,
                       "topic_text": row["topic_text"]})

    # Duplicates are reported rather than counted as queued: a batch of twenty
    # that silently became fifteen is worse than one that says which five.
    return {"queued": len(queued), "skipped": len(skipped),
            "failed": len(failed), "topic_ids": [q["topic_id"] for q in queued],
            "queued_items": queued, "skipped_items": skipped,
            "failed_items": failed,
            "settings": {"platforms": platforms, "quality": quality,
                         "caption_mode": caption_mode,
                         "caption_position": req.caption_position or "bottom",
                         "voice": req.voice or "per niche",
                         "writing_model": (req.writing_model or "auto")}}


@app.post("/api/suggestions/{suggestion_id}/dismiss")
async def dismiss_suggestion(suggestion_id: str, repo: TopicRepository = Depends(get_repo)):
    repo.dismiss_suggestion(suggestion_id)
    return {"suggestion_id": suggestion_id, "status": "dismissed"}


# ---------- Autopilot schedules ----------

@app.get("/api/schedules")
async def list_schedules(repo: TopicRepository = Depends(get_repo)):
    return {"schedules": repo.get_schedules()}


@app.post("/api/schedules")
async def create_schedule(req: ScheduleCreate, repo: TopicRepository = Depends(get_repo)):
    if not re.match(r"^\d{2}:\d{2}$", req.run_at):
        raise HTTPException(status_code=400, detail="run_at must be HH:MM")
    sid = repo.create_schedule(req.model_dump())
    return {"schedule_id": sid}


@app.put("/api/schedules/{schedule_id}")
async def update_schedule(schedule_id: str, req: ScheduleUpdate,
                          repo: TopicRepository = Depends(get_repo)):
    if not repo.update_schedule(schedule_id, {k: v for k, v in req.model_dump().items() if v is not None}):
        raise HTTPException(status_code=404, detail="Schedule not found or nothing to update")
    return {"schedule_id": schedule_id, "status": "updated"}


@app.delete("/api/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str, repo: TopicRepository = Depends(get_repo)):
    repo.delete_schedule(schedule_id)
    return {"schedule_id": schedule_id, "status": "deleted"}


async def _autopilot_loop():
    """Daily autopilot: turn due schedules into topics from the suggestions inbox."""
    from datetime import date
    while True:
        try:
            await asyncio.sleep(60)
            repo = TopicRepository(settings.db_path, output_dir=settings.output_dir)
            now = datetime.now().strftime("%H:%M")
            today = date.today().isoformat()
            for sched in repo.get_schedules(active_only=True):
                if sched.get("last_run_date") == today:
                    continue
                if sched.get("run_at", "09:00") > now:
                    continue
                made = 0
                for _ in range(max(1, sched.get("videos_per_day", 1))):
                    sug = repo.pop_suggestion(sched["niche"])
                    if not sug:
                        break
                    topic_id = repo.create_topic(
                        sched["niche"], sug["topic_text"], sched.get("platforms", ["tiktok"]),
                        sched.get("caption_position", "middle"), sched.get("voice"),
                        bool(sched.get("require_approval")))
                    if not topic_id:
                        break
                    with repo._conn() as conn:
                        conn.execute("UPDATE suggestions SET status='used', used_at=CURRENT_TIMESTAMP WHERE id=?",
                                     (sug["id"],))
                    # An idea already made must not be queued again.
                    if repo.get_topic(topic_id).status not in ("pending",):
                        continue
                    enqueue_script_job(topic_id, sched["niche"], sug["topic_text"],
                                       sched.get("platforms", ["tiktok"]))
                    repo.update_topic_status(topic_id, "queued")
                    made += 1
                repo.mark_schedule_run(sched["id"], today)
                logger.info(f"Autopilot: schedule {sched['id']} created {made} topic(s)")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug(f"autopilot loop error: {e}")


# ---------- Publishing: channels, OAuth, publish ----------

def _oauth_redirect(platform: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/api/publish/oauth/{platform}/callback"


def _require_oauth_configured(platform: str):
    missing = {
        "youtube": ["google_client_id", "google_client_secret"],
        "tiktok": ["tiktok_client_key", "tiktok_client_secret"],
        "facebook": ["meta_app_id", "meta_app_secret"],
        "instagram": ["meta_app_id", "meta_app_secret"],
    }.get(platform, [])
    absent = [k.upper() for k in missing if not getattr(settings, k, "")]
    if absent:
        raise HTTPException(
            status_code=409,
            detail=f"Set {', '.join(absent)} in .env first (see provider setup checklist)")
    if platform not in ("youtube", "tiktok", "facebook", "instagram"):
        raise HTTPException(status_code=400, detail=f"Unsupported platform: {platform}")


@app.get("/api/publish/channels")
async def list_channels(repo: TopicRepository = Depends(get_repo)):
    """Connected accounts. Tokens are never included."""
    return {"channels": repo.get_channels(),
            "platforms": {k: {"label": v.label, "notes": v.notes} for k, v in RULES.items()}}


@app.get("/api/publish/n8n")
async def n8n_status():
    """Whether n8n is wired up, so the UI need not read a log to know."""
    from src.publish.n8n import describe
    return describe()


class N8nResult(BaseModel):
    topic_id: str
    platform: str = "facebook"
    filename: Optional[str] = None
    ok: bool = True
    remote_id: Optional[str] = None
    error: Optional[str] = None


@app.post("/api/publish/n8n-result")
async def n8n_result(result: N8nResult,
                     repo: TopicRepository = Depends(get_repo)):
    """What n8n calls back with once a reel has been posted or has failed.

    A success ticks the reel as uploaded, which is the same mark a person makes
    by hand, so the Downloads page stops asking about a video that is already
    live. That is the point of reporting back at all: otherwise n8n's work is
    invisible here.

    The call is authenticated with the shared secret. This endpoint writes to
    the publish record and marks reels as posted, so an unauthenticated caller
    must not be able to reach it.
    """
    secret = os.getenv("CALLBACK_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503,
                            detail="CALLBACK_SECRET is not set; refusing the callback")
    supplied = request.headers.get("x-callback-secret", "")
    if not hmac.compare_digest(supplied, secret):
        raise HTTPException(status_code=401, detail="bad callback secret")

    topic = repo.get_topic(result.topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    if not result.ok:
        logger.warning("n8n could not post %s: %s",
                       result.filename or result.topic_id, result.error)
        return {"ok": False, "recorded": False}

    repo.set_uploaded(result.topic_id, True)
    logger.info("n8n posted %s to %s%s", result.filename or result.topic_id,
                result.platform,
                f" ({result.remote_id})" if result.remote_id else "")
    return {"ok": True, "recorded": True}


@app.get("/api/publish/n8n-pending")
async def n8n_pending(limit: int = 5, repo: TopicRepository = Depends(get_repo)):
    """Finished reels that nobody has ticked, for n8n to sweep up.

    The webhook is the fast path. This is the safety net: if n8n was down when
    a reel finished, the hourly schedule picks it up here instead of it sitting
    in ready-to-upload forever.
    """
    rows = repo.get_topics(status="done", limit=200)
    pending = []
    for t in rows:
        if getattr(t, "uploaded_at", None):
            continue
        media = repo.get_topic_outputs(t.id)
        ready = [v for v in media.get("videos", []) if v.get("ready")]
        if not ready:
            continue
        pending.append({"topic_id": t.id, "topic_text": t.topic_text,
                        "niche": t.niche,
                        "filename": Path(ready[0]["path"]).name
                        if ready[0].get("path") else None,
                        "completed_at": t.completed_at})
        if len(pending) >= limit:
            break
    return {"pending": pending, "count": len(pending)}


class ReelPost(BaseModel):
    topic_id: str
    video_path: str
    caption: str = ""
    platform: str = "facebook_reels"


@app.post("/api/publish/reel")
async def publish_reel(req: ReelPost,
                       repo: TopicRepository = Depends(get_repo)):
    """Upload one finished reel to the connected Facebook page.

    n8n triggers this rather than uploading the file itself. Two reasons, and
    the first is the important one: n8n 2.0 restricts filesystem access, so
    its Read Binary File node returns an empty result with no error -- the
    workflow stops there and n8n still reports success. A silent no-op that
    looks like a pass is worse than a failure, and it cost an afternoon.

    The second is that the upload code already existed here and is proven: the
    three-step Graph API call, the token from .env, the caption. Reimplementing
    it in n8n meant fighting a JSON body parser that rejected four different
    shapes, and it moved the token into a third system that has to keep it
    fresh. Here it is read at call time and there is one copy.

    Nothing is invented: the caller supplies the file, and the caption is the
    one the worker composed.
    """
    from src.utils.config import settings

    video = Path(req.video_path)
    if not video.exists():
        raise HTTPException(status_code=400,
                            detail=f"no such file: {video}")
    token = (settings.fb_page_access_token or "").strip()
    if not token:
        raise HTTPException(
            status_code=503,
            detail="FB_PAGE_ACCESS_TOKEN is not set; run get_page_token.py")

    import httpx
    params = {"access_token": token}
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            r = await client.post(
                "https://graph.facebook.com/v21.0/me/video_reels",
                params={**params, "upload_phase": "start"})
            r.raise_for_status()
            started = r.json()

            blob = await asyncio.to_thread(video.read_bytes)
            r = await client.post(started["upload_url"],
                                  files={"video_file": (video.name, blob,
                                                        "video/mp4")})
            r.raise_for_status()

            r = await client.post(
                "https://graph.facebook.com/v21.0/me/video_reels",
                params={**params, "upload_phase": "finish",
                        "video_id": started["video_id"],
                        "description": (req.caption or "")[:2200]})
            r.raise_for_status()
            published = r.json()
    except httpx.HTTPStatusError as e:
        detail = e.response.text[:300]
        raise HTTPException(status_code=502,
                            detail=f"Facebook refused the upload: {detail}")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"upload failed: {e}")

    remote_id = published.get("id") or started.get("video_id")
    repo.set_uploaded(req.topic_id, True)
    logger.info("posted %s to facebook as %s", video.name, remote_id)
    return {"ok": True, "remote_id": remote_id,
            "topic_id": req.topic_id, "filename": video.name}


@app.post("/api/publish/channels")
async def add_channel_label(platform: str, label: str, repo: TopicRepository = Depends(get_repo)):
    """Pre-register a channel slot (OAuth callback fills in tokens)."""
    _require_oauth_configured(platform)
    cid = repo.upsert_channel(platform, label)
    return {"channel_id": cid}


@app.delete("/api/publish/channels/{channel_id}")
async def delete_channel(channel_id: str, repo: TopicRepository = Depends(get_repo)):
    repo.delete_channel(channel_id)
    return {"channel_id": channel_id, "status": "deleted"}


@app.post("/api/publish/channels/{channel_id}/toggle")
async def toggle_channel(channel_id: str, active: bool = True,
                         repo: TopicRepository = Depends(get_repo)):
    if not repo.set_channel_active(channel_id, active):
        raise HTTPException(status_code=404, detail="Channel not found")
    return {"channel_id": channel_id, "active": active}


@app.get("/api/publish/oauth/{platform}/url")
async def oauth_url(platform: str, label: str = "main"):
    """Authorization URL to open in the browser for connecting an account."""
    _require_oauth_configured(platform)
    from src.publish import clients as pub
    redirect = _oauth_redirect(platform)
    if platform == "youtube":
        url = pub.google_auth_url(settings.google_client_id, redirect)
    elif platform == "tiktok":
        url = pub.tiktok_auth_url(settings.tiktok_client_key, redirect)
    elif platform == "instagram":
        url = pub.meta_auth_url(settings.meta_app_id, redirect,
                                scopes=settings.meta_ig_scopes)
    else:
        url = pub.meta_auth_url(settings.meta_app_id, redirect,
                                scopes=settings.meta_fb_scopes)
    return {"url": url, "hint": "After approving, you land back here and the channel connects."}


@app.get("/api/publish/oauth/{platform}/callback")
async def oauth_callback(platform: str, code: Optional[str] = None,
                         repo: TopicRepository = Depends(get_repo)):
    """Provider redirect target: exchanges the code and stores the channel."""
    if not code:
        raise HTTPException(status_code=400, detail="Missing ?code= (access denied?)")
    _require_oauth_configured(platform)
    from src.publish import clients as pub
    import time as _time
    redirect = _oauth_redirect(platform)
    try:
        if platform == "youtube":
            tok = await pub.exchange_google_code(
                settings.google_client_id, settings.google_client_secret, code, redirect)
            info = await pub.google_channel_info(tok["access_token"])
            cid = repo.upsert_channel(
                "youtube", info["label"], account_id=info["account_id"],
                access_token=tok.get("access_token"), refresh_token=tok.get("refresh_token"),
                expires_at=_time.time() + tok.get("expires_in", 3600),
                scopes=["youtube.upload"])
        elif platform == "tiktok":
            tok = await pub.exchange_tiktok_code(
                settings.tiktok_client_key, settings.tiktok_client_secret, code, redirect)
            info = await pub.tiktok_user_info(tok["access_token"])
            cid = repo.upsert_channel(
                "tiktok", info["label"], account_id=info["account_id"],
                access_token=tok.get("access_token"), refresh_token=tok.get("refresh_token"),
                expires_at=_time.time() + tok.get("expires_in", 86400),
                scopes=["video.upload", "video.publish"])
        else:
            tok = await pub.exchange_meta_code(
                settings.meta_app_id, settings.meta_app_secret, code, redirect)
            # Meta yields pages (+IG accounts) — connect each as its own channel.
            pages = await pub.meta_pages(tok["access_token"])
            if not pages:
                raise RuntimeError("No Facebook Pages found (need a Page + Business/Creator IG)")
            for page in pages:
                repo.upsert_channel(
                    "facebook", page.get("name", page["id"]), account_id=page["id"],
                    access_token=page.get("access_token") or tok["access_token"],
                    scopes=["pages_manage_posts"])
                ig = page.get("instagram_business_account") or {}
                if platform == "instagram" and ig.get("id"):
                    repo.upsert_channel(
                        "instagram", ig.get("username", ig["id"]), account_id=ig["id"],
                        access_token=page.get("access_token") or tok["access_token"],
                        scopes=["instagram_content_publish"])
            cid = repo.upsert_channel(platform, f"{platform}-connected")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"OAuth callback failed [{platform}]: {e}")
        raise HTTPException(status_code=502, detail=f"OAuth failed: {e}")
    front = settings.public_base_url.rstrip("/").replace(":8000", ":3000")
    return RedirectResponse(f"{front}/channels?connected={cid}", status_code=302)


class PublishRequest(BaseModel):
    channel_id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    privacy: Optional[str] = None  # youtube: public/unlisted/private; tiktok: SELF_ONLY/...


@app.get("/api/topics/{topic_id}/publications")
async def list_publications(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    if not repo.get_topic(topic_id):
        raise HTTPException(status_code=404, detail="Topic not found")
    return {"publications": repo.get_publications(topic_id)}


@app.post("/api/topics/{topic_id}/publish/{platform}")
async def publish_topic(topic_id: str, platform: str, req: PublishRequest = None,
                        repo: TopicRepository = Depends(get_repo)):
    """Validate against platform rules, then queue a publish job for the worker."""
    from src.publish import rules
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if platform not in repo.SUPPORTED_PLATFORMS:
        raise HTTPException(status_code=400, detail=f"Unsupported platform: {platform}")

    channels = repo.get_channels(platform, active_only=True)
    channel_id = (req.channel_id if req and req.channel_id else
                  (channels[0]["id"] if channels else None))
    if not channel_id:
        raise HTTPException(status_code=409,
                            detail=f"No connected {platform} channel — connect one on the Channels page first")

    # Pick the rendered master. Files are named after the topic now, so match
    # on the platform and fall back to the old fixed name for older renders.
    topic_dir = _topic_dir(settings.output_dir, topic)
    video = next(
        (p for p in ([*sorted(topic_dir.glob(f"*{platform}*.mp4")),
                      *sorted(topic_dir.glob("final_*.mp4")),
                      # Renders from before the niche folders existed.
                      *sorted((Path(settings.output_dir) / topic_id).glob("*.mp4"))])
         if p.exists()),
        None)
    if video is None:
        raise HTTPException(status_code=409,
                            detail="Nothing rendered yet - no mp4 in this topic's folder")

    title = (req.title if req and req.title else topic.topic_text or "Untitled").strip()
    description = (req.description if req and req.description is not None else "").strip()
    try:
        _, problems = rules.validate(platform, str(video), title, description)
    except (FileNotFoundError, RuntimeError) as e:
        raise HTTPException(status_code=409, detail=str(e))
    errors = rules.blocking_errors(problems)
    if errors:
        raise HTTPException(status_code=422, detail="Blocked by platform rules: " + "; ".join(errors))

    payload = {"publication_id": None, "title": title, "description": description}
    if req and req.privacy:
        payload["privacy"] = req.privacy
    pub_id = repo.record_publication(topic_id, platform, channel_id)
    payload["publication_id"] = pub_id
    repo.add_job("publish", topic_id, payload)
    return {"publication_id": pub_id, "status": "queued",
            "warnings": [p.message for p in problems if p.level == "warn"]}


# ---------- Dashboard API ----------

@app.get("/api/dashboard")
async def dashboard(repo: TopicRepository = Depends(get_repo)):
    """Everything the dashboard needs, in one round trip."""
    return {
        "overview": repo.get_dashboard_overview(),
        "funnel": repo.get_dashboard_funnel(),
        "stage_timings": repo.get_dashboard_stage_timings(),
        "failures": repo.get_dashboard_failures(),
        "niches": repo.get_dashboard_niches(),
        "throughput": repo.get_dashboard_throughput(),
        "queue": repo.get_dashboard_queue(),
        "activity": repo.get_dashboard_activity(),
        "workers": repo.get_worker_heartbeats(),
    }


@app.get("/api/dashboard/queue")
async def dashboard_queue(repo: TopicRepository = Depends(get_repo)):
    return repo.get_dashboard_queue()


@app.get("/api/dashboard/health")
async def dashboard_health(repo: TopicRepository = Depends(get_repo)):
    """Liveness of every downstream dependency the pipeline needs."""
    import httpx

    async def probe(name, coro):
        try:
            r = await coro
            return {"name": name, "up": r.status_code < 500, "status": r.status_code}
        except Exception as e:
            return {"name": name, "up": False, "error": type(e).__name__}

    async def probe_gemini(client):
        # Free check: fetch model metadata (no tokens spent, key never leaves server)
        if not settings.gemini_api_key:
            return {"name": "gemini", "up": False, "error": "no API key"}
        try:
            r = await client.get(
                "https://generativelanguage.googleapis.com/v1beta/"
                f"models/{settings.gemini_model}",
                params={"key": settings.gemini_api_key},
            )
            if r.status_code < 500:
                return {"name": "gemini", "up": True, "status": r.status_code}
            return {"name": "gemini", "up": False, "error": f"HTTP {r.status_code}"}
        except Exception as e:
            return {"name": "gemini", "up": False, "error": type(e).__name__}

    async with httpx.AsyncClient(timeout=5.0) as client:
        checks = await asyncio.gather(
            probe("comfyui", client.get(f"{settings.comfyui_url}/system_stats")),
            probe("ollama", client.get(f"{settings.ollama_url}/api/tags")),
            probe_gemini(client),
        )

    workers = repo.get_worker_heartbeats()
    return {
        "services": checks,
        "workers": workers,
        "worker_online": any(w["online"] for w in workers),
    }


@app.get("/api/dashboard/stream-state")
async def dashboard_stream_state(repo: TopicRepository = Depends(get_repo)):
    """Cheap change-token the WebSocket poller uses to decide whether to broadcast."""
    with repo._conn() as conn:
        row = conn.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM topics) || ':' ||
              (SELECT COUNT(*) FROM job_queue) || ':' ||
              (SELECT COALESCE(SUM(attempts),0) FROM job_queue) AS token
            """
        ).fetchone()
    return {"token": row["token"]}


@app.get("/api/dashboard/processes")
async def dashboard_processes(repo: TopicRepository = Depends(get_repo)):
    """Live OS-level process inventory for everything backing the pipeline."""
    return repo.get_process_inventory()


@app.get("/api/queue/cancellable")
async def list_cancellable(repo: TopicRepository = Depends(get_repo)):
    return {"jobs": repo.get_cancellable_jobs()}


@app.post("/api/queue/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, repo: TopicRepository = Depends(get_repo)):
    if not repo.request_job_cancel(job_id):
        raise HTTPException(status_code=409, detail="Job not found or not cancellable")
    return {"job_id": job_id, "status": "cancelling"}


@app.post("/api/topics/{topic_id}/cancel")
async def cancel_topic(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    if not repo.get_topic(topic_id):
        raise HTTPException(status_code=404, detail="Topic not found")
    affected = repo.request_topic_cancel(topic_id)
    return {"topic_id": topic_id, "jobs_cancelled": affected, "status": "cancelling"}


@app.post("/api/queue/reclaim")
async def reclaim_queue(repo: TopicRepository = Depends(get_repo)):
    """Requeue jobs stranded in 'active' by a dead worker."""
    ids = repo.reclaim_orphaned_jobs()
    return {"reclaimed": len(ids), "job_ids": ids}


@app.post("/api/queue/clear")
async def clear_queue(job_type: Optional[str] = None, repo: TopicRepository = Depends(get_repo)):
    """Discard queued jobs. Running jobs are untouched and must be cancelled."""
    return {"cancelled": repo.clear_waiting_jobs(job_type)}


@app.get("/api/topics/{topic_id}/jobs")
async def topic_jobs(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    """Full pipeline state for one topic: stage rollup plus every job."""
    if not repo.get_topic(topic_id):
        raise HTTPException(status_code=404, detail="Topic not found")
    return {
        "stages": repo.get_topic_stage_summary(topic_id),
        "jobs": repo.get_topic_jobs(topic_id),
        "active": repo.get_active_job(topic_id),
    }


@app.post("/api/topics/{topic_id}/thumbnail")
async def generate_thumbnail(topic_id: str, req: ThumbnailRequest = None,
                             repo: TopicRepository = Depends(get_repo)):
    """On-demand reels cover: hook text burned over a scene image.

    Nothing is generated automatically; this runs only when clicked.
    """
    from src.video.ffmpeg_builder import FFmpegBuilder
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    scenes = [s for s in repo.get_scenes(topic_id) if s.image_path]
    if not scenes:
        raise HTTPException(status_code=409, detail="No scene images yet")
    scene = next((s for s in scenes
                  if req and req.scene_number and s.scene_number == req.scene_number),
                 scenes[0])
    hook = (req.text.strip() if req and req.text and req.text.strip()
            else (scenes[0].narration_text or topic.topic_text))[:120]
    if not hook:
        raise HTTPException(status_code=400, detail="Hook text is empty")
    position = req.position if req and req.position in ("top", "middle", "bottom") else "top"
    cover_style = req.style if req and req.style in ("classic", "punch", "outline") else "classic"
    style = load_style_bible(topic.niche)
    builder = FFmpegBuilder(style, topic.platforms[0] if topic.platforms else "tiktok")
    out = _topic_dir(settings.output_dir, topic) / "thumbnail.jpg"
    try:
        builder.render_cover(scene.image_path, hook, str(out),
                             position=position, style=cover_style)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Thumbnail failed: {e}")
    return {"url": f"/output/{topic_id}/thumbnail.jpg", "text": hook,
            "scene_number": scene.scene_number, "position": position, "style": cover_style}


@app.get("/api/llm/models")
async def llm_models(repo: TopicRepository = Depends(get_repo)):
    """Models this worker can run, for the per-topic model pickers.

    The worker publishes its chain to settings on start, so this reflects
    exactly which models can serve a topic, including any that were skipped
    because their API key is missing.
    """
    import json as _json
    raw = repo.get_setting("llm_models", "[]")
    try:
        return {"models": _json.loads(raw)}
    except Exception:
        return {"models": []}


@app.get("/api/topics/{topic_id}/outputs")
async def topic_outputs(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    """Media that actually exists on disk, per platform and per scene."""
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    data = repo.get_topic_outputs(topic_id)

    # The stored scene prompt is what the AI wrote; the composed one is what
    # ComfyUI actually received. Both matter when checking whether a picture
    # matches its line, and the composed text depends on the current style
    # bible, so it is derived here rather than stored.
    try:
        style = load_style_bible(topic.niche)
        for scene in data["scenes"]:
            composed, negative = build_comfy_prompt(scene.get("prompt") or "", style)
            scene["final_prompt"] = composed
            scene["final_negative"] = negative
    except Exception as e:  # a style problem must not hide the media list
        logger.warning(f"Could not compose scene prompts: {e}")
        for scene in data["scenes"]:
            scene.setdefault("final_prompt", "")
            scene.setdefault("final_negative", "")

    return data


@app.get("/api/videos")
async def list_videos(limit: int = 100, repo: TopicRepository = Depends(get_repo)):
    """Every topic's videos in one call for the Downloads library.

    Ready files carry download URLs; in-flight topics carry status plus
    scene asset counts so the page can show progress without extra calls.
    """
    out = []
    for topic in repo.get_topics(limit=limit):
        try:
            media = repo.get_topic_outputs(topic.id)
        except Exception:
            continue
        videos = []
        for v in media.get("videos", []):
            f = v.get("file") or {}
            videos.append({
                "platform": v.get("platform"),
                "ready": bool(v.get("ready")),
                "url": f.get("url"),
                "size_mb": f.get("size_mb"),
            })
        scenes = media.get("scenes", [])
        out.append({
            "topic_id": topic.id,
            "topic_text": topic.topic_text,
            "niche": topic.niche,
            "status": topic.status,
            "platforms": topic.platforms,
            "created_at": topic.created_at,
            "completed_at": topic.completed_at,
            "error_message": topic.error_message,
            "videos": videos,
            "images_done": sum(1 for s in scenes if s.get("image")),
            "audio_done": sum(1 for s in scenes if s.get("audio")),
            "scene_count": len(scenes),
            "ready_count": sum(1 for v in videos if v.get("ready")),
            # "Rendered" and "posted" are different facts. status='done' means
            # the file exists; this says a person has put it on its accounts.
            "uploaded_at": getattr(topic, "uploaded_at", None),
        })
    return {"videos": out}


class UploadMark(BaseModel):
    uploaded: bool = True


@app.patch("/api/videos/{topic_id}/uploaded")
async def mark_uploaded(topic_id: str, mark: UploadMark,
                        repo: TopicRepository = Depends(get_repo)):
    """Tick a reel as posted, so the Downloads page can track it.

    Only a finished video can be ticked. Ticking one that is still rendering
    would let the page report a reel as posted that has no file to post, which
    is the exact confusion this field exists to remove.
    """
    topic = repo.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if mark.uploaded:
        media = repo.get_topic_outputs(topic_id)
        if not any(v.get("ready") for v in media.get("videos", [])):
            raise HTTPException(
                status_code=409,
                detail="This reel has no finished video yet")
    if not repo.set_uploaded(topic_id, mark.uploaded):
        raise HTTPException(status_code=404, detail="Topic not found")
    return {"topic_id": topic_id, "uploaded": mark.uploaded,
            "uploaded_at": repo.get_topic(topic_id).uploaded_at}


# Style Bibles API
@app.get("/api/style-bibles/{niche}")
async def get_style_bible(niche: str):
    try:
        style = load_style_bible(niche)
        return style
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Style bible for {niche} not found")

@app.put("/api/style-bibles/{niche}")
async def update_style_bible(niche: str, update: StyleBibleUpdate):
    import yaml
    path = Path(f"style_bibles/{niche}.yaml")
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Style bible for {niche} not found")
    
    # Validate schema (basic)
    required_keys = ["niche", "visual_identity", "typography", "transitions", "audio", "platform_adjustments"]
    for key in required_keys:
        if key not in update.config:
            raise HTTPException(status_code=400, detail=f"Missing required key: {key}")
    
    with open(path, "w") as f:
        yaml.dump(update.config, f, default_flow_style=False)
    
    return {"niche": niche, "status": "updated"}

# Analytics API
@app.get("/api/analytics/summary")
async def analytics_summary(repo: TopicRepository = Depends(get_repo)):
    return repo.get_analytics_summary()

@app.get("/api/analytics/timeseries")
async def analytics_timeseries(days: int = 30, repo: TopicRepository = Depends(get_repo)):
    return repo.get_timeseries_data(days)

# Health check
@app.get("/health")
async def health():
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


# ---------- voices ----------
#
# The picker used to be a hardcoded list of ten names in the frontend, and
# models/voices.json was a list of the same ten. The installed voice pack
# actually holds 54 voices across nine languages, so 44 of them could be
# synthesized with from the API but could not be chosen from the UI. The
# catalog is read from the pack, so the page offers what is really installed.

_samples_lock = asyncio.Lock()
_kokoro_engine = None
_kokoro_lock = asyncio.Lock()


async def _kokoro():
    """The one Kokoro instance for this process.

    A fresh instance per request meant the 345MB model was reloaded on every
    call: measured at about 60s, paid by whoever first asked for a preview. The
    engine is cached on the instance, so the instance is what has to be shared.
    """
    global _kokoro_engine
    if _kokoro_engine is None:
        async with _kokoro_lock:
            if _kokoro_engine is None:
                from src.tts.kokoro_client import KokoroTTS
                _kokoro_engine = await asyncio.to_thread(KokoroTTS)
    return _kokoro_engine


async def _warm_voice_engine():
    """Load the TTS model in the background so the first preview is instant.

    Constructing KokoroTTS does not read the model -- it is loaded lazily on
    first use -- so warming has to actually ask the cached instance for the
    voice list, or it warms nothing and the first preview still pays for it.

    Best effort: a missing model must not stop the API from starting. The
    voices endpoint reports that case itself.
    """
    try:
        kokoro = await _kokoro()
        await asyncio.to_thread(kokoro.available_voices)
        logger.info("Voice engine warmed")
    except Exception as exc:
        logger.warning("Voice engine not warmed (%s); previews will be slow "
                       "or unavailable until the model is present", exc)


@app.on_event("startup")
async def _start_voice_warm():
    asyncio.create_task(_warm_voice_engine())


def _sample_dir() -> Path:
    # Under output/ so the existing static mount serves it, in a folder no
    # topic scan walks: everything else globs a specific topic directory.
    d = Path(settings.output_dir) / "_voice_samples"
    d.mkdir(parents=True, exist_ok=True)
    return d


@app.get("/api/voices")
async def list_voices():
    """Every installed voice, plus the sample sentences to audition them with."""
    from src.tts import voices as voice_catalog
    installed = await _installed_voices()
    voice_catalog.register_pack_ids(installed)
    return {
        "voices": voice_catalog.catalog(),
        "samples": voice_catalog.SAMPLE_SENTENCES,
        "niche_defaults": voice_catalog.NICHE_DEFAULT_VOICE,
        "installed": len(installed),
        "model_present": bool(installed),
    }


async def _installed_voices() -> List[str]:
    """The ids the voice pack reports, or nothing if the model is missing.

    Loading the model blocks for about a minute the first time, so it goes on a
    worker thread and a failure is not fatal: the catalog still describes the
    defaults and the sample endpoint is where the model being absent shows up.
    """
    try:
        kokoro = await _kokoro()
        return await asyncio.to_thread(kokoro.available_voices)
    except Exception as exc:
        logger.warning("Could not read the voice pack: %s", exc)
        return []


@app.get("/api/voices/{voice_id}/sample")
async def voice_sample(voice_id: str, sample: int = 0):
    """One of the catalog's sample sentences, read by one voice.

    Synthesized on first request and cached as a wav, so a voice you audition
    twice costs one read. The model is warmed at startup, so the first click is
    synthesis time rather than a model load.
    """
    from src.tts import voices as voice_catalog
    if sample < 0 or sample >= len(voice_catalog.SAMPLE_SENTENCES):
        raise HTTPException(400, f"sample must be 0-{len(voice_catalog.SAMPLE_SENTENCES) - 1}")
    text = voice_catalog.SAMPLE_SENTENCES[sample]
    path = _sample_dir() / f"{voice_id}_{sample}.wav"
    if path.exists() and path.stat().st_size > 44:  # more than a bare header
        return FileResponse(str(path), media_type="audio/wav")

    # Two browsers opening the same voice at once would otherwise both
    # synthesize into the same file and one would read a half-written wav.
    async with _samples_lock:
        if not (path.exists() and path.stat().st_size > 44):
            kokoro = await _kokoro()
            installed = await asyncio.to_thread(kokoro.available_voices)
            if installed and voice_id not in installed:
                raise HTTPException(404, f"voice {voice_id!r} is not installed")
            try:
                await kokoro.synthesize_with_timestamps(
                    text, voice=voice_id, output_path=path)
            except FileNotFoundError as exc:
                raise HTTPException(503, str(exc))
            except Exception as exc:
                logger.exception("voice sample failed for %s", voice_id)
                raise HTTPException(500, f"could not synthesize {voice_id!r}: {exc}")
    return FileResponse(str(path), media_type="audio/wav")

# Serve output files
output_dir = os.getenv("OUTPUT_DIR", "H:/AI REEL/output")
Path(output_dir).mkdir(parents=True, exist_ok=True)
def _topic_dir(output_root: str, topic) -> Path:
    """Where a topic's media lives: <output>/<niche>/<topic-id>.

    Grouped by niche so the output folder can be browsed by subject. Falls back
    to the old flat <output>/<topic-id> when a topic was rendered before the
    niche folders existed.
    """
    root = Path(output_root)
    niche = re.sub(r"[^0-9A-Za-z _.\-]", " ", (getattr(topic, "niche", "") or ""))
    niche = re.sub(r"\s+", " ", niche).strip(" ._-").lower() or "general"
    nested = root / niche / topic.id
    if nested.exists():
        return nested
    flat = root / topic.id
    return flat if flat.exists() else nested


app.mount("/output", StaticFiles(directory=output_dir), name="output")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
