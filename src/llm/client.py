from abc import ABC, abstractmethod
from typing import Dict, Optional
import json
from pydantic import BaseModel
import google.generativeai as genai
import httpx
import ollama
import asyncio
import os
import time
import logging

from src.queue.resilience import StageError

logger = logging.getLogger(__name__)


class PermanentStageError(StageError):
    """A failure no retry can fix, so the worker fails the job immediately.

    A missing API key or an empty chain is a configuration problem. Retrying
    it three times with pauses would just delay the message that says what to
    change, which is the one thing the failure needs to do.
    """

    def __init__(self, message: str, advice: str = ""):
        super().__init__(message, transient=False, advice=advice)

# TCP connect budget per attempt. A provider that cannot even accept a
# connection within this window is skipped immediately instead of hanging
# the whole chain; slow-but-working generations still get their full read
# budget via each client's own timeout.
CONNECT_TIMEOUT_S = float(os.getenv("LLM_CONNECT_TIMEOUT", "5"))


def _http_timeout(read_timeout: float) -> httpx.Timeout:
    return httpx.Timeout(connect=CONNECT_TIMEOUT_S, read=read_timeout,
                         write=10.0, pool=CONNECT_TIMEOUT_S)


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
        # Keep the name: self.model is a GenerativeModel object, which cannot
        # be serialised for the model picker or matched for a pinned choice.
        self.model_name = model
        self.models = [model]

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
            raise PermanentStageError(
            "Kilo not configured (KILO_API_KEY/KILO_MODEL)",
            advice="set KILO_API_KEY and KILO_MODEL in .env")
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
                async with httpx.AsyncClient(timeout=_http_timeout(self.timeout)) as client:
                    response = await client.post(
                        f"{self.base_url}/chat/completions", json=body,
                        headers={"Authorization": f"Bearer {self.api_key}",
                                 "Content-Type": "application/json"})
            except Exception as e:
                logger.warning(f"Kilo model {model} transport error: {e}")
                last_error = e
                continue
            if response.status_code == 404:
                # A wrong model id never fixes itself: trying the next id on
                # the same dead list just burns another full timeout while a
                # topic waits. Fail the link at once and say what to change.
                raise RuntimeError(
                    f"Kilo model '{model}' does not exist "
                    f"({response.text[:120]}). Fix KILO_MODEL in .env.")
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
            if not content.strip():
                # The auto/free router sometimes answers 200 with no text at
                # all -- a request accepted and then aborted inside the
                # gateway. The request is idempotent, so resend the SAME
                # request (fresh body, not a cached one) at most twice before
                # giving this model id up and moving down the list.
                last_error = RuntimeError(
                    f"Kilo model {model} returned an empty response")
                retried = 0
                while retried < 2:
                    retried += 1
                    try:
                        async with httpx.AsyncClient(timeout=_http_timeout(self.timeout)) as rc:
                            response = await rc.post(
                                f"{self.base_url}/chat/completions", json=body,
                                headers={"Authorization": f"Bearer {self.api_key}",
                                         "Content-Type": "application/json"})
                    except Exception as e:
                        logger.warning(f"Kilo retry {retried} for {model}: {e}")
                        break
                    if response.status_code >= 400:
                        last_error = RuntimeError(
                            f"Kilo retry {retried} got {response.status_code}: "
                            f"{response.text[:200]}")
                        break
                    try:
                        data = response.json()
                    except ValueError:
                        break
                    choices = data.get("choices") or []
                    if not choices:
                        continue
                    try:
                        message = choices[0]["message"]
                        content = message.get("content") or ""
                        if isinstance(content, list):
                            content = "".join(
                                part.get("text", "") for part in content
                                if isinstance(part, dict))
                        tokens = (data.get("usage") or {}).get("total_tokens", 0) or 0
                    except (KeyError, IndexError, TypeError, ValueError):
                        continue
                    if content.strip():
                        self.model_name = f"kilo:{model}"
                        return LLMResponse(
                            content=content, model=self.model_name,
                            tokens_used=int(tokens),
                            latency_ms=int((time.time() - start) * 1000))
                logger.warning(f"Kilo model {model}: still empty after 2 retries")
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
        self.models = [model]
        # Named like the other links so a topic can pin this model too, and so
        # the manager's per-link breaker keys on a real name.
        self.model_name = f"ollama:{model}"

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


