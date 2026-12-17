"""KoboldCPP client: offline safety and config defaults."""
import asyncio
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.llm.koboldcpp_client import KoboldCppClient, probe_koboldcpp
from src.utils.config import settings

c = KoboldCppClient(base_url="http://127.0.0.1:1/v1", model="", timeout=1)
check("client builds", isinstance(c, KoboldCppClient))
check("metered is None", c.metered is None)

c.model = ""
try:
    asyncio.run(c.complete("hi"))
    check("no model raises a clear error", False)
except RuntimeError as e:
    check("no model raises a clear error", "not configured" in str(e))

probe = probe_koboldcpp(base_url="http://127.0.0.1:1/v1")
check("unreachable server reports down", isinstance(probe, dict) and probe.get("up") is False)
check("config has kobold fields",
      hasattr(settings, "koboldcpp_url") and hasattr(settings, "koboldcpp_model"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
