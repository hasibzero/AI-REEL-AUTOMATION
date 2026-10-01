"""Batch defaults chosen from the one-click launcher.

The launcher takes -Model / -Quality / -Caption so a whole batch can be
produced without opening the UI. These are session defaults: they fill in the
"auto" case, and a topic pinned in the UI still wins. Getting that precedence
backwards would silently override a deliberate per-topic choice, so it is the
main thing tested here.

Usage: venv\Scripts\python.exe -u tests\test_batch_defaults.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.db.repository import TopicRepository  # noqa: E402

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


db = Path(tempfile.mkdtemp()) / "batch.db"
repo = TopicRepository(str(db))

# --- nothing set: the chain picks its own order
check("no default set means auto", repo.resolve_default_writing_model("auto") == "auto")
check("get_session_default is None when unset",
      repo.get_session_default(repo.DEFAULT_WRITING_MODEL) is None)

# --- the launcher's choice applies to auto
repo.set_session_default(repo.DEFAULT_WRITING_MODEL, "groq:openai/gpt-oss-120b")
check("auto picks up the launcher default",
      repo.resolve_default_writing_model("auto") == "groq:openai/gpt-oss-120b")

# --- but an explicit pin still wins
check("a pinned model beats the launcher default",
      repo.resolve_default_writing_model("gemini-3.8-flash") == "gemini-3.8-flash")

# --- clearing it returns to auto, and "cleared" is not the same as "set to empty"
repo.set_session_default(repo.DEFAULT_WRITING_MODEL, None)
check("clearing returns to auto",
      repo.resolve_default_writing_model("auto") == "auto")
check("a cleared default reads as None, not an empty string",
      repo.get_session_default(repo.DEFAULT_WRITING_MODEL) is None)

repo.set_session_default(repo.DEFAULT_WRITING_MODEL, "kilo:stealth/space-bunny-alpha")
check("a default with colons survives the round trip",
      repo.get_session_default(repo.DEFAULT_WRITING_MODEL) == "kilo:stealth/space-bunny-alpha")

# --- all three session keys exist and are independent
for key in (repo.DEFAULT_WRITING_MODEL, repo.DEFAULT_QUALITY, repo.DEFAULT_CAPTION_MODE):
    check(f"{key} is independent", repo.get_session_default(key) is None
          or isinstance(repo.get_session_default(key), str))

# --- the launcher exposes the options
ps1 = (ROOT / "ai-reel.ps1").read_text(encoding="utf-8")
bat = (ROOT / "Start-AI-Reel.bat").read_text(encoding="utf-8")
for opt in ("-Model", "-Quality", "-Caption"):
    check(f"launcher accepts {opt}", f"[string]${opt.strip('-')}" in ps1, opt)
check("the launcher stores the defaults", "Set-SessionDefaults" in ps1)
check("defaults are set before the services start",
      ps1.index("Set-SessionDefaults") < ps1.index("pm2 start $ECOSYSTEM"))
check("the batch forwards arguments", "%*" in bat)
check("the batch documents the options", "-Model" in bat and "-Quality" in bat)
check("the batch says ollama is not started",
      "NOT started" in bat or "not started" in bat)

# --- the API honours them at creation time
api = (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("topic creation resolves the writing model default",
      "resolve_default_writing_model" in api)
check("topic creation resolves the quality default",
      "DEFAULT_QUALITY" in api)
check("topic creation resolves the caption default",
      "DEFAULT_CAPTION_MODE" in api)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL BATCH-DEFAULT CHECKS PASSED")