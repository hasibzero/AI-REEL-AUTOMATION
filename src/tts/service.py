from src.tts.kokoro_client import KokoroTTS
from src.tts.piper_client import PiperTTS
from src.tts.coqui_client import CoquiTTS
from src.tts.whisper_align import WhisperAligner, AlignedWord
from src.tts.types import TTSResult
from src.utils.cancellation import JobCancelled
from pathlib import Path
from typing import List, Literal, Optional
import logging
import re

logger = logging.getLogger(__name__)

TTSEngine = Literal["kokoro", "piper", "coqui"]


def spoken_text(narration: str) -> str:
    """Narration as the voice should say it.

    Memory-niche scripts carry " / " breath marks: short written lines. The
    mark itself must never be spoken -- Kokoro would read it as "slash". A
    breath boundary still needs a small spoken pause, though: flattening every
    breath into one sentence makes the read rushed and mechanical. Use a comma
    when the next breath continues the thought, and a sentence stop when the
    source already ended the thought. Only standalone slashes count, so
    "and/or" survives.

    Written punctuation is also normalized here because curly quotes, long
    dashes, and repeated whitespace are common in model output but produce
    inconsistent prosody across TTS backends.
    """
    text = (narration or "").replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", ", ").replace("\u2013", ", ")
    # Colons and semicolons are useful in written copy but make a short
    # narration sound like it is being read from a page. Give Kokoro the
    # lighter pause a person would use aloud.
    text = text.replace(";", ",").replace(":", ",")
    text = re.sub(r"\s+/\s+", " / ", text)

    def replace_breath(match: re.Match[str]) -> str:
        before = match.string[:match.start()].rstrip()
        return ". " if before.endswith((".", "!", "?")) else ", "

    text = re.sub(r"\s+/\s+", replace_breath, text)
    text = re.sub(r"\s+([,.;!?])", r"\1", text)
    text = re.sub(r"([,.;!?]){2,}", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,")
    if text and text[-1] not in ".!?\"'":
        text += "."
    return text


class TTSService:
    def __init__(self, default_engine: TTSEngine = "kokoro"):
        self.kokoro = KokoroTTS()
        self.piper = PiperTTS()
        self.coqui = CoquiTTS()
        self.whisper = WhisperAligner("base")
        self.default_engine = default_engine

    def get_engine(self, engine: TTSEngine):
        """Get TTS engine by name."""
        engines = {
            "kokoro": self.kokoro,
            "piper": self.piper,
            "coqui": self.coqui,
        }
        if engine not in engines:
            raise ValueError(f"Unknown TTS engine: {engine}. Available: {list(engines.keys())}")
        return engines[engine]

    def available_voices(self, engine: TTSEngine) -> List[str]:
        """Get available voices for an engine."""
        return self.get_engine(engine).available_voices()

    def all_available_voices(self) -> dict:
        """Get all available voices grouped by engine."""
        return {
            "kokoro": self.kokoro.available_voices(),
            "piper": self.piper.available_voices(),
            "coqui": self.coqui.available_voices(),
        }

    async def synthesize(
        self,
        text: str,
        niche: str,
        output_path: Path,
        engine: TTSEngine = "kokoro",
        voice_override: Optional[str] = None,
        speed: float = 1.0,
        cancel_check=None,
        **kwargs
    ):
        """Synthesize speech with selected engine and voice.

        Args:
            text: Narration text
            niche: Topic niche (for default voice selection)
            output_path: Output audio file path
            engine: TTS engine ("kokoro", "piper", "coqui")
            voice_override: Specific voice to use (overrides niche default)
            speed: Speech speed multiplier
            cancel_check: Optional cancellation callback
            **kwargs: Engine-specific args (e.g., speaker_wav for Coqui voice cloning)
        """
        text = spoken_text(text)
        tts_engine = self.get_engine(engine)

        # Determine voice
        if voice_override:
            voice = voice_override
        elif engine == "kokoro":
            voice = self.kokoro._voice_for_niche(niche)
        elif engine == "piper":
            voice = "en_US-lessac-medium"  # default Piper voice
        elif engine == "coqui":
            voice = "en_female_1"  # default Coqui speaker
        else:
            voice = "default"

        logger.info(f"Synthesizing with {engine} voice={voice} speed={speed}")

        # Filter kwargs based on engine - only Coqui supports speaker_wav
        engine_kwargs = {}
        if engine == "coqui":
            engine_kwargs = {k: v for k, v in kwargs.items() if k in ("speaker_wav", "language")}
        
        # 1. Generate audio
        tts_result = await tts_engine.synthesize_with_timestamps(
            text,
            voice=voice,
            speed=speed,
            output_path=output_path,
            **engine_kwargs
        )

        # Whisper alignment is the slow part of a voice job; honour a cancel
        # that arrived while TTS was running.
        if cancel_check is not None and cancel_check():
            raise JobCancelled("voice job cancelled before alignment")

        # 2. Whisper alignment for accurate word timestamps (captions)
        logger.info("Running Whisper alignment for word timestamps...")
        aligned = await self.whisper.align(output_path, text)
        word_timestamps = [
            {"word": w.word, "start": float(w.start), "end": float(w.end)}
            for w in aligned
        ]

        return TTSResult(
            audio_path=tts_result.audio_path,
            duration=tts_result.duration,
            word_timestamps=word_timestamps
        )

    def _validate_timestamps(self, timestamps: List[dict], text: str) -> bool:
        if not timestamps:
            return False

        expected_words = len(text.split())
        actual_words = len(timestamps)

        # Need at least 50% of expected words
        if actual_words < expected_words * 0.5:
            return False

        # Check for reasonable timing (no huge gaps > 2 seconds)
        for i in range(1, len(timestamps)):
            gap = timestamps[i]["start"] - timestamps[i-1]["end"]
            if gap > 2.0:
                return False

        # Check timestamps are monotonic
        for i in range(1, len(timestamps)):
            if timestamps[i]["start"] < timestamps[i-1]["start"]:
                return False

        return True