"""opencode as the first LLM link, over its local server.

Two routes to the same models, and which one works depends on something
outside this project:

  local   the opencode server the desktop app already runs. opencode's free
          models answer only from inside opencode -- a direct call to the hosted
          endpoint is refused with FreeTierError: "the free tier can only be
          used from within OpenCode" -- and a request to a local server is
          inside opencode. Measured: all five console free models answer,
          including nemotron-3-ultra-free and muse-spark-1.3, which the hosted
          endpoint does not serve at all.

  hosted  opencode's OpenAI-compatible endpoint. Needs a paid model and a key
          with funds behind it. Kept as a second route because it is the only
          one that reaches the strong models, once the account has credit.

So the local route is tried first and the hosted one after it, and the models
that matter -- the free ones -- work today with nothing configured beyond
starting the server.

Measured on the real job, an eight-scene package with every narration inside
the length rule:

    muse-spark-1.3-contributor-free     10s   8/8 scenes  8/8 in length
    space-bunny-free                    11s   8/8          8/8
    longcat-2.5-preview-free            17s   8/8          8/8
    mimo-v2.6-flash-free                46s   8/8          8/8
    nemotron-3-ultra-free               11s   8/8          0/8  (too short)

An agent reply is treated as text to extract from, not as the answer: the
reply arrives as parts and the reasoning ones are skipped, so a line of the
model thinking out loud never reaches a script.
"""
import asyncio
import base64
import logging
import os
import time
from typing import Optional

import httpx

from src.llm.client import LLMClient, LLMResponse

logger = logging.getLogger(__name__)

LOCAL_URL = "http://127.0.0.1:4097"
HOSTED_BASE = "https://opencode.ai/inference/openai/v1"
HOSTED_MODELS_URL = "https://opencode.ai/inference/v1/models"

# Muse Spark measured fastest of the free models and the only one to meet the
# brief first time, so it is the default rather than a name chosen by reputation.
DEFAULT_MODEL = "muse-spark-1.3-contributor-free"


def _setting(name: str, default: str = "") -> str:
    """Read a setting the way the rest of the project does.

    Not os.getenv alone. The .env file is loaded into the pydantic settings
    object and never into the process environment, so a plain os.environ read
    returns nothing for a correctly configured value -- which made the probe
    report the local server as needing a password it had, and would have made
    the client fall back to the hosted route for the wrong reason.

    Anything already exported still wins, so the launcher and PM2 can override.
    """
    from src.utils.config import settings

    value = os.environ.get(name)
    if not value:
        value = getattr(settings, name.lower(), "")
    return str(value or default).strip()


def _split_model(model: str) -> tuple:
    """'provider/id' or bare 'id' -> (provider, id)."""
    model = (model or "").strip()
    if "/" in model:
        provider, _, rest = model.partition("/")
        return provider, rest
    return "opencode", model


