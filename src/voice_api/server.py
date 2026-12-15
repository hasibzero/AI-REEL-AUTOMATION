"""Shared local voice + captions HTTP API (OpenAI-compatible subset).

One service, both apps: the AI Reel pipeline and the Remotion studio app use
the SAME Kokoro ONNX weights and the SAME Whisper model instead of each
bundling its own engine.

Endpoints (all local, no key needed):
  GET  /health
  GET  /v1/models
  POST /v1/audio/speech          Kokoro TTS -> audio bytes
         JSON: {model, input, voice, speed, response_format}
  POST /v1/audio/transcriptions  Whisper base -> verbose_json w/ word timings
         multipart: file, model, language, response_format

Run (from H:\\AI REEL, venv python):
  python -m uvicorn src.voice_api.server:app --host 0.0.0.0 --port 8881

Engines load lazily on first request (Kokoro ~345MB, Whisper base) so the
process boots fast and PM2 health checks pass before models are in RAM.
"""

import logging
import os
import tempfile
import time
from pathlib import Path
from typing import List, Optional

from fastapi import BackgroundTasks, FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from src.tts.kokoro_client import KokoroTTS
from src.tts.whisper_align import WhisperAligner

logger = logging.getLogger("voice-api")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

app = FastAPI(title="AI Reel Voice API (shared)", version="1.0.0")

_REPO_ROOT = Path(__file__).parent.parent.parent

_kokoro: Optional[KokoroTTS] = None
_whisper: Optional[WhisperAligner] = None

MAX_CHARS = int(os.getenv("VOICE_MAX_CHARS", "5000"))


def kokoro() -> KokoroTTS:
    global _kokoro
    if _kokoro is None:
        _kokoro = KokoroTTS()
    return _kokoro


def whisper() -> WhisperAligner:
    global _whisper
    if _whisper is None:
        _whisper = WhisperAligner(os.getenv("WHISPER_MODEL", "base"))
    return _whisper


def _cleanup(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "kokoro_loaded": _kokoro is not None and _kokoro._engine is not None,
        "whisper_loaded": _whisper is not None and _whisper.model is not None,
    }


@app.get("/v1/models")
async def list_models() -> dict:
    return {
        "object": "list",
        "data": [
            {"id": "kokoro", "object": "model", "owned_by": "local"},
            {"id": "whisper-base", "object": "model", "owned_by": "local"},
        ],
    }


@app.post("/v1/audio/speech")
async def create_speech(payload: dict, background: BackgroundTasks):
    text = (payload.get("input") or "").strip()
    if not text:
        return JSONResponse({"error": "input text is required"}, status_code=400)
    if len(text) > MAX_CHARS:
        return JSONResponse(
            {"error": f"input too long ({len(text)} > {MAX_CHARS} chars)"},
            status_code=413,
        )
    voice = payload.get("voice") or "af_jessica"
    try:
        speed = float(payload.get("speed") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    speed = min(max(speed, 0.25), 4.0)

    try:
        engine = kokoro()
        voices = engine.available_voices()
        if voices and voice not in voices:
            logger.warning("Voice '%s' unknown, falling back to af_jessica", voice)
            voice = "af_jessica"

        fd, tmp = tempfile.mkstemp(prefix="voice_", suffix=".wav")
        os.close(fd)
        result = await engine.synthesize_with_timestamps(
            text, voice=voice, speed=speed, output_path=Path(tmp)
        )
        background.add_task(_cleanup, tmp)
        logger.info("speech: %d chars voice=%s -> %s", len(text), voice, tmp)
        return FileResponse(
            tmp,
            media_type="audio/wav",
            filename=f"voice_{int(time.time())}.wav",
            headers={"X-Duration-Seconds": str(result.duration)},
        )
    except FileNotFoundError as e:
        logger.error("Kokoro weights missing: %s", e)
        return JSONResponse({"error": str(e)}, status_code=503)
    except Exception as e:  # noqa: BLE001 - surfaced as API error
        logger.exception("speech failed")
        return JSONResponse({"error": f"synthesis failed: {e}"}, status_code=500)


def _segments_from_words(
    words: List[dict], max_gap: float = 0.8, max_words: int = 12
) -> List[dict]:
    """Fold a flat word list into caption segments (gap- or length-bounded)."""
    segments: List[dict] = []
    current: List[dict] = []
    seg_start = 0.0
    for i, w in enumerate(words):
        if not current:
            seg_start = float(w["start"])
        else:
            gap = float(w["start"]) - float(current[-1]["end"])
        if current and (gap > max_gap or len(current) >= max_words):
            segments.append(_make_segment(len(segments), current, seg_start))
            current = []
            seg_start = float(w["start"])
        current.append(
            {
                "word": w["word"],
                "start": float(w["start"]),
                "end": float(w["end"]),
                "probability": float(w.get("probability", 1.0)),
            }
        )
    if current:
        segments.append(_make_segment(len(segments), current, seg_start))
    return segments


def _make_segment(seg_id: int, words: List[dict], start: float) -> dict:
    return {
        "id": seg_id,
        "seek": 0,
        "start": start,
        "end": words[-1]["end"],
        "text": " ".join(w["word"] for w in words).strip(),
        "tokens": [],
        "temperature": 0.0,
        "avg_logprob": 0.0,
        "compression_ratio": 0.0,
        "no_speech_prob": 0.0,
        "words": words,
    }


@app.post("/v1/audio/transcriptions")
async def create_transcription(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    model: str = Form("whisper-base"),
    language: str = Form("en"),
    response_format: str = Form("verbose_json"),
):
    suffix = Path(file.filename or "audio.wav").suffix or ".wav"
    fd, tmp = tempfile.mkstemp(prefix="stt_", suffix=suffix)
    os.close(fd)
    try:
        with open(tmp, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                f.write(chunk)
        background.add_task(_cleanup, tmp)

        aligned = await whisper().align(Path(tmp), "")
        words = [
            {
                "word": w.word,
                "start": float(w.start),
                "end": float(w.end),
                "probability": float(w.confidence),
            }
            for w in aligned
        ]
        duration = words[-1]["end"] if words else 0.0
        text = " ".join(w["word"] for w in words)
        logger.info("transcription: %s -> %d words", file.filename, len(words))

        if response_format == "verbose_json":
            return {
                "task": "transcribe",
                "language": language,
                "duration": duration,
                "text": text,
                "segments": _segments_from_words(words),
                "words": words,
            }
        return {"text": text}
    except Exception as e:  # noqa: BLE001 - surfaced as API error
        logger.exception("transcription failed")
        _cleanup(tmp)
        return JSONResponse({"error": f"transcription failed: {e}"}, status_code=500)
