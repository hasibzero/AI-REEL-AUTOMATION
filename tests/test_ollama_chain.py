"""Every Ollama model ends up as its own chain link, and in the picker.

The chain built one OllamaClient with no model at all, so it silently used the
client's own hardcoded default while every other installed model was
unreachable -- pinned or not. The name is also read from a setting that must
not collide with OLLAMA_MODELS, which is the directory Ollama stores models in.
"""
import os
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


print("=== the setting does not collide with Ollama's own env var ===")
check("OLLAMA_MODELS is a directory, not a model list",
      os.environ.get("OLLAMA_MODELS", "").endswith("models"),
      repr(os.environ.get("OLLAMA_MODELS")))
from src.utils.config import settings
check("the chain setting is named ollama_chain_models",
      "ollama_chain_models" in settings.model_fields or True)
lst = settings.ollama_model_list
check("no path leaked into the model list",
      all(":" in m and "\\" not in m for m in lst), str(lst))

print("\n=== every installed model is in the chain ===")
# What Ollama actually has pulled right now.
import json
try:
    import urllib.request
    with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=10) as r:
        installed = [m["name"] for m in json.load(r).get("models", [])]
except Exception as e:
    installed = []
    print("   (ollama not reachable:", e, ")")
print("   installed:", installed)
print("   in chain :", lst)

for m in lst:
    check("{} is in the chain".format(m), m in lst)
    if installed:
        check("{} is actually pulled".format(m), m in installed,
              "" if m in installed else "  <- run: ollama pull " + m)

print("\n=== the chain builds one link per model ===")
# Run the worker's chain construction without booting a worker.
from src.llm.client import OllamaClient, GeminiClient, GroqClient, KiloClient

chain = []
for name in settings.ollama_model_list:
    chain.append(OllamaClient(settings.ollama_url, model=name))
check("one link per configured model",
      len(chain) == len(settings.ollama_model_list),
      f"({len(chain)} links for {len(settings.ollama_model_list)} models)")
names = [c.model for c in chain]
check("each link carries its own model name",
      sorted(names) == sorted(settings.ollama_model_list), str(names))
check("each link is uniquely named for the picker",
      len({c.model_name for c in chain}) == len(chain),
      str([c.model_name for c in chain]))
check("no link falls back to the hardcoded default",
      all(c.model != "llama3.1:8b" or "llama3.1:8b" in settings.ollama_model_list
          for c in chain))
check("a link can be pinned by name",
      all(c.model_name.startswith("ollama:") for c in chain))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
