"""Coqui XTTS v2 client - Voice cloning in 17 languages.

Requires: pip install coqui-tts
Model: Download from https://huggingface.co/coqui/XTTS-v2
"""
import asyncio
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import List, Optional

from src.tts.types import TTSResult

logger = logging.getLogger(__name__)


class XTTSClient:
    """Coqui XTTS v2 - 17 languages, voice cloning from 6s reference audio."""

    def __init__(
        self,
        model_path: str = "",
        speaker_wav: str = "",
        language: str = "en",
        gpu: bool = True,
    ):
        self.model_path = model_path or os.getenv("XTTS_MODEL_PATH", "")
        self.speaker_wav = speaker_wav or os.getenv("XTTS_SPEAKER_WAV", "")
        self.language = language
        self.gpu = gpu
        self._tts = None
        self._lock = asyncio.Lock()

    def _load_model(self):
        """Load XTTS model (blocking)."""
        if not self.model_path:
            raise RuntimeError("XTTS model path not configured (set XTTS_MODEL_PATH or xtts_model_path in .env)")
        
        path = Path(self.model_path)
        if not path.exists():
            raise FileNotFoundError(f"XTTS model not found: {path}")

        try:
            from TTS.api import TTS
        except ImportError:
            raise RuntimeError("coqui-tts not installed. Run: pip install coqui-tts")

        logger.info(f"Loading XTTS v2 model: {path}")
        self._tts = TTS(model_path=str(path), config_path=str(path / "config.json"), gpu=self.gpu)

    async def _ensure_loaded(self):
        """Lazily load model on first use."""
        if self._tts is None:
            async with self._lock:
                if self._tts is None:
                    await asyncio.to_thread(self._load_model)

    def available_voices(self) -> List[str]:
        """XTTS uses voice cloning - any speaker_wav works."""
        return ["cloned_voice"]

    async def synthesize_with_timestamps(
        self,
        text: str,
        voice: str = "cloned_voice",
        speed: float = 1.0,
        output_path: Optional[Path] = None,
        speaker_wav: Optional[str] = None,
        language: Optional[str] = None,
    ) -> TTSResult:
        await self._ensure_loaded()

        if output_path is None:
            output_path = Path(tempfile.gettempdir()) / f"xtts_{abs(hash(text))}.wav"

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        spk_wav = speaker_wav or self.speaker_wav
        if not spk_wav:
            raise ValueError("XTTS requires a speaker_wav for voice cloning (set XTTS_SPEAKER_WAV or pass speaker_wav)")

        lang = language or self.language
        start = time.time()

        try:
            # Run in thread to avoid blocking event loop
            await asyncio.to_thread(
                self._tts.tts_to_file,
                text=text,
                speaker_wav=spk_wav,
                language=lang,
                file_path=str(output_path),
                speed=speed,
            )
        except Exception as e:
            logger.error(f"XTTS synthesis failed: {e}")
            raise

        duration = time.time() - start

        # Get actual duration from file
        try:
            import soundfile as sf
            info = sf.info(str(output_path))
            duration = info.duration
        except Exception:
            pass

        return TTSResult(
            audio_path=str(output_path),
            duration=duration,
            word_timestamps=[],  # Filled by Whisper alignment in TTSService
        )


def probe_xtts(model_path: str = "") -> dict:
    """Check if XTTS model loads."""
    path = model_path or os.getenv("XTTS_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    
    try:
        from TTS.api import TTS
        tts = TTS(model_path=path, config_path=str(Path(path) / "config.json"), gpu=False)
        return {"up": True, "model": Path(path).stem, "languages": tts.languages}
    except ImportError:
        return {"up": False, "detail": "coqui-tts not installed"}
    except Exception as e:
        return {"up": False, "detail": type(e).__name__}