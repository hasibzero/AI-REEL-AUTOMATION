"""Meta MusicGen client - local text-to-music.

Config example (.env):
    MUSIC_GEN_ENABLED=true
    MUSIC_GEN_MODEL_PATH=G:/models/musicgen-small

Uses transformers' MusicgenForConditionalGeneration from a local model folder.
No download happens unless the path is missing and a HF id is given.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class MusicGenClient:
    """Local text-to-music generation with MusicGen."""

    def __init__(self, model_path: str = "", device: str = "cuda"):
        self.model_path = model_path or os.getenv("MUSIC_GEN_MODEL_PATH", "")
        self.device = device
        self._model = None
        self._processor = None

    def _load(self):
        if not self.model_path:
            raise RuntimeError(
                "MusicGen model path not configured "
                "(set MUSIC_GEN_MODEL_PATH or music_gen_model_path in .env)")
        if not Path(self.model_path).exists():
            raise FileNotFoundError(f"MusicGen model not found: {self.model_path}")
        try:
            import torch
            from transformers import AutoProcessor, MusicgenForConditionalGeneration
        except ImportError:
            raise RuntimeError(
                "transformers and torch are required for MusicGen")
        self._processor = AutoProcessor.from_pretrained(self.model_path)
        self._model = MusicgenForConditionalGeneration.from_pretrained(
            self.model_path).to(self.device)
        return torch

    def _generate_sync(self, prompt: str, duration: float, output: Path) -> Path:
        torch = self._load() if self._model is None else None
        import torch as _torch
        import scipy.io.wavfile as wavfile

        inputs = self._processor(text=[prompt], padding=True, return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        sampling_rate = self._model.config.audio_encoder.sampling_rate
        max_new_tokens = max(64, int(duration * sampling_rate / 480))
        with _torch.no_grad():
            audio = self._model.generate(**inputs, max_new_tokens=max_new_tokens)
        audio = audio[0, 0].cpu().numpy()
        output.parent.mkdir(parents=True, exist_ok=True)
        wavfile.write(str(output), sampling_rate, audio)
        return output

    async def generate(self, prompt: str, duration: float = 15.0,
                       output: Optional[Path] = None) -> Path:
        output = Path(output) if output else Path("musicgen_out.wav")
        return await asyncio.to_thread(self._generate_sync, prompt, duration, output)


def probe_musicgen(model_path: str = "") -> dict:
    path = model_path or os.getenv("MUSIC_GEN_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    try:
        import transformers  # noqa: F401
        return {"up": Path(path).exists(), "model": Path(path).name}
    except ImportError:
        return {"up": False, "detail": "transformers not installed"}
