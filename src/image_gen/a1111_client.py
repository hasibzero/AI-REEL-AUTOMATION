"""Automatic1111 WebUI API client.

Config example (.env):
    IMAGE_GEN_ENGINE=a1111
    A1111_BASE_URL=http://127.0.0.1:7860

Same `generate()` interface as `ComfyClient.generate()` so the worker can swap
engines without changing its call site.
"""
import base64
import logging
import os
from pathlib import Path
from typing import Dict, Optional

import httpx

logger = logging.getLogger(__name__)


class A1111Client:
    """Automatic1111 WebUI txt2img client."""

    def __init__(self, base_url: str = "", timeout: float = 600.0):
        self.base_url = (base_url or os.getenv("A1111_BASE_URL", "http://127.0.0.1:7860")).rstrip("/")
        self.timeout = timeout

    async def generate(
        self,
        prompt: str,
        seed: int,
        style_config: Dict,
        output_dir: Path,
        filename_prefix: str,
        manual_prompt_override: Optional[str] = None,
        cancel_check=None,
        profile: Optional[Dict] = None,
        reference_image: Optional[str] = None,
        scene_text: str = "",
        negative_prompt: str = "",
    ) -> str:
        profile = profile or {}
        width = int(profile.get("width", 1024))
        height = int(profile.get("height", 1792))
        steps = int(profile.get("steps", 25))
        cfg = float(profile.get("cfg", 7.0))
        body = {
            "prompt": manual_prompt_override or prompt,
            "negative_prompt": negative_prompt,
            "seed": int(seed),
            "steps": steps,
            "cfg_scale": cfg,
            "width": width,
            "height": height,
            "batch_size": 1,
        }
        if reference_image:
            # img2img against the reference keeps character/identity.
            try:
                b64 = base64.b64encode(Path(reference_image).read_bytes()).decode("ascii")
            except OSError as e:
                raise RuntimeError(f"cannot read reference image: {e}")
            endpoint = "/sdapi/v1/img2img"
            body.update({"init_images": [b64], "denoising_strength": 0.55})
        else:
            endpoint = "/sdapi/v1/txt2img"

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}{endpoint}", json=body)
        except httpx.ConnectError as e:
            raise RuntimeError(f"A1111 connection failed: {e}")
        except httpx.TimeoutException:
            raise TimeoutError(f"A1111 did not answer within {self.timeout:.0f}s")
        if resp.status_code >= 400:
            raise RuntimeError(f"A1111 API error {resp.status_code}: {resp.text[:200]}")

        images = (resp.json() or {}).get("images") or []
        if not images:
            raise RuntimeError("A1111 returned no images")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        dest = output_dir / f"{filename_prefix}_{seed}.png"
        dest.write_bytes(base64.b64decode(images[0]))
        logger.info(f"Saved A1111 image: {dest}")
        return str(dest)
