"""Piper TTS client - fast, CPU-friendly, good quality."""
import asyncio
import logging
import os
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional

from src.tts.types import TTSResult

logger = logging.getLogger(__name__)


class PiperTTS:
    """Piper TTS via CLI (piper-tts package)."""

    def __init__(self, model_dir: Optional[str] = None):
        # Check multiple locations for voice models
        self.model_dirs = []
        if model_dir:
            self.model_dirs.append(Path(model_dir))
        # Default locations
        self.model_dirs.append(Path.home() / ".local" / "share" / "piper")
        self.model_dirs.append(Path(os.getenv("APPDATA", "")) / "piper")
        self.model_dirs.append(Path.cwd())  # Current working directory
        # Ensure dirs exist
        for d in self.model_dirs:
            d.mkdir(parents=True, exist_ok=True)

    def available_voices(self) -> List[str]:
        """List downloaded Piper voice models."""
        voices = []
        for model_dir in self.model_dirs:
            for model_file in model_dir.glob("*.onnx"):
                voice_name = model_file.stem.replace(".onnx", "")
                if voice_name not in voices:
                    voices.append(voice_name)
        return voices

    def _get_model_path(self, voice: str) -> Path:
        """Get path to voice model, download if needed."""
        # Check existing locations first
        for model_dir in self.model_dirs:
            model_path = model_dir / f"{voice}.onnx"
            if model_path.exists():
                return model_path

        # Download to first writable directory
        download_dir = self.model_dirs[0]
        logger.info(f"Downloading Piper voice: {voice} to {download_dir}")
        result = subprocess.run(
            ["python", "-m", "piper.download_voices", voice, "--download-dir", str(download_dir)],
            capture_output=True,
            text=True,
            timeout=300
        )
        if result.returncode != 0:
            raise ValueError(f"Failed to download Piper voice '{voice}': {result.stderr}")

        model_path = download_dir / f"{voice}.onnx"
        if not model_path.exists():
            raise FileNotFoundError(f"Voice model not found after download: {model_path}")
        return model_path

    async def synthesize_with_timestamps(
        self,
        text: str,
        voice: str = "en_US-lessac-medium",
        speed: float = 1.0,
        output_path: Optional[Path] = None,
    ) -> TTSResult:
        if output_path is None:
            output_path = Path(tempfile.gettempdir()) / f"piper_{abs(hash(text))}.wav"

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        model_path = self._get_model_path(voice)

        # Piper CLI synthesis
        cmd = [
            "piper",
            "--model", str(model_path),
            "--output_file", str(output_path),
        ]
        if speed != 1.0:
            cmd.extend(["--length_scale", str(1.0 / speed)])

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate(input=text.encode())

        if proc.returncode != 0:
            raise RuntimeError(f"Piper synthesis failed: {stderr.decode()}")

        # Get duration
        import soundfile as sf
        info = sf.info(str(output_path))
        duration = info.duration

        # Piper doesn't provide word timestamps - will need Whisper alignment
        return TTSResult(
            audio_path=str(output_path),
            duration=duration,
            word_timestamps=[]
        )