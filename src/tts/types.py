"""Shared TTS types."""
from dataclasses import dataclass
from typing import List


@dataclass
class TTSResult:
    audio_path: str
    duration: float
    word_timestamps: List[dict]