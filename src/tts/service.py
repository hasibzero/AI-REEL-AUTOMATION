from src.tts.kokoro_client import KokoroTTS, TTSResult
from src.tts.whisper_align import WhisperAligner, AlignedWord
from pathlib import Path
from typing import List
import logging

logger = logging.getLogger(__name__)


class TTSService:
    def __init__(self):
        self.kokoro = KokoroTTS()
        self.whisper = WhisperAligner("base")

    async def synthesize(self, text: str, niche: str, output_path: Path) -> TTSResult:
        # 1. Generate with Kokoro (fast, has timestamps)
        kokoro_result = await self.kokoro.synthesize_with_timestamps(
            text, 
            voice=self.kokoro._voice_for_niche(niche),
            output_path=output_path
        )
        
        # 2. If Kokoro timestamps look good, use them
        if self._validate_timestamps(kokoro_result.word_timestamps, text):
            logger.info("Kokoro timestamps validated successfully")
            return kokoro_result
        
        # 3. Fallback: Whisper alignment for accuracy
        logger.info("Kokoro timestamps insufficient, using Whisper alignment...")
        aligned = await self.whisper.align(output_path, text)
        word_timestamps = [
            {"word": w.word, "start": w.start, "end": w.end} 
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