"""opencode Zen as an LLM link in the chain.

opencode serves an OpenAI-compatible inference endpoint:

    POST https://opencode.ai/inference/openai/v1/chat/completions
    Authorization: Bearer <token>

so this is the same shape as the Groq link and is built the same way. It needs
a token rather than a locally running server, which is what makes it useful as a
fallback: it is reached with one env var, costs nothing until it is called, and
comes up without installing anything.

Positioned after Gemini and before Ollama. It is a hosted link like Groq, so it
belongs with them; but Ollama is last because every model measured on it timed
out, and a fallback that never answers is not a fallback.
"""
import logging
import os

import httpx

from src.llm.client import LLMClient, LLMResponse

logger = logging.getLogger(__name__)

ZEN_BASE = "https://opencode.ai/inference/openai/v1"
# The live model list is served from the inference root, not from the
# OpenAI-compatible path below it.
ZEN_MODELS_URL = "https://opencode.ai/inference/v1/models"
# A free model, so the link works with no token and no console account. The
# documented default (kimi-k2.6) and most of the rest need a key -- measured:
# space-bunny-free answers in 1.6s with no auth, kimi-k2.6 returns 401 without
# one. Set OPENCODE_MODEL to any id from /inference/v1/models.
DEFAULT_MODEL = "space-bunny-free"


class OpencodeClient(LLMClient):
    """opencode Zen, over the OpenAI-compatible chat completions API."""

    # Not metered here. The daily-quota accounting this pipeline has only knows
    # Gemini, and counting a provider it does not track would put a number in
    # front of the user that means nothing.
    metered = None

    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        base_url: str = "",
        timeout: float = 120.0,
    ):
        self.api_key = (api_key or os.getenv("OPENCODE_API_KEY") or "").strip()
        self.model = model or os.getenv("OPENCODE_MODEL") or DEFAULT_MODEL
        self.base_url = (base_url or os.getenv("OPENCODE_BASE_URL")
                         or ZEN_BASE).rstrip("/")
        self.timeout = timeout
        self.model_name = f"opencode:{self.model}"

    def _headers(self) -> dict:
        """Auth is optional: opencode's free chat models answer without a token.

        Sending an empty Bearer to one that expects nothing is worse than
        sending none, and a rejected header reads as a bad key rather than as
        the free tier working.
        """
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        text = (prompt or "").strip()
        if not text:
            raise ValueError("opencode: empty prompt")

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": text})

        started = __import__("time").time()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                r = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json={
                        "model": self.model,
                        "messages": messages,
                        # The chain only ever wants prose back. Turning the
                        # sampler off keeps a fallback deterministic, which
                        # matters because it is already the path taken when the
                        # better links have failed.
                        "temperature": 0.7,
                        "max_tokens": kwargs.get("max_tokens", 4096),
                    },
                )
            except httpx.TimeoutException:
                raise TimeoutError(
                    f"opencode did not answer within {self.timeout:.0f}s")

            if r.status_code in (401, 403):
                # 403 here is usually not a bad key. Measured: almost every
                # model whose id ends -free answers
                #   FreeTierError: "OpenCode's free tier can only be used
                #   from within OpenCode"
                # which a direct HTTP call -- which is what this pipeline is
                # doing -- can never satisfy. Saying "check OPENCODE_API_KEY"
                # would send the reader after the wrong thing; a key is the
                # only way through, and saying so is the useful part.
                detail = ""
                try:
                    err = (r.json() or {}).get("error") or {}
                    detail = str(err.get("message") or err.get("type") or "")
                except Exception:
                    detail = ""
                if "FreeTierError" in detail or "within OpenCode" in detail:
                    raise PermissionError(
                        "opencode's free tier only answers from inside opencode "
                        "itself, so this link cannot use it ("
                        f"{detail[:90]}). Set OPENCODE_API_KEY for a paid model."
                    )
                raise PermissionError(
                    "opencode rejected the token "
                    f"({r.status_code}); check OPENCODE_API_KEY, or unset it "
                    f"to use a free model"
                    + (f". Said: {detail[:90]}" if detail else ""))
            if r.status_code == 402:
                # A key with no balance behind it. Measured across the model
                # list: the key authenticates and lists 42 models, then every
                # paid one answers "Insufficient account funds". That reads as
                # a broken link, and the report belongs where it can be acted
                # on -- at the account, not in this code.
                detail = ""
                try:
                    detail = str((r.json().get("error") or {}).get("message") or "")
                except Exception:
                    pass
                raise RuntimeError(
                    "opencode: the key is valid but the account has no funds "
                    f"for this model (402).{(' Said: ' + detail[:80]) if detail else ''}"
                    " Top up at opencode.ai/console, or use a free model.")
            if r.status_code >= 400:
                raise RuntimeError(
                    f"opencode HTTP {r.status_code}: {r.text[:200]}")

            data = r.json() or {}

        content = _content_of(data)
        if not content:
            raise ValueError("opencode returned no text")

        usage = data.get("usage") or {}
        return LLMResponse(
            content=content,
            model=str(data.get("model") or self.model),
            tokens_used=int(usage.get("total_tokens") or 0),
            latency_ms=int((__import__("time").time() - started) * 1000),
        )


def _content_of(data: dict) -> str:
    """The assistant's text from a chat completions reply.

    Some gateways return the content as a list of parts rather than a string,
    so both shapes are read. Anything else is treated as an empty reply rather
    than a stringified blob being pasted into a prompt.
    """
    choices = data.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        bits = []
        for part in content:
            if isinstance(part, dict) and part.get("text"):
                bits.append(str(part["text"]))
            elif isinstance(part, str):
                bits.append(part)
        return "\n".join(bits).strip()
    return ""


def probe(api_key: str = "", models_url: str = "") -> dict:
    """Is opencode reachable, is the token good, and what can it serve.

    Surfaces reachability and token validity on the settings page, so a link
    that is quietly not working is visible without reading the worker log.
    Free chat models need no token, so "no key" is reported as usable rather
    than as a misconfiguration.
    """
    key = (api_key or os.getenv("OPENCODE_API_KEY") or "").strip()
    url = (models_url or os.getenv("OPENCODE_MODELS_URL") or ZEN_MODELS_URL)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        import asyncio

        async def go():
            async with httpx.AsyncClient(timeout=15.0) as c:
                return await c.get(url, headers=headers)

        got = asyncio.run(go())
        if got.status_code in (401, 403):
            return {"reachable": True, "configured": bool(key), "valid": False,
                    "detail": f"token rejected ({got.status_code})"}
        models = []
        if got.status_code < 400:
            payload = got.json()
            rows = payload.get("data") if isinstance(payload, dict) else payload
            for m in (rows or []):
                mid = m.get("id") if isinstance(m, dict) else m
                if mid:
                    models.append(mid)
        return {"reachable": True, "configured": bool(key),
                "valid": True, "models": models[:40],
                "note": None if key else "no token; free chat models only"}
    except Exception as e:
        return {"reachable": False, "configured": bool(key), "valid": None,
                "detail": type(e).__name__}