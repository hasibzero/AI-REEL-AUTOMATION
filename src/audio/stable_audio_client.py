"""Stable Audio Open client - local text-to-audio (music and SFX).

Config example (.env):
    STABLE_AUDIO_MODEL_PATH=G:/models/stable-audio-open-1.0
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class StableAudioClient:
    """Local text-to-audio with Stable Audio Open (diffusers)."""

    def __init__(self, model_path: str = "", device: str = "cuda"):
        self.model_path = model_path or os.getenv("STABLE_AUDIO_MODEL_PATH", "")
        self.device = device
        self._pipe = None

    def _load(self):
        if not self.model_path:
            raise RuntimeError(
                "Stable Audio model path not configured "
                "(set STABLE_AUDIO_MODEL_PATH in .env)")
        if not Path(self.model_path).exists():
            raise FileNotFoundError(
                f"Stable Audio model not found: {self.model_path}")
        try:
            import torch
            from diffusers import StableAudioPipeline
        except ImportError:
            raise RuntimeError(
                "diffusers and torch are required for Stable Audio")
        self._pipe = StableAudioPipeline.from_pretrained(
            self.model_path, torch_dtype=torch.float16).to(self.device)

    def _generate_sync(self, prompt: str, duration: float, output: Path) -> Path:
        if self._pipe is None:
            self._load()
        import soundfile as sf
        audio = self._pipe(
            prompt,
            audio_end_in_s=float(duration),
            num_inference_steps=50,
            guidance_scale=7.0,
        ).audios[0]
        audio = audio.T.cpu().float().numpy()
        output.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output), audio, self._pipe.vae.sampling_rate)
        return output

    async def generate(self, prompt: str, duration: float = 10.0,
                       output: Optional[Path] = None) -> Path:
        output = Path(output) if output else Path("stable_audio_out.wav")
        return await asyncio.to_thread(self._generate_sync, prompt, duration, output)


def probe_stable_audio(model_path: str = "") -> dict:
    path = model_path or os.getenv("STABLE_AUDIO_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    try:
        import diffusers  # noqa: F401
        return {"up": Path(path).exists(), "model": Path(path).name}
    except ImportError:
        return {"up": False, "detail": "diffusers not installed"}
