"""CogVideoX client - local image-to-video / text-to-video.

Config example (.env):
    VIDEO_GEN_ENGINE=cogvideox
    VIDEO_GEN_MODEL_PATH=G:/models/CogVideoX-5b-I2V
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class CogVideoXClient:
    """CogVideoX image-to-video generation."""

    def __init__(self, model_path: str = "", device: str = "cuda"):
        self.model_path = model_path or os.getenv("VIDEO_GEN_MODEL_PATH", "")
        self.device = device
        self._pipe = None

    def _load(self):
        if not self.model_path:
            raise RuntimeError(
                "CogVideoX model path not configured "
                "(set VIDEO_GEN_MODEL_PATH or video_gen_model_path in .env)")
        if not Path(self.model_path).exists():
            raise FileNotFoundError(
                f"CogVideoX model not found: {self.model_path}")
        if self._pipe is None:
            try:
                import torch
                from diffusers import CogVideoXImageToVideoPipeline
            except ImportError:
                raise RuntimeError(
                    "diffusers and torch are required for CogVideoX")
            self._pipe = CogVideoXImageToVideoPipeline.from_pretrained(
                self.model_path, torch_dtype=torch.bfloat16).to(self.device)
        return self._pipe

    def _generate_sync(self, prompt: str, image: Optional[Path],
                       output: Path, duration: float, fps: int) -> Path:
        pipe = self._load()
        import torch
        from diffusers.utils import export_to_video
        from PIL import Image

        if image is None:
            raise RuntimeError("CogVideoX needs a start image")
        frames = max(49, int(duration * fps))
        # CogVideoX expects 49 frames (6s at 8fps) for the 5b model.
        frames = 49
        with torch.no_grad():
            result = pipe(
                prompt=prompt,
                image=Image.open(image).convert("RGB"),
                num_frames=frames,
                num_inference_steps=50,
            ).frames[0]
        output.parent.mkdir(parents=True, exist_ok=True)
        export_to_video(result, str(output), fps=fps)
        return output

    async def generate(self, prompt: str, image: Optional[Path] = None,
                       output: Optional[Path] = None, duration: float = 4.0,
                       fps: int = 8) -> Path:
        output = Path(output) if output else Path("cogvideo_clip.mp4")
        image = Path(image) if image else None
        return await asyncio.to_thread(
            self._generate_sync, prompt, image, output, duration, fps)


def probe_cogvideox(model_path: str = "") -> dict:
    path = model_path or os.getenv("VIDEO_GEN_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    try:
        import diffusers  # noqa: F401
        return {"up": Path(path).exists(), "model": Path(path).name}
    except ImportError:
        return {"up": False, "detail": "diffusers not installed"}