class OpencodeClient(LLMClient):
    """opencode, preferring the local server and falling back to the endpoint."""

    # Not metered here. The quota accounting this pipeline has only knows
    # Gemini, and a number for a provider it does not track would mean nothing.
    metered = None

    def __init__(
        self,
        model: str = "",
        local_url: str = "",
        local_password: str = "",
        api_key: str = "",
        hosted_url: str = "",
        timeout: float = 180.0,
    ):
        self.model = (model or _setting("OPENCODE_MODEL") or DEFAULT_MODEL).strip()
        self.local_url = (local_url or _setting("OPENCODE_LOCAL_URL")
                          or LOCAL_URL).rstrip("/")
        self.local_password = (local_password or
                               _setting("OPENCODE_SERVER_PASSWORD"))
        self.api_key = (api_key or _setting("OPENCODE_API_KEY")).strip()
        # HOSTED_BASE, not "https://api.opencode.ai": that host answers chat
        # completions with 200 and a non-JSON body, so the fallback route could
        # never parse an answer. The real OpenAI-compatible endpoint is
        # opencode.ai/inference/openai/v1 (the same one HOSTED_MODELS_URL
        # above lists models from). The bad host is rejected even when it
        # arrives as an explicit argument: the worker always passes its config
        # value, so a "only when empty" guard would never run there.
        self.hosted_url = (hosted_url or _setting("OPENCODE_BASE_URL")
                           or HOSTED_BASE).rstrip("/")
        if self.hosted_url == "https://api.opencode.ai":
            self.hosted_url = HOSTED_BASE
        self.timeout = timeout
        self.provider, self.model_id = _split_model(self.model)
        self.model_name = f"opencode:{self.model_id}"
        self._session_id: Optional[str] = None

    # ------------------------------------------------------------------ local
    def _local_auth(self) -> dict:
        if not self.local_password:
            return {}
        raw = f"opencode:{self.local_password}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}

    async def _session(self, client: httpx.AsyncClient) -> str:
        if self._session_id:
            return self._session_id
        try:
            r = await client.post(f"{self.local_url}/session",
                                  json={"title": "ai-reel"}, headers=self._local_auth())
            if r.status_code < 400:
                self._session_id = (r.json() or {}).get("id")
        except Exception as e:
            logger.debug("opencode local: no session (%s)", e)
        return self._session_id or "probe"

    async def _via_local(self, prompt: str, system: str) -> LLMResponse:
        started = time.time()
        body = {
            "model": {"providerID": self.provider, "modelID": self.model_id},
            "parts": [{"type": "text", "text": prompt}],
        }
        if system:
            body["system"] = system
        headers = {"Content-Type": "application/json", **self._local_auth()}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            sid = await self._session(client)
            try:
                r = await client.post(
                    f"{self.local_url}/session/{sid}/message", json=body,
                    headers=headers)
            except Exception:
                # A session that has gone stale is the common case, not a dead
                # server, so it is worth one retry on a fresh one.
                self._session_id = None
                sid = await self._session(client)
                r = await client.post(
                    f"{self.local_url}/session/{sid}/message", json=body,
                    headers=headers)

            if r.status_code in (401, 403):
                raise PermissionError(
                    f"opencode local server wants a password ({r.status_code}). "
                    "Set OPENCODE_SERVER_PASSWORD to match "
                    "Start-opencode.bat.")
            if r.status_code >= 400:
                raise RuntimeError(
                    f"opencode local HTTP {r.status_code}: {r.text[:160]}")

            payload = r.json() or {}
            info = payload.get("info") or {}
            if not self._session_id and info.get("sessionID"):
                self._session_id = info["sessionID"]

        content = _reply_text(payload)
        if not content:
            # A reasoning model occasionally spends its whole reply on a
            # reasoning part and returns no text. It is one flaky answer, not
            # a broken server: ask again once on a fresh session before the
            # link is given up and the topic falls to a weaker model.
            self._session_id = None
            async with httpx.AsyncClient(timeout=self.timeout) as retry_client:
                sid = await self._session(retry_client)
                r = await retry_client.post(
                    f"{self.local_url}/session/{sid}/message", json=body,
                    headers=headers)
            if r.status_code < 400:
                payload = r.json() or {}
                content = _reply_text(payload)
            if not content:
                raise ValueError("opencode returned no text" + _reason(payload))
        return LLMResponse(
            content=content,
            # The link's own name (`opencode:<model>`), not the bare model id:
            # the script stage stores whatever comes back as the topic's
            # author and matches it against chain names for pinning, and a
            # bare id matched nothing ("Tried: beam-free" instead of the
            # chain link it actually was).
            model=self.model_name,
            tokens_used=_tokens_of(payload),
            latency_ms=int((time.time() - started) * 1000),
        )

    # ----------------------------------------------------------------- hosted
    async def _via_hosted(self, prompt: str, system: str) -> LLMResponse:
        messages = ([{"role": "system", "content": system}] if system else []) + \
                   [{"role": "user", "content": prompt}]
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        started = time.time()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                r = await client.post(f"{self.hosted_url}/chat/completions",
                                      headers=headers,
                                      json={"model": self.model, "messages": messages,
                                            "temperature": 0.7,
                                            "max_tokens": 4096})
            except httpx.TimeoutException:
                raise TimeoutError(
                    f"opencode did not answer within {self.timeout:.0f}s")
            if r.status_code == 402:
                raise RuntimeError(
                    "opencode: the key is valid but the account has no funds "
                    "for this model (402). Top up at opencode.ai/console, or "
                    "use a free model through the local server.")
            if r.status_code in (401, 403):
                detail = _error_message(r)
                if "FreeTierError" in detail or "within OpenCode" in detail:
                    raise PermissionError(
                        "opencode's free tier only answers from inside opencode, "
                        f"so the hosted endpoint cannot use it ({detail[:80]}). "
                        "Start the local server instead.")
                raise PermissionError(
                    f"opencode rejected the token ({r.status_code}); check "
                    f"OPENCODE_API_KEY.{(' Said: ' + detail[:80]) if detail else ''}")
            if r.status_code >= 400:
                raise RuntimeError(
                    f"opencode HTTP {r.status_code}: {r.text[:160]}")
            try:
                data = r.json() or {}
            except ValueError:
                # This host can answer 200 with an HTML page; say so instead
                # of surfacing a raw JSONDecodeError from deep in httpx.
                raise RuntimeError(
                    f"opencode hosted returned non-JSON from {self.hosted_url} "
                    f"(first bytes: {r.text[:60]!r})")

        content = _content_of(data)
        if not content:
            raise ValueError("opencode returned no text")
        usage = data.get("usage") or {}
        return LLMResponse(
            content=content,
            model=self.model_name,
            tokens_used=int(usage.get("total_tokens") or 0),
            latency_ms=int((time.time() - started) * 1000),
        )

    # -------------------------------------------------------------------- api
    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        text = (prompt or "").strip()
        if not text:
            raise ValueError("opencode: empty prompt")

        local_error = None
        try:
            return await self._via_local(text, system)
        except Exception as e:
            local_error = e
            logger.info("opencode local unavailable (%s); trying the endpoint", e)

        try:
            return await self._via_hosted(text, system)
        except Exception as hosted:
            # Both failed. Report the local one first: it is the route that
            # works when the server is running, so a problem there is the one
            # worth acting on.
            raise RuntimeError(
                f"opencode failed both ways. Local: {local_error}. "
                f"Hosted: {hosted}") from hosted


