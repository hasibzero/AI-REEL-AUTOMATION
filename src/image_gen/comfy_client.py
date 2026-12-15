import aiohttp
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Dict, Any, Optional
import logging

from src.style_bible.loader import build_comfy_prompt
from src.utils.cancellation import JobCancelled

logger = logging.getLogger(__name__)


class ComfyClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8188"):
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
        manual_prompt_override: Optional[str] = None,
        cancel_check=None,
        profile: Optional[Dict] = None,
        reference_image: Optional[str] = None,
        scene_text: str = "",
    ) -> str:
        workflow = self._load_base_workflow()
        workflow = self._inject_params(
            workflow, prompt, seed, style_config, filename_prefix,
            manual_prompt_override, scene_text,
        )
        if profile:
            self._apply_profile(workflow, profile)
        if reference_image:
            # Character consistency: img2img from the reference (denoise < 1
            # keeps layout/identity while restyling per the prompt).
            filename = await self._upload_image(reference_image)
            workflow["20"] = {"class_type": "LoadImage",
                              "inputs": {"image": filename, "choose file to upload": "image"}}
            workflow["21"] = {"class_type": "VAEEncode",
                              "inputs": {"pixels": ["20", 0], "vae": ["12", 0]}}
            for node in workflow.values():
                if node.get("class_type") == "KSampler":
                    node["inputs"]["latent_image"] = ["21", 0]
                    node["inputs"]["denoise"] = 0.55

        prompt_id = await self._queue_prompt(workflow)
        history = await self._wait_for_completion(prompt_id, cancel_check=cancel_check)

        return await self._download_outputs(history, prompt_id, output_dir, filename_prefix)

    @staticmethod
    def _apply_profile(workflow: Dict, profile: Dict) -> None:
        """Apply generation size, steps and cfg to whichever nodes carry them.

        Node ids are matched by class, not hardcoded, so the workflow can be
        re-arranged without silently losing the resolution. `cfg` matters as
        much as the step count here: at cfg 1 the negative branch is skipped and
        the UNet runs once per step instead of twice.
        """
        for node in workflow.values():
            ct = node.get("class_type")
            if ct in ("EmptySD3LatentImage", "EmptyLatentImage"):
                node["inputs"]["width"] = int(profile["width"])
                node["inputs"]["height"] = int(profile["height"])
                node["inputs"]["batch_size"] = 1
            elif ct == "TextEncodeQwenImage21":
                # The encoder scales its own latent to this target too.
                node["inputs"]["resolution"] = int(profile["width"])
            elif ct == "KSampler":
                if profile.get("steps"):
                    node["inputs"]["steps"] = int(profile["steps"])
                if profile.get("cfg") is not None:
                    node["inputs"]["cfg"] = float(profile["cfg"])
        logger.info(
            "Generation profile: %sx%s @ %s steps, cfg %s",
            profile.get("width"), profile.get("height"), profile.get("steps"),
            profile.get("cfg"),
        )

    def _load_base_workflow(self) -> Dict:
        if self._workflow_cache is None:
            workflow_path = Path(__file__).parent.parent.parent / "comfyui" / "workflows" / "qwen-image-gen.json"
            with open(workflow_path) as f:
                self._workflow_cache = json.load(f)
        return json.loads(json.dumps(self._workflow_cache))  # Deep copy

    UNET_NAME = "qwen_image_2.1_int8_convrot.safetensors"
    CLIP_NAME = "qwen3vl_8b_int8_convrot.safetensors"
    VAE_NAME = "qwen_image_2.1_vae_bf16.safetensors"

    @staticmethod
    def _text_node_ids(workflow: Dict) -> tuple:
        """Ids of the positive and negative CLIPTextEncode nodes.

        Taken from the sampler's own inputs rather than guessed from the current
        text: the old string sniff ("watermark"/"blurry") silently swapped the
        two prompts the moment the workflow's negative text was reworded.
        """
        sampler = next(
            (n for n in workflow.values() if n.get("class_type") == "KSampler"), None
        )
        if not sampler:
            return set(), set()
        positive = sampler["inputs"].get("positive")
        negative = sampler["inputs"].get("negative")
        pos_ids = {positive[0]} if isinstance(positive, (list, tuple)) and positive else set()
        neg_ids = {negative[0]} if isinstance(negative, (list, tuple)) and negative else set()
        return pos_ids, neg_ids

    def _inject_params(
        self,
        workflow: Dict,
        prompt: str,
        seed: int,
        style: Dict,
        filename_prefix: str,
        manual_prompt_override: Optional[str] = None,
        scene_text: str = "",
        apply_style: bool = False,
    ) -> Dict:
        # The AI's own art direction is what gets sent. The style bible adds
        # its own camera, light and materials on top of what the AI already
        # wrote for those, so the model was handed two of each and averaged
        # them. What the topic page shows as "written by AI" is what runs.
        positive_prompt, negative_prompt = build_comfy_prompt(
            prompt, style, manual_prompt_override, scene_text=scene_text,
            apply_style=apply_style)
        logger.info(f"ComfyUI prompt (seed {seed}, {filename_prefix}): {positive_prompt[:300]}")
        positive_ids, negative_ids = self._text_node_ids(workflow)

        for node_id, node in workflow.items():
            class_type = node.get("class_type")
            if class_type == "KSampler":
                node["inputs"]["seed"] = seed
            elif class_type == "UNETLoader":
                node["inputs"].setdefault("unet_name", self.UNET_NAME)
            elif class_type == "CLIPLoader":
                node["inputs"].setdefault("clip_name", self.CLIP_NAME)
            elif class_type == "VAELoader":
                node["inputs"].setdefault("vae_name", self.VAE_NAME)
            elif class_type == "CheckpointLoaderSimple":
                # Legacy single-file workflow: point at the diffusion model dir copy
                node["inputs"]["ckpt_name"] = self.UNET_NAME
            elif class_type == "TextEncodeQwenImage21":
                # The 2.1 encoder takes both prompts on one node, so there is
                # no positive/negative guessing here.
                node["inputs"]["prompt"] = positive_prompt
                node["inputs"]["negative_prompt"] = negative_prompt
            elif class_type == "CLIPTextEncode":
                if node_id in negative_ids:
                    node["inputs"]["text"] = negative_prompt
                elif node_id in positive_ids or not negative_ids:
                    node["inputs"]["text"] = positive_prompt
                else:
                    # Unreferenced text node: keep the old heuristic as a fallback.
                    current = node["inputs"].get("text", "").lower()
                    node["inputs"]["text"] = (
                        negative_prompt
                        if ("watermark" in current or "blurry" in current)
                        else positive_prompt
                    )
            elif node.get("class_type") == "SaveImage":
                node["inputs"]["filename_prefix"] = filename_prefix

        return workflow

    def _deterministic_seed(self, topic_id: str, scene_number: int) -> int:
        return int(hashlib.md5(f"{topic_id}-{scene_number}".encode()).hexdigest()[:8], 16)

    async def _upload_image(self, image_path: str) -> str:
        """Upload a reference image to ComfyUI; returns the server filename."""
        data = aiohttp.FormData()
        with open(image_path, "rb") as fh:
            content = fh.read()
        data.add_field("image", content,
                       filename=Path(image_path).name,
                       content_type="image/png")
        data.add_field("overwrite", "true")
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.base_url}/upload/image", data=data) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"ComfyUI upload failed: {await resp.text()}")
                return (await resp.json())["name"]

    async def _queue_prompt(self, workflow: Dict) -> str:
        async with aiohttp.ClientSession() as session:
            payload = {"prompt": workflow, "client_id": self.client_id}
            async with session.post(f"{self.base_url}/prompt", json=payload) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"ComfyUI queue failed: {text}")
                data = await resp.json()
                return data["prompt_id"]

    async def _wait_for_completion(self, prompt_id: str, timeout: int = 600,
                                   cancel_check=None) -> Dict:
        async with aiohttp.ClientSession() as session:
            start = asyncio.get_event_loop().time()
            while True:
                if asyncio.get_event_loop().time() - start > timeout:
                    raise TimeoutError(f"ComfyUI generation timeout after {timeout}s")

                # Poll for a cancel request between history checks. Without this
                # a queued job cannot be stopped until the current image
                # finishes, which is minutes on a 12GB card.
                if cancel_check is not None and cancel_check():
                    await self._interrupt(session)
                    raise JobCancelled("ComfyUI generation interrupted by cancel")

                async with session.get(f"{self.base_url}/history/{prompt_id}") as resp:
                    if resp.status == 200:
                        history = await resp.json()
                        if prompt_id in history:
                            status = history[prompt_id].get("status", {})
                            if status.get("completed", False):
                                return history
                            if status.get("error"):
                                raise RuntimeError(f"ComfyUI error: {status['error']}")

                await asyncio.sleep(2)

    async def _interrupt(self, session) -> None:
        """Ask ComfyUI to abandon the running prompt."""
        try:
            async with session.post(f"{self.base_url}/interrupt") as resp:
                logger.info("Sent ComfyUI /interrupt (cancel requested)")
        except Exception as e:
            logger.warning(f"ComfyUI /interrupt failed: {e}")

    async def _download_outputs(self, history: Dict, prompt_id: str,
                                output_dir: Path, filename_prefix: str) -> str:
        """Download SaveImage outputs via /view into the topic folder."""
        output_dir.mkdir(parents=True, exist_ok=True)
        outputs = history.get(prompt_id, {}).get("outputs", {})
        async with aiohttp.ClientSession() as session:
            for node_id, node_out in outputs.items():
                for img in node_out.get("images", []):
                    params = {
                        "filename": img["filename"],
                        "subfolder": img.get("subfolder", ""),
                        "type": img.get("type", "output"),
                    }
                    # Download to a temporary name and move it into place, so a
                    # connection that dies mid-transfer cannot leave a
                    # truncated PNG that later stages treat as a finished
                    # image. The cost is one rename; the alternative is a
                    # render that fails much later for no visible reason.
                    tmp = output_dir / f".{filename_prefix}_{node_id}_{img['filename']}.part"
                    for attempt in range(1, 4):
                        try:
                            async with session.get(f"{self.base_url}/view", params=params) as resp:
                                if resp.status != 200:
                                    body = (await resp.text())[:200]
                                    raise aiohttp.ClientError(
                                        f"ComfyUI /view returned {resp.status}: {body}")
                                data = await resp.read()
                            if not data:
                                raise aiohttp.ClientError("ComfyUI /view returned an empty body")
                            tmp.write_bytes(data)
                            break
                        except Exception as e:
                            if attempt == 3:
                                tmp.unlink(missing_ok=True)
                                raise
                            wait = 2 * attempt
                            logger.warning(
                                "Image download attempt %d/3 failed (%s); retrying in %ds",
                                attempt, e, wait)
                            await asyncio.sleep(wait)
                    dest = output_dir / f"{filename_prefix}_{node_id}_{img['filename']}"
                    tmp.replace(dest)
                    logger.info(f"Saved ComfyUI image: {dest}")
                    return str(dest)
        raise FileNotFoundError(f"No output images in ComfyUI history for {prompt_id}")