from abc import ABC, abstractmethod
from typing import Dict, Optional
import json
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
    # Which quota bucket a successful call counts against ("gemini" or None).
    metered: str | None = None

    @abstractmethod
    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        pass


class GeminiClient(LLMClient):
    metered = "gemini"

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


class KiloClient(LLMClient):
    """Kilo AI Gateway (OpenAI-compatible chat completions).

    Used as the first link in the chain when KILO_API_KEY + KILO_MODEL are
    set, so free gateway models are tried before paid Gemini quota is spent.
    Auth failures (401/403/bad key) disable it for the day; transient
    errors just fall through to the next link. Usage is counted like Gemini.
    """

    metered = "kilo"
    DISABLE_SIGNALS = ("401", "403", "unauthorized", "invalid_api_key",
                       "invalid api key", "forbidden", "inactive key")

    def __init__(self, api_key: str = None, model: str = None, base_url: str = None,
                 timeout: float = None):
        self.api_key = api_key or os.getenv("KILO_API_KEY", "")
        raw_model = model or os.getenv("KILO_MODEL", "")
        # Comma-separated list: tried in order, first success wins. Lets a
        # busy free model roll over to the next one instead of failing out.
        self.models = [m.strip() for m in raw_model.split(",") if m.strip()]
        self.model = self.models[0] if self.models else ""
        self.base_url = (base_url or os.getenv(
            "KILO_BASE_URL", "https://api.kilo.ai/api/gateway")).rstrip("/")
        # Free gateway models queue for minutes on a long prompt; 120s cut them
        # off mid-script and the whole chain fell through to the local model.
        self.timeout = timeout or float(os.getenv("KILO_TIMEOUT", "300"))
        self.model_name = f"kilo:{self.model}"

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        import httpx
        if not self.api_key or not self.models:
            raise RuntimeError("Kilo not configured (KILO_API_KEY/KILO_MODEL)")
        start = time.time()
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        last_error: Exception | None = None
        for model in self.models:
            # Script packages are large (8 scenes with prompts); a small cap
            # truncates the JSON mid-object and nothing downstream can parse it.
            body = {"model": model, "messages": messages,
                    "max_tokens": kwargs.get("max_tokens", 8000),
                    "temperature": kwargs.get("temperature", 0.7),
                    "stream": False,
                    "response_format": {"type": "json_object"}}
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/chat/completions", json=body,
                        headers={"Authorization": f"Bearer {self.api_key}",
                                 "Content-Type": "application/json"})
            except Exception as e:
                logger.warning(f"Kilo model {model} transport error: {e}")
                last_error = e
                continue
            if response.status_code >= 400:
                logger.warning(f"Kilo model {model} error {response.status_code}: "
                               f"{response.text[:200]}")
                last_error = RuntimeError(
                    f"Kilo API error {response.status_code}: {response.text[:200]}")
                continue
            try:
                data = response.json()
            except ValueError:
                last_error = RuntimeError(
                    f"Kilo returned non-JSON: {response.text[:200]}")
                continue
            choices = data.get("choices") or []
            if not choices:
                # A 200 with an error envelope must not look like a good answer.
                last_error = RuntimeError(
                    f"Kilo returned no choices: {json.dumps(data)[:200]}")
                logger.warning(str(last_error))
                continue
            try:
                message = choices[0]["message"]
                content = message.get("content") or ""
                if isinstance(content, list):  # some gateways return content blocks
                    content = "".join(
                        part.get("text", "") for part in content
                        if isinstance(part, dict))
                tokens = (data.get("usage") or {}).get("total_tokens", 0) or 0
            except (KeyError, IndexError, TypeError, ValueError) as e:
                last_error = RuntimeError(f"Kilo returned an unparseable response: {e}")
                continue
            self.model_name = f"kilo:{model}"
            return LLMResponse(content=content, model=self.model_name,
                               tokens_used=int(tokens),
                               latency_ms=int((time.time() - start) * 1000))
        raise last_error if last_error is not None else RuntimeError("Kilo failed")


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

    def __init__(self, primary: LLMClient, fallback: LLMClient,
                   tertiary: LLMClient = None, quota_store=None,
                   call_timeout: float = 240.0):
        self.primary = primary
        self.fallback = fallback
        self.tertiary = tertiary
        self.quota_store = quota_store
        self.call_timeout = call_timeout
        # Consecutive failures per link name. A gateway that returns garbage
        # on every call would otherwise be paid for on every call.
        self._unhealthy: Dict[str, int] = {}

    @classmethod
    def _is_quota_error(cls, e: Exception) -> bool:
        msg = str(e).lower()
        return any(s in msg for s in cls.QUOTA_SIGNALS)

    def _chain(self) -> list:
        return [c for c in (self.primary, self.fallback, self.tertiary)
                if c is not None]

    def _is_enabled(self, client) -> bool:
        metered = getattr(client, "metered", None)
        if not metered or self.quota_store is None:
            return True
        fn = getattr(self.quota_store, f"is_{metered}_enabled", None)
        if fn is None:
            return True
        try:
            return bool(fn())
        except Exception as e:
            logger.warning(f"Quota check failed (assuming enabled): {e}")
            return True

    def _record(self, client, tokens: int) -> None:
        metered = getattr(client, "metered", None)
        if not metered or self.quota_store is None:
            return
        fn = getattr(self.quota_store, f"record_{metered}_use", None)
        if fn is None:
            return
        try:
            fn(tokens)
        except Exception as e:
            logger.warning(f"Quota record failed: {e}")

    def _disable(self, client, reason: str) -> None:
        metered = getattr(client, "metered", None)
        if not metered or self.quota_store is None:
            return
        # Gemini uses disable_gemini_today; Kilo uses disable_kilo_today.
        fn = getattr(self.quota_store, f"disable_{metered}_today", None)
        if fn is None and metered == "gemini":
            fn = getattr(self.quota_store, "disable_gemini_today", None)
        if fn is None:
            return
        try:
            fn(reason[:200])
            logger.warning(f"{type(client).__name__} disabled for today, trying next link")
        except Exception as ie:
            logger.warning(f"Quota disable failed: {ie}")

    @staticmethod
    def _disable_signals(client) -> tuple:
        custom = getattr(client, "DISABLE_SIGNALS", None)
        if custom:
            return custom
        if getattr(client, "metered", None) == "gemini":
            return LLMManager.QUOTA_SIGNALS
        return ()

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        chain = self._chain()
        if not chain:
            raise RuntimeError("LLM chain is empty: no clients configured")
        last_error: Exception | None = None
        for client in chain:
            name = getattr(client, "model_name", None) or type(client).__name__
            if self._unhealthy.get(name, 0) >= 2:
                logger.info(f"{name} is failing repeatedly, skipping to next link")
                continue
            if not self._is_enabled(client):
                logger.info(f"{name} disabled for today, skipping to next link")
                continue
            try:
                # A link that never answers would otherwise stall the worker
                # with the job left active: the queue is single-threaded.
                resp = await asyncio.wait_for(
                    client.complete(prompt, system, **kwargs),
                    timeout=self.call_timeout,
                )
            except asyncio.TimeoutError:
                last_error = RuntimeError(f"{name} timed out after {self.call_timeout:.0f}s")
                logger.warning(str(last_error))
                self._unhealthy[name] = self._unhealthy.get(name, 0) + 1
                continue
            except Exception as e:
                last_error = e
                msg = str(e).lower()
                if any(s in msg for s in self._disable_signals(client)):
                    self._disable(client, str(e))
                else:
                    logger.warning(f"{name} failed: {e}, trying next link")
                    self._unhealthy[name] = self._unhealthy.get(name, 0) + 1
                continue
            self._unhealthy[name] = 0
            self._record(client, resp.tokens_used)
            return resp
        raise last_error if last_error is not None else RuntimeError("LLM chain failed")