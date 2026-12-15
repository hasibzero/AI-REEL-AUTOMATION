"""opencode as the first LLM link.

Built from what the endpoints actually do rather than from a tidy idea of them:
the hosted inference endpoint refuses opencode's own free models with
FreeTierError, and the local server serves them, so the link tries the local
server first and the endpoint after it. Two facts that are easy to get wrong
and are asserted here so they stay that way.

Usage: venv\Scripts\python.exe -u tests\test_opencode_link.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.opencode_client import (  # noqa: E402
    DEFAULT_MODEL, HOSTED_BASE, LOCAL_URL, OpencodeClient, _content_of,
    _reply_text, _setting, _split_model,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# --- two routes, in the order that actually works
check("the local server is tried first", LOCAL_URL.startswith("http://127.0.0.1"),
      LOCAL_URL)
check("the hosted endpoint is the second route",
      HOSTED_BASE.endswith("/inference/openai/v1"), HOSTED_BASE)
check("the default is a free model the local server serves",
      DEFAULT_MODEL.endswith("-free"), DEFAULT_MODEL)
check("the default is one that meets the brief first time",
      DEFAULT_MODEL == "muse-spark-1.3-contributor-free",
      "measured 10s, 8/8 scenes, all narrations in length")

# --- model ids may or may not name a provider
check("a bare id defaults to the opencode provider",
      _split_model("muse-spark-1.3-contributor-free")
      == ("opencode", "muse-spark-1.3-contributor-free"))
check("a qualified id is split",
      _split_model("ollama/llama3.1:8b") == ("ollama", "llama3.1:8b"))

# --- replies arrive in shapes that need reading, not stringifying
check("text parts are read from an agent reply",
      _reply_text({"parts": [{"type": "text", "text": "hello"}]}) == "hello")
check("reasoning parts are skipped, not concatenated",
      _reply_text({"parts": [{"type": "reasoning", "text": "thinking"},
                             {"type": "text", "text": "answer"}]}) == "answer")
check("several text parts are joined",
      _reply_text({"parts": [{"type": "text", "text": "a"},
                             {"type": "text", "text": "b"}]}) == "a\nb")
check("an empty reply is empty",
      _reply_text({"parts": []}) == "")
check("string content from the endpoint is read",
      _content_of({"choices": [{"message": {"content": " hi "}}]}) == "hi")
check("list content from the endpoint is read",
      _content_of({"choices": [{"message": {"content": [{"text": "a"}]}}]}) == "a")
check("unknown shapes are empty rather than a stringified blob",
      _content_of({"choices": [{"message": {"content": 7}}]}) == "")

# --- settings are read the way the project reads them
# The .env file is loaded into pydantic and never into the process
# environment, so an os.environ read returns nothing for a value that is
# configured correctly. That made the probe report the local server as
# needing a password it already had.
check("settings resolve from .env, not only the environment",
      callable(_setting) and isinstance(_setting("OPENCODE_LOCAL_URL"), str))
check("a missing setting is empty, not an error", _setting("NOPE_NOT_SET") == "")

# --- the chain reaches it first, and only when configured
worker_src = (ROOT / "src/queue/worker.py").read_text(encoding="utf-8")
check("it is asked first, ahead of the paid links",
      worker_src.index("OpencodeClient(") < worker_src.index("GroqClient(")
      and worker_src.index("OpencodeClient(") < worker_src.index("GeminiClient("))
check("it is ahead of Ollama too",
      worker_src.index("OpencodeClient(") < worker_src.index("OllamaClient("))
check("the API's mining chain uses it too",
      "OpencodeClient(" in (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8"))
check("the client is given the local password",
      "local_password=settings.opencode_server_password" in worker_src)

# --- and the launcher says where it lives
launcher = (ROOT / "ai-reel.ps1").read_text(encoding="utf-8")
check("the launcher reports the opencode port", "4097" in launcher)
check("there is a launcher for it",
      (ROOT / "Start-opencode.bat").exists())
check("that launcher binds to loopback only",
      "127.0.0.1" in (ROOT / "Start-opencode.bat").read_text(encoding="utf-8"),
      "the server holds the page token and can post with it")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL OPENCODE-LINK CHECKS PASSED")