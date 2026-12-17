"""Mochi 1 client - local text-to-video / image-to-video.

Config example (.env):
    VIDEO_GEN_ENGINE=mochi
    VIDEO_GEN_MODEL_PATH=G:/models/mochi-1-preview
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class MochiVideoClient:
    """Mochi 1 video generation."""

    def __init__(self, model_path: str = "", device: str = "cuda"):
        self.model_path = model_path or os.getenv("VIDEO_GEN_MODEL_PATH", "")
        self.device = device
        self._pipe = None

    def _load(self):
        if not self.model_path:
            raise RuntimeError(
                "Mochi model path not configured "
                "(set VIDEO_GEN_MODEL_PATH or video_gen_model_path in .env)")
        if not Path(self.model_path).exists():
            raise FileNotFoundError(f"Mochi model not found: {self.model_path}")
        if self._pipe is None:
            try:
                import torch
                from diffusers import MochiPipeline
            except ImportError:
                raise RuntimeError(
                    "diffusers and torch are required for Mochi")
            self._pipe = MochiPipeline.from_pretrained(
                self.model_path, torch_dtype=torch.bfloat16).to(self.device)
        return self._pipe

    def _generate_sync(self, prompt: str, image: Optional[Path],
                       output: Path, duration: float, fps: int) -> Path:
        pipe = self._load()
        import torch
        from diffusers.utils import export_to_video

        frames = max(19, int(duration * fps))
        with torch.no_grad():
            result = pipe(
                prompt=prompt,
                num_frames=frames,
                num_inference_steps=50,
            ).frames[0]
        output.parent.mkdir(parents=True, exist_ok=True)
        export_to_video(result, str(output), fps=fps)
        return output

    async def generate(self, prompt: str, image: Optional[Path] = None,
                       output: Optional[Path] = None, duration: float = 4.0,
                       fps: int = 30) -> Path:
        output = Path(output) if output else Path("mochi_clip.mp4")
        image = Path(image) if image else None
        return await asyncio.to_thread(
            self._generate_sync, prompt, image, output, duration, fps)


def probe_mochi(model_path: str = "") -> dict:
    path = model_path or os.getenv("VIDEO_GEN_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    try:
        import diffusers  # noqa: F401
        return {"up": Path(path).exists(), "model": Path(path).name}
    except ImportError:
        return {"up": False, "detail": "diffusers not installed"}
