"""llama.cpp direct binding client: offline safety and config defaults."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.llm.llamacpp_client import LlamaCppClient, probe_llamacpp
from src.utils.config import settings

c = LlamaCppClient(model_path="")
check("client builds without a model", isinstance(c, LlamaCppClient))
check("metered is None", c.metered is None)
check("n_gpu_layers default is -1", c.n_gpu_layers == -1)

try:
    asyncio.run(c._ensure_loaded())
    check("no model path raises a clear error", False)
except RuntimeError as e:
    check("no model path raises a clear error", "not configured" in str(e))

missing = LlamaCppClient(model_path=str(Path("H:/AI REEL/models/__missing__.gguf")))
try:
    asyncio.run(missing._ensure_loaded())
    check("missing file raises FileNotFoundError", False)
except FileNotFoundError:
    check("missing file raises FileNotFoundError", True)

check("probe reports unconfigured", probe_llamacpp(model_path="").get("configured") is False)
check("config has llama.cpp fields",
      hasattr(settings, "llamacpp_model_path") and hasattr(settings, "llamacpp_n_gpu_layers"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
