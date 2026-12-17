"""Fish Speech client - SOTA quality voice cloning.

Requires: pip install fish-speech
Model: Download from https://huggingface.co/fishaudio/fish-speech-1.5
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


class FishSpeechClient:
    """Fish Speech - High-quality voice cloning, 8 languages."""

    def __init__(
        self,
        model_path: str = "",
        device: str = "cuda",
        precision: str = "half",
    ):
        self.model_path = model_path or os.getenv("FISH_SPEECH_MODEL_PATH", "")
        self.device = device
        self.precision = precision
        self._model = None
        self._lock = asyncio.Lock()

    def _load_model(self):
        """Load Fish Speech model (blocking)."""
        if not self.model_path:
            raise RuntimeError("Fish Speech model path not configured (set FISH_SPEECH_MODEL_PATH or fish_speech_model_path in .env)")
        
        path = Path(self.model_path)
        if not path.exists():
            raise FileNotFoundError(f"Fish Speech model not found: {path}")

        try:
            from fish_speech.inference import FishSpeechInference
        except ImportError:
            raise RuntimeError("fish-speech not installed. Run: pip install fish-speech")

        logger.info(f"Loading Fish Speech model: {path}")
        self._model = FishSpeechInference(
            model_path=str(path),
            device=self.device,
            precision=self.precision,
        )

    async def _ensure_loaded(self):
        """Lazily load model on first use."""
        if self._model is None:
            async with self._lock:
                if self._model is None:
                    await asyncio.to_thread(self._load_model)

    def available_voices(self) -> List[str]:
        """Fish Speech uses voice cloning - any reference audio works."""
        return ["cloned_voice"]

    async def synthesize_with_timestamps(
        self,
        text: str,
        voice: str = "cloned_voice",
        speed: float = 1.0,
        output_path: Optional[Path] = None,
        reference_audio: Optional[str] = None,
        **kwargs
    ) -> TTSResult:
        await self._ensure_loaded()

        if output_path is None:
            output_path = Path(tempfile.gettempdir()) / f"fish_{abs(hash(text))}.wav"

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        ref_audio = reference_audio or kwargs.get("speaker_wav")
        if not ref_audio:
            raise ValueError("Fish Speech requires reference_audio for voice cloning")

        start = time.time()

        try:
            # Run in thread to avoid blocking event loop
            await asyncio.to_thread(
                self._model.generate,
                text=text,
                reference_audio=ref_audio,
                output_path=str(output_path),
            )
        except Exception as e:
            logger.error(f"Fish Speech synthesis failed: {e}")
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


def probe_fish_speech(model_path: str = "") -> dict:
    """Check if Fish Speech model loads."""
    path = model_path or os.getenv("FISH_SPEECH_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    
    try:
        from fish_speech.inference import FishSpeechInference
        model = FishSpeechInference(model_path=path, device="cpu", precision="half")
        return {"up": True, "model": Path(path).stem}
    except ImportError:
        return {"up": False, "detail": "fish-speech not installed"}
    except Exception as e:
        return {"up": False, "detail": type(e).__name__}