class GroqClient(LLMClient):
    """Groq's OpenAI-compatible chat API.

    Comma-separated models are tried in order, so a busy or de-listed model
    rolls over instead of failing the request. Groq's free tier is rate
    limited rather than quota'd: usage is counted, but only auth failures
    (401/403/bad key) disable the link for the day — 429s just fall through
    to the next link and succeed on retry.
    """

    metered = "groq"
    DISABLE_SIGNALS = ("401", "403", "unauthorized", "invalid_api_key",
                       "invalid api key", "forbidden", "inactive key")

    def __init__(self, api_key: str = None, model: str = None,
                 base_url: str = None, timeout: float = None):
        self.api_key = api_key or os.getenv("GROQ_API_KEY", "")
        # Keep the one-call scene package on the model that follows the
        # narration-to-visual brief more reliably. A failed/legacy environment
        # must not silently roll over to gpt-oss for this workload.
        raw_model = model or os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        self.models = [m.strip() for m in raw_model.split(",") if m.strip()]
        self.model = self.models[0] if self.models else ""
        self.base_url = (base_url or os.getenv(
            "GROQ_BASE_URL", "https://api.groq.com/openai")).rstrip("/")
        # The OpenAI-compatible path is /openai/v1/chat/completions. Accept
        # the bare /openai host people copy from the docs and fill in the /v1,
        # otherwise every call 404s with "Unknown request URL".
        if not self.base_url.endswith("/v1"):
            self.base_url += "/v1"
        self.timeout = timeout or float(os.getenv("GROQ_TIMEOUT", "120"))
        self.model_name = f"groq:{self.model}"

    def _is_quota_error(self, status: int, body: str) -> bool:
        text = (body or "").lower()
        if status in (401, 403):
            return True
        if status == 429:
            return True
        return any(s in text for s in ("rate_limit", "quota", "exceeded"))

    def _chat(self, model: str, messages: list, max_tokens: int) -> dict:
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": 0.7,
                    "max_tokens": max_tokens,
                },
                timeout=_http_timeout(self.timeout),
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise RuntimeError(f"Groq connect failed within 5s: {e}")
        if response.status_code >= 400:
            raise RuntimeError(
                f"Groq API error {response.status_code}: {response.text[:200]}")
        data = response.json()
        if not data.get("choices"):
            raise RuntimeError(
                f"Groq returned no choices: {json.dumps(data)[:200]}")
        return data

    async def complete(self, prompt: str, system: str = "", **kwargs) -> LLMResponse:
        start = time.time()
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        max_tokens = int(kwargs.get("max_tokens", 8192))

        last_error: Exception | None = None
        for model in (self.models or [self.model]):
            try:
                data = await asyncio.to_thread(
                    self._chat, model, messages, max_tokens)
            except Exception as e:
                last_error = e
                logger.warning(f"Groq model {model} failed: {e}")
                if self._is_quota_error(
                        getattr(e, "response", None) and e.response.status_code or 0,
                        str(e)):
                    # Rate limited: another model on the same key will be too.
                    break
                continue
            message = data["choices"][0].get("message", {})
            content = message.get("content") or ""
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content
                    if isinstance(part, dict))
            return LLMResponse(
                content=content,
                model=model,
                tokens_used=(data.get("usage") or {}).get("total_tokens", 0) or 0,
                latency_ms=int((time.time() - start) * 1000),
            )
        raise last_error if last_error is not None else RuntimeError("Groq returned nothing")


