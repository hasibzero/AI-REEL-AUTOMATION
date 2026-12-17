"""InvokeAI REST API client.

Config example (.env):
    IMAGE_GEN_ENGINE=invoke
    INVOKE_BASE_URL=http://127.0.0.1:9090

Same `generate()` interface as `ComfyClient.generate()`.
Uses the InvokeAI v2 queue API: POST /api/v2/images/generate returns a queue
item id; the result image is read from /api/v2/images/i/{id}/full.
"""
import logging
import os
from pathlib import Path
from typing import Dict, Optional

import httpx

logger = logging.getLogger(__name__)


class InvokeAIClient:
    """InvokeAI v2 image generation client."""

    def __init__(self, base_url: str = "", timeout: float = 600.0):
        self.base_url = (base_url or os.getenv("INVOKE_BASE_URL", "http://127.0.0.1:9090")).rstrip("/")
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
    ) -> str:
        profile = profile or {}
        graph = {
            "model": profile.get("model") or os.getenv("INVOKE_MODEL", ""),
            "positive_prompt": manual_prompt_override or prompt,
            "negative_prompt": "",
            "steps": int(profile.get("steps", 25)),
            "cfg_scale": float(profile.get("cfg", 7.0)),
            "width": int(profile.get("width", 1024)),
            "height": int(profile.get("height", 1792)),
            "seed": int(seed),
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/api/v2/images/generate",
                                         json={"image": graph})
                if resp.status_code >= 400:
                    raise RuntimeError(
                        f"InvokeAI API error {resp.status_code}: {resp.text[:200]}")
                data = resp.json() or {}
                image_id = data.get("image_name") or data.get("id")
                if not image_id:
                    raise RuntimeError(f"InvokeAI returned no image id: {data}")
                image = await client.get(
                    f"{self.base_url}/api/v2/images/i/{image_id}/full")
                if image.status_code >= 400:
                    raise RuntimeError(
                        f"InvokeAI image fetch failed {image.status_code}: "
                        f"{image.text[:200]}")
        except httpx.ConnectError as e:
            raise RuntimeError(f"InvokeAI connection failed: {e}")
        except httpx.TimeoutException:
            raise TimeoutError(f"InvokeAI did not answer within {self.timeout:.0f}s")

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        dest = output_dir / f"{filename_prefix}_{seed}.png"
        dest.write_bytes(image.content)
        logger.info(f"Saved InvokeAI image: {dest}")
        return str(dest)
