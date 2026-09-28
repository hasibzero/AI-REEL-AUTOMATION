import aiohttp
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Dict, Any, Optional
import logging

from src.style_bible.loader import build_comfy_prompt

logger = logging.getLogger(__name__)


class ComfyClient:
    def __init__(self, base_url: str = "http://localhost:8188"):
        self.base_url = base_url.rstrip("/")
        self.client_id = "ai-reel-pipeline"
        self._workflow_cache: Optional[Dict] = None

    async def generate(
        self, 
        prompt: str, 
        seed: int, 
        style_config: Dict, 
        output_dir: Path, 
        filename_prefix: str,
        manual_prompt_override: Optional[str] = None
    ) -> str:
        workflow = self._load_base_workflow()
        workflow = self._inject_params(workflow, prompt, seed, style_config, filename_prefix, manual_prompt_override)
        
        prompt_id = await self._queue_prompt(workflow)
        await self._wait_for_completion(prompt_id)
        
        return self._find_output_image(output_dir, filename_prefix)

    def _load_base_workflow(self) -> Dict:
        if self._workflow_cache is None:
            workflow_path = Path("comfyui/workflows/qwen-image-gen.json")
            with open(workflow_path) as f:
                self._workflow_cache = json.load(f)
        return json.loads(json.dumps(self._workflow_cache))  # Deep copy

    def _inject_params(
        self, 
        workflow: Dict, 
        prompt: str, 
        seed: int, 
        style: Dict,
        filename_prefix: str,
        manual_prompt_override: Optional[str] = None
    ) -> Dict:
        # Build enhanced prompt with style bible (supports manual override)
        positive_prompt, negative_prompt = build_comfy_prompt(prompt, style, manual_prompt_override)
        
        # Update KSampler seed
        for node_id, node in workflow.items():
            if node.get("class_type") == "KSampler":
                node["inputs"]["seed"] = seed
            elif node.get("class_type") == "CLIPTextEncode":
                current_text = node["inputs"].get("text", "")
                if "watermark" in current_text.lower() or "blurry" in current_text.lower():
                    # Negative prompt
                    node["inputs"]["text"] = negative_prompt
                else:
                    # Positive prompt
                    node["inputs"]["text"] = positive_prompt
            elif node.get("class_type") == "SaveImage":
                node["inputs"]["filename_prefix"] = filename_prefix
        
        return workflow

    def _deterministic_seed(self, topic_id: str, scene_number: int) -> int:
        return int(hashlib.md5(f"{topic_id}-{scene_number}".encode()).hexdigest()[:8], 16)

    async def _queue_prompt(self, workflow: Dict) -> str:
        async with aiohttp.ClientSession() as session:
            payload = {"prompt": workflow, "client_id": self.client_id}
            async with session.post(f"{self.base_url}/prompt", json=payload) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"ComfyUI queue failed: {text}")
                data = await resp.json()
                return data["prompt_id"]

    async def _wait_for_completion(self, prompt_id: str, timeout: int = 300) -> None:
        async with aiohttp.ClientSession() as session:
            start = asyncio.get_event_loop().time()
            while True:
                if asyncio.get_event_loop().time() - start > timeout:
                    raise TimeoutError(f"ComfyUI generation timeout after {timeout}s")
                
                async with session.get(f"{self.base_url}/history/{prompt_id}") as resp:
                    if resp.status == 200:
                        history = await resp.json()
                        if prompt_id in history:
                            status = history[prompt_id].get("status", {})
                            if status.get("completed", False):
                                return
                            if status.get("error"):
                                raise RuntimeError(f"ComfyUI error: {status['error']}")
                
                await asyncio.sleep(2)

    def _find_output_image(self, output_dir: Path, filename_prefix: str) -> str:
        for img in sorted(output_dir.glob(f"{filename_prefix}_*.png"), key=lambda p: p.stat().st_mtime, reverse=True):
            return str(img)
        default_output = Path("/comfyui/output")
        for img in sorted(default_output.glob(f"{filename_prefix}_*.png"), key=lambda p: p.stat().st_mtime, reverse=True):
            return str(img)
        raise FileNotFoundError(f"No output image found for {filename_prefix}")