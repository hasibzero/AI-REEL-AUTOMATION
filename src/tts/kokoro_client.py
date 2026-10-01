import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional
import logging

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent


def _default_model_path() -> str:
    return os.getenv("KOKORO_MODEL_PATH", str(_REPO_ROOT / "models" / "kokoro-v0_19.onnx"))


def _default_voices_path() -> str:
    return os.getenv("KOKORO_VOICES_PATH", str(_REPO_ROOT / "models" / "voices-v1.0.bin"))


@dataclass
class TTSResult:
    audio_path: str
    duration: float
    word_timestamps: List[dict]


class KokoroTTS:
    """Kokoro TTS via the kokoro-onnx Python API (no CLI needed).

    Word-level timestamps are NOT produced by the model; use
    TTSService (Whisper alignment) to fill them in.
    """

    def __init__(self, model_path: Optional[str] = None, voices_path: Optional[str] = None):
        self.model_path = model_path or _default_model_path()
        self.voices_path = voices_path or _default_voices_path()
        self._engine = None

    def _engine_lazy(self):
        if self._engine is None:
            if not Path(self.model_path).exists():
                raise FileNotFoundError(
                    f"Kokoro model not found at {self.model_path} "
                    f"(set KOKORO_MODEL_PATH)"
                )
            if not Path(self.voices_path).exists():
                raise FileNotFoundError(
                    f"Kokoro voices not found at {self.voices_path} "
                    f"(set KOKORO_VOICES_PATH)"
                )
            from kokoro_onnx import Kokoro
            logger.info(f"Loading Kokoro model: {self.model_path}")
            self._engine = Kokoro(self.model_path, self.voices_path)
        return self._engine

    def available_voices(self) -> List[str]:
        try:
            return self._engine_lazy().get_voices()
        except Exception as e:
            logger.warning(f"Could not list Kokoro voices: {e}")
            return []

    async def synthesize_with_timestamps(
        self,
        text: str,
        voice: str = "af_jessica",
        speed: float = 1.0,
        output_path: Optional[Path] = None,
    ) -> TTSResult:
        if output_path is None:
            output_path = _REPO_ROOT / "output" / "_tmp" / f"tts_{abs(hash(text))}.wav"

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        engine = await asyncio.to_thread(self._engine_lazy)

        if voice not in engine.get_voices():
            logger.warning(f"Voice '{voice}' not available, falling back to af_jessica")
            voice = "af_jessica"

        audio, sample_rate = await asyncio.to_thread(engine.create, text, voice, speed)

        import soundfile as sf
        await asyncio.to_thread(sf.write, str(output_path), audio, sample_rate)

        duration = float(len(audio) / sample_rate)
        # A zero-length file satisfies "the path exists" and then breaks the
        # render, minutes later, with a confusing FFmpeg error. Catch it here
        # where the cause is still obvious, and clear the bad file so a retry
        # does not find it already written.
        if duration <= 0.0 or not output_path.exists() or output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
            raise ValueError(
                f"Kokoro produced no audio for {len(text)} chars "
                f"(voice={voice}); refusing to write an empty scene")
        logger.info(f"Kokoro synthesized {len(text)} chars -> {output_path} ({duration:.1f}s)")

        return TTSResult(
            audio_path=str(output_path),
            duration=duration,
            word_timestamps=[]  # filled by Whisper alignment in TTSService
        )

    def _voice_for_niche(self, niche: str) -> str:
        # Only the two changes that measured better are kept. Measured on real
        # narration from each niche, pitch range being what a listener hears as
        # expression:
        #
        #   love              af_heart  92Hz -> af_nicole  212Hz   (+130%)
        #   personal_finance  am_adam  104Hz -> am_fenrir  117Hz   (+13%)
        #
        # Everything else is left alone. af_jessica was tried for science on the
        # strength of one test sentence and came out 136Hz against af_bella's
        # 138Hz -- no gain -- so that guess was reverted rather than kept on the
        # strength of the first measurement.
        #
        # af_nicole is the trade to be aware of: it is by far the most
        # expressive voice here and also the slowest, reading the same line in
        # 6.8s where af_heart took 4.7s. Caption timing follows the audio
        # (Whisper re-aligns), so a longer read costs runtime, not sync.
        #
        # Any of these can be overridden per topic from the topic page.
        voices = {
            "love": "af_nicole",              # was af_heart
            "personal_finance": "am_fenrir",  # was am_adam
            "science": "af_bella",
            "health": "am_michael",
            "quotes": "af_nicole",
            "legal_drama": "bm_george",
        }
        return voices.get(niche, "af_bella")
