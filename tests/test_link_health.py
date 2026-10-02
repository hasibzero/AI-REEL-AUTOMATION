"""A slow link must not cost every topic the same time twice.

The Kilo gateway's free 550B model was timing out at 90s. With one call per
script and the gateway first in the chain, each topic paid 180s of dead time
before reaching a link that answers in 5s. The fix has three parts and each
one is asserted here: the call timeout is short, a link that times out twice
is skipped afterwards, and that is remembered across a restart.

Usage: venv\Scripts\python.exe -u tests\test_link_health.py
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.client import KiloClient, LLMManager, LLMResponse

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


class Store:
    """Just enough of the repository to stand in for settings storage."""

    def __init__(self):
        self.data = {}

    def get_setting(self, key, default=None):
        return self.data.get(key, default)

    def set_setting(self, key, value):
        self.data[key] = str(value)


class Hanging:
    def __init__(self, name, hang=True):
        self.model_name = name
        self.models = [name]
        self.hang = hang
        self.calls = 0

    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        if self.hang:
            await asyncio.sleep(30)  # longer than any timeout in the test
        return LLMResponse(content=f"from {self.model_name}", model=self.model_name,
                           tokens_used=1, latency_ms=1)


class Fast(Hanging):
    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        return LLMResponse(content=f"from {self.model_name}", model=self.model_name,
                           tokens_used=1, latency_ms=1)


# --- a link that hangs is cut off, and the chain moves on
slow = Hanging("kilo:slow")
quick = Fast("groq:fast")
manager = LLMManager(primary=None, fallback=None, links=[slow, quick],
                     call_timeout=0.4)
started = time.time()
answer = asyncio.run(manager.complete("hi"))
elapsed = time.time() - started
check("the slow link is cut off", elapsed < 2.0, f"{elapsed:.1f}s")
check("the chain still answers", "from groq:fast" in answer.content, answer.content)
check("both links were tried", slow.calls == 1 and quick.calls == 1)

# --- the second failure puts the link out of circulation
asyncio.run(manager.complete("hi"))
check("the link was tried twice, then skipped", slow.calls == 2,
      f"{slow.calls} call(s) over two more requests")
asyncio.run(manager.complete("hi"))
asyncio.run(manager.complete("hi"))
check("and it stays skipped", slow.calls == 2, f"{slow.calls} call(s) over four")

# --- and that survives a restart, so a new worker does not re-pay
store = Store()
slow2 = Hanging("kilo:slow")
quick2 = Fast("groq:fast")
restarted = LLMManager(primary=None, fallback=None, links=[slow2, quick2],
                      call_timeout=0.4, quota_store=store)
# Seed the store the way a previous process would have left it.
for mgr, link in ((manager, "kilo:slow"),):
    mgr._note_failure(link)
    store.set_setting(mgr._health_key(), json.dumps(mgr._remembered))

fresh = LLMManager(primary=None, fallback=None, links=[slow2, quick2],
                   call_timeout=0.4, quota_store=store)
asyncio.run(fresh.complete("hi"))
check("a fresh manager skips a link remembered as bad", slow2.calls == 0,
      f"{slow2.calls} call(s)")
check("and still answers from the good link", quick2.calls == 1)

# --- a link that recovers is put back in circulation
slow3 = Hanging("kilo:slow")
quick3 = Fast("groq:fast")
forgiving = LLMManager(primary=None, fallback=None, links=[slow3, quick3],
                       call_timeout=0.4, quota_store=Store())
forgiving._note_failure("kilo:slow")
forgiving._note_failure("kilo:slow")
asyncio.run(forgiving.complete("hi"))
check("a skipped link is not retried mid-session", slow3.calls == 0,
      f"{slow3.calls} call(s)")

slow3.hang = False
forgiving._unhealthy.clear()
forgiving._remembered.clear()
asyncio.run(forgiving.complete("hi"))
check("it comes back once it is healthy again", slow3.calls == 1,
      f"{slow3.calls} call(s)")
check("health is cleared for it", forgiving._known_unhealthy("kilo:slow") is False)

# --- the worker's default timeout is short enough to matter
short = LLMManager(primary=None, fallback=None, links=[])
check("default per-call timeout is 90s, not minutes", short.call_timeout == 90.0,
      str(short.call_timeout))
# Two minutes, and it expires on its own. This used to be half an hour with no
# way out: a link over the failure threshold was skipped, and the only thing
# that could clear the count was a success from a link being skipped. So a
# gateway that blipped once stayed dead for the process's lifetime -- and
# because the count is persisted, across restarts too. Groq answered in 1.4s
# from a fresh process while the live worker skipped it, all four links went at
# once, and 109 scripts failed in a row.
check("a failing link is skipped for minutes, not half an hour",
      short.unhealthy_ttl == 120.0, str(short.unhealthy_ttl))
check("the in-memory cooldown matches, so neither dominates",
      short._cooldown_s == short.unhealthy_ttl,
      f"{short._cooldown_s} vs {short.unhealthy_ttl}")

# The deadline is the whole point: a link that has been quiet long enough is
# tried again, because the alternative is never trying it again.
breaker = LLMManager(primary=None, fallback=None,
                     unhealthy_ttl=0.2, cooldown_s=0.2)
link = "groq:test"
breaker._note_failure(link)
breaker._note_failure(link)
check("two failures skip the link", breaker._known_unhealthy(link))
time.sleep(0.3)
check("the skip expires and the link is tried again",
      not breaker._known_unhealthy(link))
breaker._mark_healthy(link)
check("a success clears it immediately", not breaker._known_unhealthy(link))

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL LINK-HEALTH CHECKS PASSED")
