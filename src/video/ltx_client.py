"""LTX-Video client - local image-to-video / text-to-video.

Config example (.env):
    VIDEO_GEN_ENGINE=ltx
    VIDEO_GEN_MODEL_PATH=G:/models/ltx-video-2b-v0.9

Uses diffusers' LTXPipeline / LTXImageToVideoPipeline from a local folder.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class LTXVideoClient:
    """LTX Video generation (24 fps, light VRAM)."""

    def __init__(self, model_path: str = "", device: str = "cuda"):
        self.model_path = model_path or os.getenv("VIDEO_GEN_MODEL_PATH", "")
        self.device = device
        self._t2v = None
        self._i2v = None

    def _load(self, image: Optional[Path]):
        if not self.model_path:
            raise RuntimeError(
                "LTX model path not configured "
                "(set VIDEO_GEN_MODEL_PATH or video_gen_model_path in .env)")
        if not Path(self.model_path).exists():
            raise FileNotFoundError(f"LTX model not found: {self.model_path}")
        try:
            import torch
            from diffusers import LTXPipeline, LTXImageToVideoPipeline
        except ImportError:
            raise RuntimeError("diffusers and torch are required for LTX Video")
        if image is not None:
            if self._i2v is None:
                self._i2v = LTXImageToVideoPipeline.from_pretrained(
                    self.model_path, torch_dtype=torch.bfloat16).to(self.device)
            return self._i2v
        if self._t2v is None:
            self._t2v = LTXPipeline.from_pretrained(
                self.model_path, torch_dtype=torch.bfloat16).to(self.device)
        return self._t2v

    def _generate_sync(self, prompt: str, image: Optional[Path],
                       output: Path, duration: float, fps: int) -> Path:
        pipe = self._load(image)
        import torch
        from diffusers.utils import export_to_video
        from PIL import Image

        frames = max(9, int(duration * fps))
        kwargs = {"prompt": prompt, "num_frames": frames,
                  "num_inference_steps": 30}
        if image is not None:
            kwargs["image"] = Image.open(image).convert("RGB")
        with torch.no_grad():
            result = pipe(**kwargs).frames[0]
        output.parent.mkdir(parents=True, exist_ok=True)
        export_to_video(result, str(output), fps=fps)
        return output

    async def generate(self, prompt: str, image: Optional[Path] = None,
                       output: Optional[Path] = None, duration: float = 4.0,
                       fps: int = 24) -> Path:
        output = Path(output) if output else Path("ltx_clip.mp4")
        image = Path(image) if image else None
        return await asyncio.to_thread(
            self._generate_sync, prompt, image, output, duration, fps)


def probe_ltx(model_path: str = "") -> dict:
    path = model_path or os.getenv("VIDEO_GEN_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    try:
        import diffusers  # noqa: F401
        return {"up": Path(path).exists(), "model": Path(path).name}
    except ImportError:
        return {"up": False, "detail": "diffusers not installed"}
