"""Model routing: a pinned model goes first, and the chain still backstops it.

Usage: venv\Scripts\python.exe -u tests\test_model_routing.py
"""
import asyncio
import json
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import src.llm.client as client_mod
from src.llm.client import (
    GroqClient, KiloClient, LLMManager, LLMResponse, OllamaClient,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


class Fake:
    def __init__(self, name, answer=None, explode=False):
        self.model_name = name
        self.models = [name]
        self.answer = answer or f"from {name}"
        self.explode = explode
        self.calls = 0

    async def complete(self, prompt, system="", **kw):
        self.calls += 1
        if self.explode:
            raise RuntimeError(f"{self.model_name} down")
        return LLMResponse(content=self.answer, model=self.model_name,
                           tokens_used=1, latency_ms=1)


def stub(client, answer, explode=False):
    """Give a real client a fake complete() and count its calls."""
    state = {"calls": 0}

    async def fake(prompt, system="", **kw):
        state["calls"] += 1
        if explode:
            raise RuntimeError(f"{client.model_name} down")
        return LLMResponse(content=answer, model=client.model_name,
                           tokens_used=1, latency_ms=1)

    client.complete = fake
    return state


kilo = KiloClient("k", model="kilo-a:free,kilo-b:free")
gemini = KiloClient("g", model="gemini-1")
groq = GroqClient("gr", model="qwen/qwen3.8-27b,openai/gpt-oss-120b")
local = OllamaClient("http://127.0.0.1:11434", model="llama3.1:8b")
manager = LLMManager(primary=None, fallback=None,
                     links=[kilo, gemini, groq, local])

kilo_s = stub(kilo, "from kilo")
gemini_s = stub(gemini, "from gemini")
groq_s = stub(groq, "from groq")
local_s = stub(local, "from ollama")


def run(model=None):
    return asyncio.run(manager.complete("hi", model=model)).content


# --- auto follows the chain order
check("auto uses the first link", run() == "from kilo")
check("auto does not skip ahead", kilo_s["calls"] == 1 and gemini_s["calls"] == 0)

# --- a pinned model wins
check("pinned model id wins", run("qwen/qwen3.8-27b") == "from groq", groq_s["calls"])
check("pinned namespaced name wins", run("gemini-1") == "from gemini")
check("pinned link name wins", run("ollama") == "from ollama", local_s["calls"])
check("chain order is bypassed when pinned", kilo_s["calls"] == 1, kilo_s["calls"])
check("a second model on the same link resolves",
      run("openai/gpt-oss-120b") == "from groq")
check("a model on a later link resolves",
      run("gemini-1") == "from gemini", gemini_s["calls"])

# --- unknown values fall back to auto rather than failing
check("unknown model falls back to auto", run("not-a-model") == "from kilo")
check("empty model means auto", run("") == "from kilo")

# --- a pinned model is honoured exactly: no silent fall-through to the
# weakest link, which would fail validation anyway after minutes of local work
kilo_s["calls"] = 0
groq_s["calls"] = 0
local_s["calls"] = 0
try:
    run("qwen/qwen3.8-27b")
    check("a pinned model does not fall through", True)
except Exception:
    check("a pinned model does not fall through", False,
          "fell through to another link")
check("other links untouched when pinned",
      kilo_s["calls"] == 0 and local_s["calls"] == 0,
      f"kilo={kilo_s['calls']} ollama={local_s['calls']}")

# --- but a pinned model that is merely broken still raises
broken = KiloClient("b", model="broken")
stub(broken, "never", explode=True)
solo = LLMManager(primary=None, fallback=None, links=[broken])
try:
    asyncio.run(solo.complete("hi", model="broken"))
    check("a broken pinned model raises", False, "returned a result")
except RuntimeError:
    check("a broken pinned model raises", True)

# --- the published list covers every model the chain can serve
published = manager.describe_links()
check("one entry per link", len(published) == 4, len(published))
check("models are flattened for the picker",
      published[2]["models"] == ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"],
      published[2])
check("kinds are readable",
      {p["kind"] for p in published} == {"kilo", "groq", "ollama"},
      [p["kind"] for p in published])

# --- the fallback picture prompt is built from the line, not a fixed sentence
from src.queue.worker import _anchored_visual

a = _anchored_visual("Octopuses have three hearts that pump blue blood.")
b = _anchored_visual("A ledger of unpaid invoices creaks in a quiet room.")
check("fallback differs per scene", a != b)
check("fallback is not the old canned sentence",
      "illustrating this spoken line" not in a, a[:70])
check("fallback carries the line's subject", "heart" in a.lower(), a[:90])
check("fallback carries the other line's subject", "ledger" in b.lower() or "invoice" in b.lower(),
      b[:90])

# --- the model choice survives a topic round trip
from src.db.repository import TopicRepository

tmp = Path(tempfile.mkdtemp()) / "routing.db"
repo = TopicRepository(str(tmp))
tid = repo.create_topic("science", "routing probe", ["tiktok"],
                        script_model_choice="groq:qwen/qwen3.8-27b",
                        prompt_model="openai/gpt-oss-120b")
topic = repo.get_topic(tid)
check("script choice stored", topic.script_model_choice == "groq:qwen/qwen3.8-27b",
      topic.script_model_choice)
check("prompt choice stored", topic.prompt_model == "openai/gpt-oss-120b",
      topic.prompt_model)
repo.update_topic_settings(tid, None, None, None, None, "auto", "auto")
topic = repo.get_topic(tid)
check("choices can be reset to auto",
      topic.script_model_choice == "auto" and topic.prompt_model == "auto")
shutil.rmtree(tmp.parent, ignore_errors=True)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL MODEL-ROUTING CHECKS PASSED")
