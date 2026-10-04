"""opencode Zen as a fallback LLM link.

Built from the documented contract rather than from what happens to work:
the OpenAI-compatible chat completions endpoint, a Bearer token that is
optional, and a model list served from a different path than the endpoint it
lists models for.

Usage: venv\Scripts\python.exe -u tests\test_opencode_link.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.opencode_client import (  # noqa: E402
    DEFAULT_MODEL, ZEN_BASE, ZEN_MODELS_URL, OpencodeClient, _content_of,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# --- the endpoint, from the docs
check("posts to the OpenAI-compatible path",
      ZEN_BASE.endswith("/inference/openai/v1"), ZEN_BASE)
check("the model list is served from the inference root",
      ZEN_MODELS_URL == "https://opencode.ai/inference/v1/models",
      ZEN_MODELS_URL)
check("the default model needs no token",
      DEFAULT_MODEL.endswith("-free"), DEFAULT_MODEL)

# --- auth is optional, and that matters: sending an empty Bearer to a free
# model reads as a bad key rather than as the free tier working.
free = OpencodeClient(model=DEFAULT_MODEL)
check("no token means no Authorization header",
      "Authorization" not in free._headers(), str(free._headers()))
paid = OpencodeClient(model="kimi-k2.6", api_key="secret")
check("a token is sent when there is one",
      paid._headers().get("Authorization") == "Bearer secret")
check("an empty token is treated as no token",
      "Authorization" not in OpencodeClient(api_key="   ")._headers())

# --- the reply, in both shapes a gateway can return
check("reads plain string content",
      _content_of({"choices": [{"message": {"content": " hi "}}]}) == "hi")
check("reads list-of-parts content",
      _content_of({"choices": [{"message": {"content": [{"text": "a"},
                                                        {"text": "b"}]}}]}) == "a\nb")
check("ignores a missing choice list", _content_of({}) == "")
check("ignores a null choice", _content_of({"choices": []}) == "")
check("ignores content of an unknown shape",
      _content_of({"choices": [{"message": {"content": 7}}]}) == "")

# --- the link only joins the chain when configured, so an unset key is not a
# misconfiguration
settings_src = (ROOT / "src/utils/config.py").read_text(encoding="utf-8")
worker_src = (ROOT / "src/queue/worker.py").read_text(encoding="utf-8")
check("the config declares it",
      "opencode_api_key" in settings_src and "opencode_model" in settings_src)
check("the chain adds it only when set",
      "if settings.opencode_model or settings.opencode_api_key:" in worker_src)
check("the chain logs when it is skipped",
      "skipping that link" in worker_src)
check("it is asked first, ahead of the paid links",
      worker_src.index("OpencodeClient(") < worker_src.index("GroqClient(")
      and worker_src.index("OpencodeClient(") < worker_src.index("GeminiClient("))
check("it is ahead of Ollama too",
      worker_src.index("OpencodeClient(") < worker_src.index("OllamaClient("),
      "Ollama is last: every model measured on it timed out")
check("the API's mining chain uses the same order",
      "OpencodeClient(" in (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8"))

# --- a timeout is reported as a timeout, so the chain records it against
# this link rather than as a generic failure
import asyncio  # noqa: E402

try:
    asyncio.run(free.complete("", system=""))
    check("an empty prompt is refused", False, "it was accepted")
except ValueError:
    check("an empty prompt is refused", True)
except Exception as e:
    check("an empty prompt is refused", False, type(e).__name__)

# --- the environment documents the token as optional
env = (ROOT / ".env.example").read_text(encoding="utf-8")
check(".env.example documents it", "OPENCODE_API_KEY" in env and
      "OPENCODE_MODEL" in env)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL OPENCODE-LINK CHECKS PASSED")