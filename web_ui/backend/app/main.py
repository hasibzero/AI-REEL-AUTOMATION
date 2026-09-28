from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import json
import asyncio
import sqlite3
import os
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
from src.style_bible.loader import load_style_bible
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
    caption_position: str = "mixed"  # top | middle | bottom | mixed (AI-varied)
    voice: Optional[str] = None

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

class SceneCaptionUpdate(BaseModel):
    caption_position: str

# Dependency
def get_repo():
    return TopicRepository(DB_PATH, output_dir=settings.output_dir)

# Simple SQLite-based job queue
def enqueue_script_job(topic_id: str, niche: str, topic_text: str, platforms: List[str]):
    """Enqueue script job directly to SQLite queue"""
    job_id = str(uuid.uuid4())
    payload = {
        "topic_id": topic_id,
        "niche": niche,
        "topic": topic_text,
        "platforms": platforms
    }
    with sqlite3.connect(os.getenv("DB_PATH", "H:/AI REEL/data/topics.db")) as conn:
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
        with sqlite3.connect(settings.db_path) as conn:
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
    app.state.watcher = asyncio.create_task(_watch_changes())


@app.on_event("shutdown")
async def _stop_watcher():
    task = getattr(app.state, "watcher", None)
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
    topic_id = repo.create_topic(topic.niche, topic.topic_text, topic.platforms,
                                 topic.caption_position, topic.voice)
    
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
    if topic.status in ("rendering", "done"):
        raise HTTPException(status_code=409, detail="Too late to change settings: video already rendered")
    repo.update_topic_settings(topic_id, update.caption_position, update.voice)
    return {"topic_id": topic_id, "caption_position": update.caption_position, "voice": update.voice}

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
    }


@app.get("/api/topics/{topic_id}/outputs")
async def topic_outputs(topic_id: str, repo: TopicRepository = Depends(get_repo)):
    """Media that actually exists on disk, per platform and per scene."""
    if not repo.get_topic(topic_id):
        raise HTTPException(status_code=404, detail="Topic not found")
    return repo.get_topic_outputs(topic_id)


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

# Serve output files
output_dir = os.getenv("OUTPUT_DIR", "H:/AI REEL/output")
Path(output_dir).mkdir(parents=True, exist_ok=True)
app.mount("/output", StaticFiles(directory=output_dir), name="output")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
