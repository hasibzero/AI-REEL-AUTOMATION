"""Fish Speech client: interface, offline safety and TTS engine wiring.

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


from src.tts.fish_client import FishSpeechClient, probe_fish_speech
from src.tts.cosyvoice_client import CosyVoiceClient
from src.tts.chattts_client import ChatTTSClient
from src.tts.service import TTSEngine
from src.utils.config import settings

c = FishSpeechClient(model_path="")
check("client builds", isinstance(c, FishSpeechClient))
try:
    asyncio.run(c.synthesize_with_timestamps("hello"))
    check("no model path raises a clear error", False)
except Exception as e:
    check("no model path raises a clear error", "not configured" in str(e))

check("probe unconfigured", probe_fish_speech("").get("configured") is False)
check("config has fish field", hasattr(settings, "fish_speech_model_path"))

for name in ("xtts", "fish", "cosyvoice", "chattts"):
    check("{} is a known TTSEngine".format(name), name in TTSEngine.__args__)
for cls in (CosyVoiceClient, ChatTTSClient):
    check("{} builds offline".format(cls.__name__), cls(model_path="") is not None)

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
