"""XTTS v2 voice-cloning client: interface and offline safety.

This test must never construct TTSService or call available_voices(): the
Coqui engine loads its model on that call and would download to C:.
"""
import asyncio
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.tts.xtts_client import XTTSClient, probe_xtts
from src.tts.service import TTSEngine
from src.utils.config import settings

c = XTTSClient(model_path="", speaker_wav="")
check("client builds", isinstance(c, XTTSClient))
check("reports a cloned voice name", c.available_voices() == ["cloned_voice"])

try:
    asyncio.run(c.synthesize_with_timestamps("hello"))
    check("no model path raises a clear error", False)
except RuntimeError as e:
    check("no model path raises a clear error", "not configured" in str(e))

check("probe unconfigured", probe_xtts("").get("configured") is False)
check("config has xtts fields",
      hasattr(settings, "xtts_model_path") and hasattr(settings, "xtts_speaker_wav"))
check("xtts is a known TTSEngine", "xtts" in TTSEngine.__args__)
check("old engines are still known",
      all(e in TTSEngine.__args__ for e in ("kokoro", "piper", "coqui")))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
