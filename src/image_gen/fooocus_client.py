"""Fooocus-API client (simpler REST wrapper around Fooocus).

Config example (.env):
    IMAGE_GEN_ENGINE=fooocus
    FOOOCUS_BASE_URL=http://127.0.0.1:7865

Same `generate()` interface as `ComfyClient.generate()`.
Uses Fooocus-API v2: POST /v2/generate/prompt then poll /v2/generate/status/{id}
and download /v2/generate/image/{id}.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Dict, Optional

import httpx

logger = logging.getLogger(__name__)


class FooocusClient:
    """Fooocus-API image generation client."""

    def __init__(self, base_url: str = "", timeout: float = 600.0):
        self.base_url = (base_url or os.getenv("FOOOCUS_BASE_URL", "http://127.0.0.1:7865")).rstrip("/")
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
        body = {
            "prompt": manual_prompt_override or prompt,
            "negative_prompt": negative_prompt,
            "seed": int(seed),
            "steps": int(profile.get("steps", 25)),
            "guidance_scale": float(profile.get("cfg", 4.0)),
            "width": int(profile.get("width", 1024)),
            "height": int(profile.get("height", 1792)),
            "image_number": 1,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/v2/generate/prompt",
                                         json=body)
                if resp.status_code >= 400:
                    raise RuntimeError(
                        f"Fooocus API error {resp.status_code}: {resp.text[:200]}")
                job_id = (resp.json() or {}).get("job_id")
                if not job_id:
                    raise RuntimeError("Fooocus returned no job id")
                deadline = asyncio.get_event_loop().time() + self.timeout
                while True:
                    if cancel_check is not None and cancel_check():
                        raise RuntimeError("Fooocus generation cancelled")
                    if asyncio.get_event_loop().time() > deadline:
                        raise TimeoutError(
                            f"Fooocus did not finish within {self.timeout:.0f}s")
                    status = await client.get(
                        f"{self.base_url}/v2/generate/status/{job_id}")
                    if status.status_code >= 400:
                        raise RuntimeError(
                            f"Fooocus status error {status.status_code}")
                    info = status.json() or {}
                    if info.get("job_is_completed") or info.get("status") == "completed":
                        break
                    if info.get("job_is_failed") or info.get("status") == "failed":
                        raise RuntimeError(f"Fooocus job failed: {info}")
                    await asyncio.sleep(2)
                image = await client.get(
                    f"{self.base_url}/v2/generate/image/{job_id}?index=0")
                if image.status_code >= 400:
                    raise RuntimeError(
                        f"Fooocus image fetch failed {image.status_code}")
        except httpx.ConnectError as e:
            raise RuntimeError(f"Fooocus connection failed: {e}")

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        dest = output_dir / f"{filename_prefix}_{seed}.png"
        dest.write_bytes(image.content)
        logger.info(f"Saved Fooocus image: {dest}")
        return str(dest)
