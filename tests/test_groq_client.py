import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import src.llm.client as client_mod
from src.llm.client import GroqClient, LLMManager

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


class Boom:
    """Test double: `explode=False` makes it answer instead of raising."""

    def __init__(self, name, explode=True):
        self.model_name = name
        self.explode = explode
        self.calls = 0

    async def complete(self, *a, **kw):
        self.calls += 1
        if self.explode:
            raise RuntimeError(f"{self.model_name} exploded")
        return client_mod.LLMResponse(content="from " + self.model_name,
                                     model=self.model_name, tokens_used=3,
                                     latency_ms=1)


# --- configuration
g = GroqClient("key", model="qwen/qwen3.8-27b,openai/gpt-oss-120b")
check("parses model list", g.models == ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"], g.models)
check("namespaced model name", g.model_name == "groq:qwen/qwen3.8-27b", g.model_name)
# The docs URL people copy omits /v1, so the client fills it in.
check("default base url", g.base_url == "https://api.groq.com/openai/v1", g.base_url)

# --- rollover: first model rate limited, second answers
calls = []


def fake_post(url, headers=None, json=None, timeout=None):
    calls.append(json["model"])
    if json["model"] == "qwen/qwen3.8-27b":

        class R:
            status_code = 429
            text = '{"error":{"message":"rate limit exceeded"}}'

            def json(self):
                return {}
        raise client_mod.RuntimeError(f"Groq API error 429: {R.text}") if False else _rate_limited()
    return _ok(json["model"])


def _rate_limited():
    return RuntimeError("Groq API error 429: rate limit exceeded")


class _Resp:
    def __init__(self, payload, status=200, text=""):
        self._payload = payload
        self.status_code = status
        self.text = text

    def json(self):
        return self._payload


def _ok(model):
    return _Resp({
        "choices": [{"message": {"content": f"answer from {model}"}}],
        "usage": {"total_tokens": 42},
    })


def post_ok_first(url, headers=None, json=None, timeout=None):
    calls.append(json["model"])
    return _ok(json["model"])


client_mod.httpx.post = post_ok_first
resp = asyncio.run(g.complete("hi", system="s"))
check("calls the first model", calls == ["qwen/qwen3.8-27b"], calls)
check("returns its answer", resp.content == "answer from qwen/qwen3.8-27b", resp.content)
check("reports usage", resp.tokens_used == 42)

# --- a failing model rolls over to the next one
calls.clear()


def post_first_fails(url, headers=None, json=None, timeout=None):
    calls.append(json["model"])
    if len(calls) == 1:
        raise RuntimeError("Groq API error 503: model is overloaded")
    return _ok(json["model"])


client_mod.httpx.post = post_first_fails
resp = asyncio.run(g.complete("hi"))
check("rolls over to the next model", calls == ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"], calls)
check("second model's answer used", "gpt-oss-120b" in resp.content, resp.content)

# --- a rate limit stops the walk: another model on the same key is throttled too
calls.clear()


def post_always_429(url, headers=None, json=None, timeout=None):
    calls.append(json["model"])
    raise RuntimeError("Groq API error 429: rate limit exceeded")


client_mod.httpx.post = post_always_429
try:
    asyncio.run(g.complete("hi"))
    check("raises when every model is throttled", False)
except RuntimeError as e:
    check("raises when every model is throttled", "429" in str(e), str(e)[:60])
check("does not walk the list after a 429", calls == ["qwen/qwen3.8-27b"], calls)

# --- a 200 with no choices is a failure, not a silent success
def post_no_choices(url, headers=None, json=None, timeout=None):
    return _Resp({"error": "nope"})


client_mod.httpx.post = post_no_choices
try:
    asyncio.run(g.complete("hi"))
    check("rejects an empty choices payload", False)
except RuntimeError as e:
    check("rejects an empty choices payload", "no choices" in str(e) or "choices" in str(e),
          str(e)[:60])

# --- the manager skips a Groq link that keeps failing, and keeps the rest
client_mod.httpx.post = post_always_429
attempts = []


def counting_429(url, headers=None, json=None, timeout=None):
    attempts.append(json["model"])
    raise RuntimeError("Groq API error 429: rate limit exceeded")


client_mod.httpx.post = counting_429
groq = GroqClient("key", model="m1,m2")
local = Boom("ollama", explode=False)
manager = LLMManager(primary=groq, fallback=local, quota_store=None)
manager._is_enabled = lambda c: True
answers = []
for _ in range(3):
    try:
        answers.append(asyncio.run(manager.complete("hi")).content)
    except Exception as e:
        answers.append(f"error: {type(e).__name__}")
check("falls through to the next link", answers[0] == "from ollama", answers[0])
check("all three calls succeed via the fallback", all(a == "from ollama" for a in answers), answers)
# Two failures trip the breaker, so the third call must not reach Groq at all.
check("breaker stops calling the broken link after two failures",
      len(attempts) == 2, f"{len(attempts)} attempts over 3 calls")

# --- four links are supported
links = [Boom("a"), Boom("b"), Boom("c"), Boom("d")]
manager = LLMManager(primary=None, fallback=None, links=links)
check("chain holds four links", len(manager._chain()) == 4, len(manager._chain()))
check("primary/tertiary slots still readable",
      manager.primary is links[0] and manager.tertiary is links[2])

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL GROQ CHECKS PASSED")
