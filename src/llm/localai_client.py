"""LocalAI / LM Studio / Jan.ai client - OpenAI-compatible local inference.

All three expose an OpenAI-compatible API at /v1/chat/completions.
LocalAI: http://localhost:8080/v1
LM Studio: http://localhost:1234/v1
Jan.ai: http://localhost:1337/v1
"""
import asyncio
import logging
import os
import time
from typing import Optional

import httpx

from src.llm.client import LLMClient, LLMResponse

logger = logging.getLogger(__name__)


class LocalAIClient(LLMClient):
    """OpenAI-compatible local inference (LocalAI, LM Studio, Jan.ai, Ollama OpenAI endpoint)."""

    metered = None

    def __init__(
        self,
        base_url: str = "",
        api_key: str = "not-needed",
        model: str = "",
        timeout: float = 180.0,
    ):
        self.base_url = (base_url or os.getenv("LOCALAI_BASE_URL", "http://127.0.0.1:8080/v1")).rstrip("/")
        self.api_key = api_key or os.getenv("LOCALAI_API_KEY", "not-needed")
        self.model = model or os.getenv("LOCALAI_MODEL", "")
        self.timeout = timeout
        self.model_name = f"localai:{self.model}" if self.model else "localai"

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        if not self.model:
            raise RuntimeError("LocalAI model not configured (set LOCALAI_MODEL or localai_model in .env)")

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
        if self.api_key and self.api_key != "not-needed":
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=body,
                    headers=headers,
                )
        except httpx.ConnectError as e:
            raise RuntimeError(f"LocalAI connection failed: {e}")
        except httpx.TimeoutException:
            raise TimeoutError(f"LocalAI did not answer within {self.timeout:.0f}s")

        if response.status_code >= 400:
            raise RuntimeError(f"LocalAI API error {response.status_code}: {response.text[:200]}")

        try:
            data = response.json()
        except ValueError:
            raise RuntimeError(f"LocalAI returned non-JSON: {response.text[:200]}")

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"LocalAI returned no choices: {data}")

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


def probe_localai(base_url: str = "", api_key: str = "") -> dict:
    """Check if LocalAI/LM Studio/Jan.ai is reachable and list models."""
    url = (base_url or os.getenv("LOCALAI_BASE_URL", "http://127.0.0.1:8080/v1")).rstrip("/")
    headers = {"Content-Type": "application/json"}
    key = api_key or os.getenv("LOCALAI_API_KEY", "not-needed")
    if key and key != "not-needed":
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