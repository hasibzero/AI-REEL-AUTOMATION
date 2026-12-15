import whisper
import torch
from pathlib import Path
from dataclasses import dataclass
from typing import List
import logging

logger = logging.getLogger(__name__)


@dataclass
class AlignedWord:
    word: str
    start: float
    end: float
    confidence: float


class WhisperAligner:
    def __init__(self, model_size: str = "base"):
        self.model = None
        self.model_size = model_size
        self.device = "cuda" if torch.cuda.is_available() else "cpu"

    def _load_model(self):
        if self.model is None:
            logger.info(f"Loading Whisper {self.model_size} model on {self.device}")
            self.model = whisper.load_model(self.model_size, device=self.device)

    async def align(self, audio_path: Path, text: str) -> List[AlignedWord]:
        self._load_model()
        
        try:
            # Run in thread pool to avoid blocking
            import asyncio
            result = await asyncio.to_thread(
                self.model.transcribe,
                str(audio_path),
                word_timestamps=True,
                language="en",
                verbose=False
            )
            
            words = []
            for segment in result.get("segments", []):
                for w in segment.get("words", []):
                    words.append(AlignedWord(
                        word=w["word"].strip(),
                        start=w["start"],
                        end=w["end"],
                        confidence=w.get("probability", 1.0)
                    ))
            
            return self._correct_alignment(words, text)
        except Exception as e:
            logger.error(f"Whisper alignment failed: {e}")
            raise

    def _correct_alignment(self, words: List[AlignedWord], expected_text: str) -> List[AlignedWord]:
        # Simple alignment correction - match expected words to transcribed words
        expected_words = expected_text.split()
        if len(words) == len(expected_words):
            # Perfect match, just update text
            for i, w in enumerate(words):
                w.word = expected_words[i]
        return words