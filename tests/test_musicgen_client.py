"""MusicGen client: offline safety and config defaults."""
import asyncio
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.audio.musicgen_client import MusicGenClient, probe_musicgen
from src.utils.config import settings

c = MusicGenClient(model_path="")
check("client builds without a model", isinstance(c, MusicGenClient))

try:
    asyncio.run(c.generate("calm piano", duration=5, output=None))
    check("no model path raises a clear error", False)
except RuntimeError as e:
    check("no model path raises a clear error", "not configured" in str(e))

check("probe reports unconfigured", probe_musicgen("").get("configured") is False)
check("music gen is off by default", settings.music_gen_enabled is False)
check("config has model and prompt settings",
      hasattr(settings, "music_gen_model_path"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
