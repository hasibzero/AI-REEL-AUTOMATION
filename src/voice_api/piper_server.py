"""Separate local TTS voice API on :5003 (Piper engine).

Why Piper and not Coqui XTTS here: Coqui's `TTS` package ships as source
and needs MSVC C++ to build; this box has no compiler and C: is full so
Build Tools cannot be installed. Piper ships prebuilt wheels, runs fully
offline on CPU, and serves the exact endpoint contract the Remotion
`coqui-tts` provider already calls -- so the provider needed zero changes:

  GET  /            connectivity probe (remotion testConnection hits root)
  GET  /health
  POST /api/tts     JSON {text, speaker, language, speed} -> wav bytes

Voice weights live in H:\\AI REEL\\models\\piper (NOT C:, which is full).
Run (own venv, so the pipeline venv's pinned torch is untouched):
  H:\\AI REEL\\coqui-venv\\Scripts\\python.exe -m uvicorn ^
    src.voice_api.piper_server:app --host 0.0.0.0 --port 5003
"""

import logging
import os
import tempfile
import wave
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, FastAPI
from fastapi.responses import FileResponse, JSONResponse

logger = logging.getLogger("piper-api")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

app = FastAPI(title="AI Reel Piper TTS (separate :5003 slot)", version="1.0.0")

_REPO_ROOT = Path(__file__).parent.parent.parent
MODEL_DIR = Path(os.getenv("PIPER_MODEL_DIR", str(_REPO_ROOT / "models" / "piper")))
MODEL_PATH = Path(os.getenv("PIPER_MODEL", str(MODEL_DIR / "en_US-lessac-medium.onnx")))

_voice = None
MAX_CHARS = int(os.getenv("VOICE_MAX_CHARS", "2000"))


def voice():
    global _voice
    if _voice is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(f"Piper model not found at {MODEL_PATH}")
        from piper import PiperVoice

        logger.info("Loading Piper voice: %s", MODEL_PATH)
        _voice = PiperVoice.load(str(MODEL_PATH))
    return _voice


def _cleanup(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


@app.get("/")
async def root() -> dict:
    return {"status": "ok", "engine": "piper", "model_loaded": _voice is not None}


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "model_loaded": _voice is not None}


@app.post("/api/tts")
async def tts(payload: dict, background: BackgroundTasks):
    text = (payload.get("text") or "").strip()
    if not text:
        return JSONResponse({"error": "text is required"}, status_code=400)
    if len(text) > MAX_CHARS:
        return JSONResponse(
            {"error": f"text too long ({len(text)} > {MAX_CHARS} chars)"},
            status_code=413,
        )
    try:
        speed = float(payload.get("speed") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    speed = min(max(speed, 0.25), 4.0)

    try:
        v = voice()
        fd, tmp = tempfile.mkstemp(prefix="piper_", suffix=".wav")
        os.close(fd)
        # length_scale is inverse speed: <1 faster, >1 slower.
        from piper.config import SynthesisConfig

        syn_config = SynthesisConfig(length_scale=1.0 / speed)
        with wave.open(tmp, "wb") as wav:
            v.synthesize_wav(text, wav, syn_config=syn_config)
        background.add_task(_cleanup, tmp)
        logger.info("tts: %d chars -> %s", len(text), tmp)
        return FileResponse(tmp, media_type="audio/wav", filename="tts.wav")
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=503)
    except Exception as e:  # noqa: BLE001 - surfaced as API error
        logger.exception("tts failed")
        return JSONResponse({"error": f"tts failed: {e}"}, status_code=500)