def _error_message(r) -> str:
    try:
        err = (r.json() or {}).get("error") or {}
        return str(err.get("message") or err.get("type") or "")
    except Exception:
        return ""


def _reason(payload: dict) -> str:
    """The server's error line for a reply that came back with no text.

    An upstream refusal (quota, blocked network, model removed) arrives as a
    200 with the explanation in `info.error` and an empty `parts` list. Reporting
    only "returned no text" made that look like a flaky model and hid the real
    cause -- a free tier refusing a whole IP range read exactly like a bad reply.
    """
    info = (payload or {}).get("info") or {}
    error = info.get("error") or {}
    data = error.get("data") if isinstance(error, dict) else None
    message = ""
    if isinstance(data, dict):
        message = str(data.get("message") or data.get("responseBody") or "")
    if not message and isinstance(error, dict):
        message = str(error.get("name") or "")
    return f": {message[:300]}" if message else ""


def _reply_text(payload: dict) -> str:
    """The answer out of an opencode message.

    Parts arrive as a list and the text ones are wanted. A reasoning or tool
    part is skipped rather than concatenated, so the model's reasoning never
    reaches a script as if it were the answer.
    """
    out = []
    for part in payload.get("parts") or []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text" and part.get("text"):
            out.append(str(part["text"]))
        elif part.get("type") == "step-finish" and part.get("content"):
            out.append(str(part["content"]))
    return "\n".join(out).strip()


def _content_of(data: dict) -> str:
    """The answer out of a chat completions reply, in either shape."""
    choices = data.get("choices") or []
    if not choices:
        return ""
    content = (choices[0].get("message") or {}).get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(
            str(p.get("text")) for p in content
            if isinstance(p, dict) and p.get("text")).strip()
    return ""


def _tokens_of(payload: dict) -> int:
    t = (payload.get("info") or {}).get("tokens") or {}
    cache = t.get("cache") or {}
    return int(t.get("input") or 0) + int(t.get("output") or 0) \
        + int(cache.get("read") or 0) + int(cache.get("write") or 0)


def probe(local_url: str = "", local_password: str = "",
          api_key: str = "") -> dict:
    """What opencode can reach right now, and which models it offers."""
    out = {"local": _probe_local(local_url, local_password),
           "hosted": _probe_hosted(api_key)}
    models = out["local"].get("models") or []
    out["free_models"] = [m for m in models if "free" in m or m == "freemodel"]
    return out


def _probe_local(url: str, password: str) -> dict:
    url = (url or _setting("OPENCODE_LOCAL_URL") or LOCAL_URL).rstrip("/")
    headers = {}
    secret = password or _setting("OPENCODE_SERVER_PASSWORD")
    if secret:
        raw = f"opencode:{secret}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    try:
        r = httpx.get(f"{url}/provider", headers=headers, timeout=12)
        if r.status_code in (401, 403):
            return {"up": True, "authed": False,
                    "detail": f"password required ({r.status_code})"}
        if r.status_code >= 400:
            return {"up": True, "authed": None, "detail": f"HTTP {r.status_code}"}
        data = r.json()
        models = set()
        for p in data.get("all") or []:
            if p.get("id") == "opencode":
                models |= set((p.get("models") or {}).keys())
        return {"up": True, "authed": True,
                "models": sorted(models),
                "providers": data.get("connected") or []}
    except Exception as e:
        return {"up": False, "detail": type(e).__name__}


def _probe_hosted(api_key: str) -> dict:
    key = (api_key or _setting("OPENCODE_API_KEY")).strip()
    if not key:
        return {"configured": False}
    try:
        r = httpx.get(HOSTED_MODELS_URL,
                      headers={"Authorization": f"Bearer {key}"}, timeout=12)
        return {"configured": True, "status": r.status_code,
                "models": [m.get("id") for m in (r.json().get("data") or [])
                           if m.get("id")][:40]}
    except Exception as e:
        return {"configured": True, "detail": type(e).__name__}