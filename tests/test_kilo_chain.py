"""Kilo Gateway adapter + chain order. All HTTP is mocked; no network used."""
import asyncio
import sys

import httpx

sys.path.insert(0, "H:/AI REEL")

from src.llm.client import KiloClient, LLMManager, LLMResponse

failures = []


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        failures.append(name)


def make_client(payload=None, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions"), request.url.path
        assert request.headers.get("authorization") == "Bearer test-key"
        body = __import__("json").loads(request.content.decode())
        assert body["model"] == "free-model"
        assert body["messages"][-1] == {"role": "user", "content": "hi"}
        if isinstance(payload, Exception):
            raise payload
        return httpx.Response(status, json=payload)
    return handler


def run(coro):
    return asyncio.run(coro)


class FakeQuota:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.recorded = []
        self.disabled = []

    def is_gemini_enabled(self):
        return self.enabled

    def record_gemini_use(self, tokens=0):
        self.recorded.append(tokens)

    def disable_gemini_today(self, reason):
        self.disabled.append(reason)
        self.enabled = False


class Boom:
    metered = None

    def __init__(self):
        self.calls = 0

    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        raise RuntimeError("primary exploded")


class FakeGemini:
    metered = "gemini"

    def __init__(self):
        self.calls = 0

    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        return LLMResponse(content="gemini-ok", model="g",
                           tokens_used=11, latency_ms=1)


class FakeOllama:
    metered = None

    def __init__(self):
        self.calls = 0

    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        return LLMResponse(content="ollama-ok", model="o",
                           tokens_used=0, latency_ms=1)


import src.llm.client as client_mod
from unittest.mock import patch

orig = httpx.AsyncClient

# 1. Kilo parses a gateway response.
transport = httpx.MockTransport(make_client({
    "choices": [{"message": {"content": "kilo-ok"}}],
    "usage": {"total_tokens": 42}}))
orig = httpx.AsyncClient
kilo = KiloClient(api_key="test-key", model="free-model")
with patch.object(
        httpx, "AsyncClient",
        lambda **kw: orig(transport=transport)):
    resp = run(kilo.complete("hi", system="sys"))
check("kilo parses response", resp.content == "kilo-ok" and resp.tokens_used == 42)

# 2. Kilo HTTP error surfaces (chain moves on).
transport = httpx.MockTransport(make_client({"error": "nope"}, status=401))
with patch.object(
        httpx, "AsyncClient",
        lambda **kw: orig(transport=transport)):
    try:
        run(kilo.complete("hi"))
        check("kilo 401 raises", False)
    except RuntimeError as e:
        check("kilo 401 raises", "401" in str(e))

# 3. Unconfigured Kilo refuses immediately.
kilo_bare = KiloClient(api_key="", model="")
try:
    run(kilo_bare.complete("hi"))
    check("unconfigured kilo refuses", False)
except RuntimeError:
    check("unconfigured kilo refuses", True)

# 4. Chain order: kilo first, gemini untouched on kilo success.
kilo_ok, gem, oll = Boom(), FakeGemini(), FakeOllama()


class KiloOk:
    metered = None

    async def complete(self, prompt, system="", **kw):
        return LLMResponse(content="kilo-ok", model="k",
                           tokens_used=0, latency_ms=1)


m = LLMManager(KiloOk(), gem, oll, quota_store=FakeQuota())
check("kilo first", run(m.complete("hi")).content == "kilo-ok" and gem.calls == 0)

# 5. Kilo failure falls through to gemini (and records quota).
q = FakeQuota()
m = LLMManager(Boom(), FakeGemini(), FakeOllama(), quota_store=q)
gem2 = m.fallback
check("kilo fail -> gemini",
      run(m.complete("hi")).content == "gemini-ok" and gem2.calls == 1
      and q.recorded == [11])

# 6. Gemini disabled by quota: skipped straight to ollama.
q = FakeQuota(enabled=False)
m = LLMManager(Boom(), FakeGemini(), FakeOllama(), quota_store=q)
gem3, oll3 = m.fallback, m.tertiary
check("quota skip -> ollama",
      run(m.complete("hi")).content == "ollama-ok"
      and gem3.calls == 0 and oll3.calls == 1)

# 7. Gemini 429 disables for the day, then ollama answers.


class QuotaGemini(FakeGemini):
    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        raise RuntimeError("429 quota exceeded for today")


q = FakeQuota()
m = LLMManager(QuotaGemini(), FakeOllama(), quota_store=q)
check("429 disables + falls through",
      run(m.complete("hi")).content == "ollama-ok"
      and len(q.disabled) == 1 and not q.enabled)

# 8. Total failure raises instead of returning None.
m = LLMManager(Boom(), Boom())
try:
    run(m.complete("hi"))
    check("total failure raises", False)
except RuntimeError:
    check("total failure raises", True)

# 9. Kilo 401 disables kilo for the day, chain falls through to gemini.


class AuthDeadKilo:
    metered = "kilo"
    DISABLE_SIGNALS = KiloClient.DISABLE_SIGNALS

    def __init__(self):
        self.calls = 0

    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        raise RuntimeError("Kilo API error 401: invalid api key")


q = FakeQuota()
q.kilo_enabled = True
q.kilo_recorded = []
q.kilo_disabled = []
q.is_kilo_enabled = lambda: q.kilo_enabled
q.record_kilo_use = lambda tokens=0: q.kilo_recorded.append(tokens)
q.disable_kilo_today = lambda reason: (q.kilo_disabled.append(reason),
                                       setattr(q, "kilo_enabled", False))
gem4 = FakeGemini()
m = LLMManager(AuthDeadKilo(), gem4, FakeOllama(), quota_store=q)
check("kilo 401 disables kilo, gemini answers",
      run(m.complete("hi")).content == "gemini-ok"
      and len(q.kilo_disabled) == 1 and not q.kilo_enabled)

# 10. Disabled kilo is skipped without a call; usage recorded on success.
q2 = FakeQuota()
q2.kilo_enabled = False
q2.is_kilo_enabled = lambda: q2.kilo_enabled
kilo_skipped = AuthDeadKilo()
m = LLMManager(kilo_skipped, FakeGemini(), FakeOllama(), quota_store=q2)
run(m.complete("hi"))
check("disabled kilo skipped", kilo_skipped.calls == 0)

# 11. Kilo transient error (500) does NOT disable, just falls through.
q3 = FakeQuota()
q3.kilo_enabled = True
q3.kilo_disabled = []
q3.is_kilo_enabled = lambda: q3.kilo_enabled
q3.disable_kilo_today = lambda reason: q3.kilo_disabled.append(reason)


class FlakyKilo(AuthDeadKilo):
    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        raise RuntimeError("Kilo API transport error: timeout")


m = LLMManager(FlakyKilo(), FakeGemini(), FakeOllama(), quota_store=q3)
check("transient kilo error falls through only",
      run(m.complete("hi")).content == "gemini-ok" and q3.kilo_disabled == [])

# 12. Kilo success records usage.


class KiloOkCounted:
    metered = "kilo"

    async def complete(self, prompt, system="", **kw):
        return LLMResponse(content="kilo-ok", model="k",
                           tokens_used=7, latency_ms=1)


q4 = FakeQuota()
q4.kilo_recorded = []
q4.record_kilo_use = lambda tokens=0: q4.kilo_recorded.append(tokens)
m = LLMManager(KiloOkCounted(), FakeGemini(), quota_store=q4)
check("kilo success recorded",
      run(m.complete("hi")).content == "kilo-ok" and q4.kilo_recorded == [7])

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL KILO/CHAIN CHECKS PASSED")
