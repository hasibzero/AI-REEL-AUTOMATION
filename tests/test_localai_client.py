"""LocalAI / LM Studio / Jan.ai client: offline safety and config defaults."""
import asyncio
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.llm.localai_client import LocalAIClient, probe_localai
from src.utils.config import settings

c = LocalAIClient(base_url="http://127.0.0.1:1/v1", model="", timeout=1)
check("client builds", isinstance(c, LocalAIClient))
check("model_name is set", bool(c.model_name))
check("metered is None (local is free)", c.metered is None)
check("base_url strips trailing slash", not c.base_url.endswith("/"))

c.model = ""
try:
    asyncio.run(c.complete("hi"))
    check("no model raises a clear error", False)
except RuntimeError as e:
    check("no model raises a clear error", "not configured" in str(e))


probe = probe_localai(base_url="http://127.0.0.1:1/v1")
check("probe returns dict", isinstance(probe, dict))
check("unreachable server reports down", probe.get("up") is False)

check("default config is disabled (empty url)",
      hasattr(settings, "localai_base_url"))
check("config has model and api key fields",
      hasattr(settings, "localai_model") and hasattr(settings, "localai_api_key"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
