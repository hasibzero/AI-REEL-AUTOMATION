"""llama.cpp direct binding - runs GGUF models in-process (no server needed).

Requires: pip install llama-cpp-python
For GPU: pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu121
"""
import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

from src.llm.client import LLMClient, LLMResponse

logger = logging.getLogger(__name__)


class LlamaCppClient(LLMClient):
    """Direct llama-cpp-python binding for local GGUF models."""

    metered = None

    def __init__(
        self,
        model_path: str = "",
        n_gpu_layers: int = -1,
        n_ctx: int = 8192,
        n_batch: int = 512,
        temperature: float = 0.7,
        timeout: float = 180.0,
        **kwargs
    ):
        self.model_path = model_path or os.getenv("LLAMACPP_MODEL_PATH", "")
        self.n_gpu_layers = n_gpu_layers if n_gpu_layers != -1 else int(os.getenv("LLAMACPP_N_GPU_LAYERS", "-1"))
        self.n_ctx = n_ctx
        self.n_batch = n_batch
        self.temperature = temperature
        self.timeout = timeout
        self._llama = None
        self._lock = asyncio.Lock()
        self.model_name = f"llamacpp:{Path(self.model_path).stem}" if self.model_path else "llamacpp"

    def _load_model(self):
        """Load the model in a thread (blocking operation)."""
        if not self.model_path:
            raise RuntimeError("llama.cpp model path not configured (set LLAMACPP_MODEL_PATH or llamacpp_model_path in .env)")
        
        path = Path(self.model_path)
        if not path.exists():
            raise FileNotFoundError(f"llama.cpp model not found: {path}")

        try:
            from llama_cpp import Llama
        except ImportError:
            raise RuntimeError("llama-cpp-python not installed. Run: pip install llama-cpp-python")

        logger.info(f"Loading llama.cpp model: {path} (n_gpu_layers={self.n_gpu_layers})")
        self._llama = Llama(
            model_path=str(path),
            n_gpu_layers=self.n_gpu_layers,
            n_ctx=self.n_ctx,
            n_batch=self.n_batch,
            verbose=False,
            use_mmap=True,
            use_mlock=False,
        )

    async def _ensure_loaded(self):
        """Lazily load model on first use."""
        if self._llama is None:
            async with self._lock:
                if self._llama is None:
                    await asyncio.to_thread(self._load_model)

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        await self._ensure_loaded()

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        # llama.cpp uses chat format
        max_tokens = kwargs.get("max_tokens", 8192)
        temperature = kwargs.get("temperature", self.temperature)

        start = time.time()
        try:
            # Run in thread to avoid blocking event loop
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    self._llama.create_chat_completion,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                ),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError:
            raise TimeoutError(f"llama.cpp did not answer within {self.timeout:.0f}s")
        except Exception as e:
            logger.error(f"llama.cpp error: {e}")
            raise

        choices = result.get("choices") or []
        if not choices:
            raise RuntimeError(f"llama.cpp returned no choices: {result}")

        message = choices[0].get("message", {})
        content = message.get("content") or ""

        usage = result.get("usage") or {}
        tokens = usage.get("total_tokens", 0) or 0

        return LLMResponse(
            content=content.strip(),
            model=self.model_name,
            tokens_used=int(tokens),
            latency_ms=int((time.time() - start) * 1000),
        )


def probe_llamacpp(model_path: str = "") -> dict:
    """Check if llama.cpp model loads and works."""
    path = model_path or os.getenv("LLAMACPP_MODEL_PATH", "")
    if not path:
        return {"configured": False}
    
    try:
        from llama_cpp import Llama
        # Just test loading with minimal params
        llama = Llama(model_path=path, n_gpu_layers=0, n_ctx=512, verbose=False)
        # Quick test
        result = llama.create_chat_completion(
            messages=[{"role": "user", "content": "Hi"}],
            max_tokens=5,
        )
        return {"up": True, "model": Path(path).stem, "test_output": result["choices"][0]["message"]["content"][:50]}
    except ImportError:
        return {"up": False, "detail": "llama-cpp-python not installed"}
    except Exception as e:
        return {"up": False, "detail": type(e).__name__}