class LLMManager:
    # Error signatures that mean "quota/billing", not "bad request" — these
    # disable Gemini for the rest of the day instead of retrying it.
    QUOTA_SIGNALS = ("429", "quota", "exceeded", "rate_limit", "rate-limit",
                     "ratelimit", "billing", "permission_denied")

    def __init__(self, primary: LLMClient, fallback: LLMClient,
                   tertiary: LLMClient = None, quota_store=None,
                   call_timeout: float = 90.0, links: list = None,
                   unhealthy_ttl: float = 120.0, cooldown_s: float = 120.0):
        # A fixed list beats primary/fallback/tertiary: the chain has four
        # links now (gateway, Gemini, Groq, local) and the next provider added
        # should not mean changing the constructor again.
        self.links = [c for c in (links if links is not None
                                  else [primary, fallback, tertiary])
                      if c is not None]
        self.primary = self.links[0] if self.links else None
        self.fallback = self.links[1] if len(self.links) > 1 else None
        self.tertiary = self.links[2] if len(self.links) > 2 else None
        self.quota_store = quota_store
        # Writing a script should take seconds. A link that has not answered in
        # 90s is not going to: waiting out a 550B gateway model cost every
        # topic 180s of dead time before the chain reached a working link.
        self.call_timeout = call_timeout
        # Consecutive failures per link name, with the time of the last one: a
        # gateway that returns garbage on every call would otherwise be paid
        # for on every call.
        self._unhealthy: Dict[str, tuple] = {}
        # How long a link stays skipped after failing twice in a row, in memory and in
        # the database. Two minutes, on purpose. Both windows have to expire on
        # their own: a count that cannot decay is a deadlock, because the only
        # thing that clears it is a success from a link that is being skipped.
        # The persisted one used to be half an hour, which carried the same
        # deadlock across restarts -- Groq answered in a second from a new
        # process while the live worker skipped it, all four links went at once,
        # and 109 scripts failed in a row. Two minutes is enough to cover a
        # restart and short enough that a recovered gateway is used again
        # straight away.
        self._cooldown_s = cooldown_s
        self.unhealthy_ttl = unhealthy_ttl
        self._remembered = self._load_health()

    def _health_key(self) -> str:
        return "llm_unhealthy"

    def _load_health(self) -> Dict[str, float]:
        """Link health from the database, so a restart does not re-pay for a
        link that was already timing out."""
        if not self.quota_store:
            return {}
        try:
            raw = self.quota_store.get_setting(self._health_key(), "{}")
            import time as _t
            now = _t.time()
            return {k: float(v) for k, v in json.loads(raw).items() if float(v) > now}
        except Exception:
            return {}

    def _save_health(self, name: str, until: float) -> None:
        if not self.quota_store:
            return
        try:
            self.quota_store.set_setting(
                self._health_key(), json.dumps({name: until}))
        except Exception as e:
            logger.debug(f"could not record link health: {e}")

    def _can_answer(self, client) -> bool:
        """Is this link usable right now -- not quota-disabled, not failing?

        Deliberately does NOT treat "busy" as unavailable: a model that is
        merely slow or briefly rate-limited is exactly the case a pin exists
        to protect, and swapping it out would hand the work to a weaker model
        that then fails validation anyway.
        """
        name = getattr(client, "model_name", None) or type(client).__name__
        return not (self._is_enabled(client) is False or self._known_unhealthy(name))

    def _known_unhealthy(self, name: str) -> bool:
        """Should this link be skipped right now?

        The in-memory count has to expire. It did not, and that was a deadlock:
        two failures put a link over the threshold, a link over the threshold is
        skipped, and a skipped link can never succeed, so the only thing that
        could clear the count never ran. Groq answered in a second from a fresh
        process while the live worker skipped it, so all four links were skipped
        and every script failed with "LLM chain failed" -- 109 of them.

        The count is now read together with when it was last raised, and a link
        over the threshold is only skipped for _COOLDOWN_S. After that it is
        tried again: a link that has recovered proves itself, and one that has
        not fails again and goes back to being skipped for the same window. This
        is the usual open/half-open/closed breaker, and it means a gateway
        blip costs a minute rather than the rest of the process's life.
        """
        count, last = self._unhealthy.get(name, (0, 0.0))
        if count >= 2:
            if time.time() - last < self._cooldown_s:
                return True
            # Half-open: let it back in to prove itself.
            logger.info(f"{name} has been quiet for {self._cooldown_s:.0f}s, trying it again")
            self._unhealthy[name] = (1, time.time())
        until = self._remembered.get(name)
        if until and until > time.time():
            return True
        if until:
            self._remembered.pop(name, None)
        return False

    def _mark_healthy(self, name: str) -> None:
        self._unhealthy[name] = (0, 0.0)
        if self._remembered.pop(name, None) is not None:
            self._save_health(name, 0.0)

    @classmethod
    def _is_quota_error(cls, e: Exception) -> bool:
        msg = str(e).lower()
        return any(s in msg for s in cls.QUOTA_SIGNALS)

    def _chain(self) -> list:
        return list(self.links)

    def describe_links(self) -> list:
        """Every model this chain can run, for a picker in the UI.

        Only strings are taken from each client: GeminiClient holds a
        GenerativeModel object, which is not JSON serialisable and made the
        publish fail silently.
        """
        out = []
        for client in self.links:
            models = getattr(client, "models", None) or [getattr(client, "model", "?")]
            out.append({
                "link": str(getattr(client, "model_name", type(client).__name__)),
                "kind": type(client).__name__.replace("Client", "").lower(),
                "models": [str(m) for m in models if m],
            })
        return out

    def active_link_names(self) -> list:
        """Link names that can answer right now, in chain order.

        Quota-disabled and repeatedly-failing links (the persisted skip and
        the live one) are left out, so callers racing the chain do not spend
        a slot on a link that returns nothing. A name that expires out of
        fault memory comes back here on its own.
        """
        out = []
        for client in self.links:
            name = getattr(client, "model_name", None) or type(client).__name__
            if not self._is_enabled(client):
                continue
            if self._known_unhealthy(name):
                continue
            out.append(name)
        return out

    def _preferred(self, model: str):
        """The client that serves `model`, or None.

        Accepts a link name ("groq"), a model id ("qwen/qwen3.8-27b") or a
        namespaced name ("groq:qwen/qwen3.8-27b"). An unknown value returns
        None, so the request just uses the normal chain order.
        """
        if not model or model == "auto":
            return None
        wanted = model.strip()
        for client in self.links:
            name = getattr(client, "model_name", "") or ""
            if wanted and wanted in (name, name.split(":", 1)[-1]):
                return client
        for client in self.links:
            if wanted.lower() in [m.lower() for m in (getattr(client, "models", None) or [])]:
                return client
        for client in self.links:
            kind = type(client).__name__.replace("Client", "").lower()
            if wanted.lower() == kind:
                return client
        return None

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

    async def complete(self, prompt: str, system: str = "",
                       model: str = None, walk: bool = True, **kwargs) -> LLMResponse:
        chain = self._chain()
        preferred = self._preferred(model)
        if preferred is not None and preferred in chain:
            # A topic can pin the model that writes its script or its picture
            # prompts, and the pin is tried first.
            #
            # It is a preference, not a lockout. If the pinned link is
            # unavailable -- disabled by quota, or failing repeatedly -- the rest
            # of the chain still gets a turn. Honouring it exactly meant a
            # topic pinned to a model that ran out of daily quota could not be
            # written at all: the chain was one link long, that link was
            # skipped, and every attempt failed with "every LLM link was
            # skipped, none tried: gemini-3.8-flash". The pin could not be
            # lifted from the UI without knowing this is what had happened.
            #
            # What it still guards against is the original problem: falling
            # through silently because the preferred model was merely busy. So
            # the others are used only when the pinned link cannot answer at
            # all -- unless `walk` says otherwise, which is how a caller that
            # is already asking every chain link in turn (a wave race) asks
            # each one exactly once instead of every call re-walking the
            # whole chain and replicating every other call's work.
            if self._can_answer(preferred):
                chain = [preferred]
            elif walk:
                name = getattr(preferred, "model_name", None) or type(preferred).__name__
                logger.warning(
                    f"topic pinned {name}, but it is unavailable; using the rest "
                    f"of the chain so the topic can still be written")
                chain = [c for c in chain if c is not preferred]
            else:
                chain = [preferred]
        if not chain:
            # Not a blip: with no link configured, no number of retries helps.
            raise PermanentStageError(
                "LLM chain is empty: no clients configured",
                advice="set GROQ_API_KEY, GEMINI_API_KEY, or start Ollama")
        last_error: Exception | None = None
        # What happened to each link, so a chain that comes back empty can say
        # which links it went through and why. It used to report a bare
        # "LLM chain failed", which named nothing -- that is the message 109
        # scripts failed with, and it is what made this hard to diagnose.
        skipped: list[str] = []
        tried: list[str] = []
        for client in chain:
            name = getattr(client, "model_name", None) or type(client).__name__
            if self._known_unhealthy(name):
                logger.info(f"{name} is failing repeatedly, skipping to next link")
                skipped.append(f"{name} (failing repeatedly)")
                continue
            if not self._is_enabled(client):
                logger.info(f"{name} disabled for today, skipping to next link")
                skipped.append(f"{name} (disabled: quota or billing)")
                continue
            tried.append(name)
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
                self._note_failure(name)
                continue
            except Exception as e:
                last_error = e
                msg = str(e).lower()
                if any(s in msg for s in self._disable_signals(client)):
                    self._disable(client, str(e))
                else:
                    logger.warning(f"{name} failed: {e}, trying next link")
                    self._note_failure(name)
                continue
            self._mark_healthy(name)
            self._record(client, resp.tokens_used)
            return resp
        if last_error is not None:
            # At least one link was tried and said no. Say which ones were
            # tried and which were passed over, so the message is the whole
            # picture rather than only the last thing that happened to it.
            detail = f"Tried {', '.join(tried)}; last error: {last_error}"
            if skipped:
                detail += f". Not tried: {', '.join(skipped)}"
            raise StageError(detail, transient=True,
                             advice="every link in the chain was tried in order")
        # Every link was skipped, so nothing was even attempted.
        raise StageError(
            "Every LLM link was skipped, none tried: " + ", ".join(skipped),
            transient=True,
            advice="these clear within five minutes; if it persists a link is "
                   "genuinely unavailable")

    def _note_failure(self, name: str) -> None:
        """Count a failure, with the time it happened, and remember it past a restart.

        The timestamp is what lets the skip expire: a count on its own can never
        be cleared, because clearing it needs a success from a link that is
        being skipped.
        """
        count, _ = self._unhealthy.get(name, (0, 0.0))
        self._unhealthy[name] = (count + 1, time.time())
        if count + 1 >= 2:
            # Two timeouts in a row means the link is down, not busy. Remember
            # it past a restart so a new process does not pay the same dead time
            # again. The in-memory skip is much shorter, because it has a way
            # out: the cooldown in _known_unhealthy.
            self._remembered[name] = time.time() + self.unhealthy_ttl
            self._save_health(name, self._remembered[name])