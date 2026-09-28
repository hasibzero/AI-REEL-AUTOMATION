from src.tts.kokoro_client import KokoroTTS, TTSResult
from src.tts.whisper_align import WhisperAligner, AlignedWord
from src.utils.cancellation import JobCancelled
from pathlib import Path
from typing import List
import logging

logger = logging.getLogger(__name__)


class TTSService:
    def __init__(self):
        self.kokoro = KokoroTTS()
        self.whisper = WhisperAligner("base")

    async def synthesize(self, text: str, niche: str, output_path: Path,
                        voice_override: str = None, cancel_check=None) -> TTSResult:
        # 1. Generate with Kokoro (library API; no word timestamps from model)
        kokoro_result = await self.kokoro.synthesize_with_timestamps(
            text,
            voice=voice_override or self.kokoro._voice_for_niche(niche),
            output_path=output_path
        )

        # Whisper alignment is the slow part of a voice job; honour a cancel
        # that arrived while Kokoro was running.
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
            audio_path=kokoro_result.audio_path,
            duration=kokoro_result.duration,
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