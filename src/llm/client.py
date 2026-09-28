from abc import ABC, abstractmethod
from typing import Optional
from pydantic import BaseModel
import google.generativeai as genai
import ollama
import asyncio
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
    def __init__(self, api_key: str, model: str = "gemini-1.5-flash"):
        genai.configure(api_key=api_key)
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
    def __init__(self, base_url: str = "http://localhost:11434", model: str = "llama3.1:8b"):
        self.client = ollama.AsyncClient(host=base_url)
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
            
            tokens = 0
            if hasattr(response, 'eval_count'):
                tokens = response.eval_count
            
            return LLMResponse(
                content=response.message.content,
                model=self.model,
                tokens_used=tokens,
                latency_ms=latency
            )
        except Exception as e:
            logger.error(f"Ollama API error: {e}")
            raise


class LLMManager:
    def __init__(self, primary: LLMClient, fallback: LLMClient):
        self.primary = primary
        self.fallback = fallback

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        try:
            return await self.primary.complete(prompt, system, **kwargs)
        except Exception as e:
            logger.warning(f"Primary LLM failed: {e}, falling back to Ollama")
            return await self.fallback.complete(prompt, system, **kwargs)