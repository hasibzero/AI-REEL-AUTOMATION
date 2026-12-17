"""Meta AudioGen client - local text-to-SFX.

Config example (.env):
    SFX_GEN_ENABLED=true
    SFX_GEN_MODEL_PATH=G:/models/audiogen-medium
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class AudioGenClient:
    """Local text-to-SFX generation with AudioGen."""

    def __init__(self, model_path: str = "", device: str = "cuda"):
        self.model_path = model_path or os.getenv("SFX_GEN_MODEL_PATH", "")
        self.device = device
        self._model = None
        self._tokenizer = None

    def _load(self):
        if not self.model_path:
            raise RuntimeError(
                "AudioGen model path not configured "
                "(set SFX_GEN_MODEL_PATH or sfx_gen_model_path in .env)")
        if not Path(self.model_path).exists():
            raise FileNotFoundError(f"AudioGen model not found: {self.model_path}")
        try:
            from transformers import AutoTokenizer, AutoModelForTextToWaveform
        except ImportError:
            raise RuntimeError(
                "transformers and torch are required for AudioGen")
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_path)
        self._model = AutoModelForTextToWaveform.from_pretrained(
            self.model_path).to(self.device)

    def _generate_sync(self, prompt: str, duration: float, output: Path) -> Path:
        if self._model is None:
            self._load()
        import torch
        import scipy.io.wavfile as wavfile

        inputs = self._tokenizer(prompt, return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        sampling_rate = getattr(getattr(self._model.config, "audio_encoder", None),
                                "sampling_rate", 16000)
        with torch.no_grad():
            audio = self._model.generate(
                **inputs, max_new_tokens=int(duration * 50))
        audio = audio[0, 0].cpu().numpy()
        output.parent.mkdir(parents=True, exist_ok=True)
        wavfile.write(str(output), sampling_rate, audio)
        return output

    async def generate(self, prompt: str, duration: float = 3.0,
                       output: Optional[Path] = None) -> Path:
        output = Path(output) if output else Path("audiogen_out.wav")
        return await asyncio.to_thread(self._generate_sync, prompt, duration, output)


def probe_audiogen(model_path: str = "") -> dict:
    path = model_path or os.getenv("SFX_GEN_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    try:
        import transformers  # noqa: F401
        return {"up": Path(path).exists(), "model": Path(path).name}
    except ImportError:
        return {"up": False, "detail": "transformers not installed"}
