import subprocess
import json
import asyncio
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional
import logging

logger = logging.getLogger(__name__)


@dataclass
class TTSResult:
    audio_path: str
    duration: float
    word_timestamps: List[dict]


class KokoroTTS:
    def __init__(self, model_path: str = "kokoro-v0_19.onnx", voices_path: str = "voices.json"):
        self.model_path = model_path
        self.voices = self._load_voices(voices_path)

    async def synthesize_with_timestamps(
        self, 
        text: str, 
        voice: str = "af_bella",
        speed: float = 1.0, 
        output_path: Path = None
    ) -> TTSResult:
        if output_path is None:
            output_path = Path(f"/tmp/tts_{hash(text)}.wav")
        
        output_path.parent.mkdir(parents=True, exist_ok=True)
        timestamps_path = output_path.with_suffix(".json")
        
        # Use kokoro-onnx CLI
        cmd = [
            "kokoro-onnx",
            "--text", text,
            "--voice", voice,
            "--speed", str(speed),
            "--output", str(output_path),
            "--output-json", str(timestamps_path)
        ]
        
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, 
                stdout=asyncio.subprocess.PIPE, 
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await proc.communicate()
            
            if proc.returncode != 0:
                error_msg = stderr.decode() if stderr else "Unknown error"
                logger.error(f"Kokoro synthesis failed: {error_msg}")
                raise RuntimeError(f"Kokoro synthesis failed: {error_msg}")
            
            # Parse timestamps
            word_timestamps = []
            if timestamps_path.exists():
                with open(timestamps_path) as f:
                    data = json.load(f)
                    word_timestamps = data.get("words", [])
            
            # Get duration via ffprobe
            duration = await self._get_audio_duration(output_path)
            
            return TTSResult(
                audio_path=str(output_path),
                duration=duration,
                word_timestamps=word_timestamps
            )
        except FileNotFoundError:
            raise RuntimeError("kokoro-onnx not found. Install with: pip install kokoro-onnx")

    async def _get_audio_duration(self, path: Path) -> float:
        cmd = [
            "ffprobe", "-v", "error", 
            "-show_entries", "format=duration", 
            "-of", "default=noprint_wrappers=1:nokey=1", 
            str(path)
        ]
        try:
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE)
            stdout, _ = await proc.communicate()
            return float(stdout.decode().strip())
        except Exception:
            return 0.0

    def _load_voices(self, path: str) -> dict:
        try:
            with open(path) as f:
                return json.load(f)
        except FileNotFoundError:
            logger.warning(f"Voices file not found at {path}, using defaults")
            return {}

    def _voice_for_niche(self, niche: str) -> str:
        voices = {
            "science": "af_bella",
            "love": "af_heart",
            "health": "am_michael",
            "quotes": "af_nicole",
        }
        return voices.get(niche, "af_bella")