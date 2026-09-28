from abc import ABC, abstractmethod
from typing import Optional
from pydantic import BaseModel
import google.generativeai as genai
import ollama
import asyncio
import os
import time
import logging

logger = logging.getLogger(__name__)


class LLMResponse(BaseModel):
    content: str
    model: str
    tokens_used: int
    latency_ms: int


class LLMClient(ABC):
    @abstractmethod
    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        pass


class GeminiClient(LLMClient):
    def __init__(self, api_key: str, model: str = None):
        genai.configure(api_key=api_key)
        model = model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        self.model = genai.GenerativeModel(model)
        self.model_name = model

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        start = time.time()
        try:
            full_prompt = f"{system}\n\n{prompt}" if system else prompt
            response = await asyncio.to_thread(self.model.generate_content, full_prompt)
            latency = int((time.time() - start) * 1000)
            
            tokens = 0
            if hasattr(response, 'usage_metadata'):
                tokens = response.usage_metadata.total_token_count
            
            return LLMResponse(
                content=response.text,
                model=self.model_name,
                tokens_used=tokens,
                latency_ms=latency
            )
        except Exception as e:
            logger.error(f"Gemini API error: {e}")
            raise


class OllamaClient(LLMClient):
    def __init__(self, base_url: str = None, model: str = "llama3.1:8b"):
        self.client = ollama.AsyncClient(host=base_url or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"))
        self.model = model

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        start = time.time()
        try:
            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})
            
            response = await self.client.chat(model=self.model, messages=messages)
            latency = int((time.time() - start) * 1000)

            # ollama python SDK <0.4 returns a dict; >=0.4 returns an object
            if isinstance(response, dict):
                content = response.get("message", {}).get("content", "")
                tokens = response.get("eval_count", 0) or 0
            else:
                content = response.message.content
                tokens = getattr(response, "eval_count", 0) or 0

            return LLMResponse(
                content=content,
                model=self.model,
                tokens_used=tokens,
                latency_ms=latency
            )
        except Exception as e:
            logger.error(f"Ollama API error: {e}")
            raise


class LLMManager:
    # Error signatures that mean "quota/billing", not "bad request" — these
    # disable Gemini for the rest of the day instead of retrying it.
    QUOTA_SIGNALS = ("429", "quota", "exceeded", "rate_limit", "rate-limit",
                     "ratelimit", "billing", "permission_denied")

    def __init__(self, primary: LLMClient, fallback: LLMClient, quota_store=None):
        self.primary = primary
        self.fallback = fallback
        self.quota_store = quota_store

    @classmethod
    def _is_quota_error(cls, e: Exception) -> bool:
        msg = str(e).lower()
        return any(s in msg for s in cls.QUOTA_SIGNALS)

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        use_primary = self.primary is not None
        if use_primary and self.quota_store is not None:
            try:
                use_primary = self.quota_store.is_gemini_enabled()
            except Exception as e:
                logger.warning(f"Quota check failed (assuming enabled): {e}")
            if not use_primary:
                logger.info("Gemini quota exhausted for today, using Ollama fallback")
        if not use_primary:
            return await self.fallback.complete(prompt, system, **kwargs)
        try:
            resp = await self.primary.complete(prompt, system, **kwargs)
            if self.quota_store is not None:
                try:
                    self.quota_store.record_gemini_use(resp.tokens_used)
                except Exception as e:
                    logger.warning(f"Quota record failed: {e}")
            return resp
        except Exception as e:
            if self._is_quota_error(e) and self.quota_store is not None:
                try:
                    self.quota_store.disable_gemini_today(str(e)[:200])
                    logger.warning("Gemini disabled for today (quota), using Ollama fallback")
                except Exception as ie:
                    logger.warning(f"Quota disable failed: {ie}")
            else:
                logger.warning(f"Primary LLM failed: {e}, falling back to Ollama")
            return await self.fallback.complete(prompt, system, **kwargs)