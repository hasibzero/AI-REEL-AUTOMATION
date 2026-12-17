"""KoboldCPP client - GGUF inference with remote offloading support.

KoboldCPP exposes an OpenAI-compatible API at /v1/chat/completions.
Supports GPU offloading across multiple machines via koboldcpp --gpulayers.
"""
import asyncio
import logging
import os
import time
from typing import Optional

import httpx

from src.llm.client import LLMClient, LLMResponse

logger = logging.getLogger(__name__)


class KoboldCppClient(LLMClient):
    """KoboldCPP API client (GGUF, supports remote GPU offloading)."""

    metered = None

    def __init__(
        self,
        base_url: str = "",
        model: str = "",
        api_key: str = "",
        timeout: float = 180.0,
    ):
        self.base_url = (base_url or os.getenv("KOBOLDCPP_URL", "http://127.0.0.1:5001/v1")).rstrip("/")
        self.model = model or os.getenv("KOBOLDCPP_MODEL", "")
        self.api_key = api_key or os.getenv("KOBOLDCPP_API_KEY", "")
        self.timeout = timeout
        self.model_name = f"koboldcpp:{self.model}" if self.model else "koboldcpp"

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        if not self.model:
            raise RuntimeError("KoboldCPP model not configured (set KOBOLDCPP_MODEL or koboldcpp_model in .env)")

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 8192),
            "stream": False,
            "response_format": {"type": "json_object"},
        }

        start = time.time()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=body,
                    headers=headers,
                )
        except httpx.ConnectError as e:
            raise RuntimeError(f"KoboldCPP connection failed: {e}")
        except httpx.TimeoutException:
            raise TimeoutError(f"KoboldCPP did not answer within {self.timeout:.0f}s")

        if response.status_code >= 400:
            raise RuntimeError(f"KoboldCPP API error {response.status_code}: {response.text[:200]}")

        try:
            data = response.json()
        except ValueError:
            raise RuntimeError(f"KoboldCPP returned non-JSON: {response.text[:200]}")

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"KoboldCPP returned no choices: {data}")

        message = choices[0].get("message", {})
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content
                if isinstance(part, dict)
            )

        usage = data.get("usage") or {}
        tokens = usage.get("total_tokens", 0) or 0

        return LLMResponse(
            content=content.strip(),
            model=self.model_name,
            tokens_used=int(tokens),
            latency_ms=int((time.time() - start) * 1000),
        )


def probe_koboldcpp(base_url: str = "", api_key: str = "") -> dict:
    """Check if KoboldCPP is reachable and list models."""
    url = (base_url or os.getenv("KOBOLDCPP_URL", "http://127.0.0.1:5001/v1")).rstrip("/")
    headers = {"Content-Type": "application/json"}
    key = api_key or os.getenv("KOBOLDCPP_API_KEY", "")
    if key:
        headers["Authorization"] = f"Bearer {key}"

    try:
        r = httpx.get(f"{url}/models", headers=headers, timeout=10)
        if r.status_code < 400:
            data = r.json()
            models = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
            return {"up": True, "models": models}
        return {"up": True, "detail": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"up": False, "detail": type(e).__name__}