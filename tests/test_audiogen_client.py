"""AudioGen and Stable Audio clients: offline safety and config defaults."""
import asyncio
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.audio.audiogen_client import AudioGenClient, probe_audiogen
from src.audio.stable_audio_client import StableAudioClient, probe_stable_audio
from src.utils.config import settings

a = AudioGenClient(model_path="")
check("AudioGen client builds", isinstance(a, AudioGenClient))
try:
    asyncio.run(a.generate("door slam", duration=2, output=None))
    check("AudioGen raises without model", False)
except RuntimeError as e:
    check("AudioGen raises without model", "not configured" in str(e))
check("AudioGen probe unconfigured", probe_audiogen("").get("configured") is False)

s = StableAudioClient(model_path="")
check("StableAudio client builds", isinstance(s, StableAudioClient))
try:
    asyncio.run(s.generate("rain", duration=2, output=None))
    check("StableAudio raises without model", False)
except RuntimeError as e:
    check("StableAudio raises without model", "not configured" in str(e))
check("StableAudio probe unconfigured", probe_stable_audio("").get("configured") is False)

check("sfx gen is off by default", settings.sfx_gen_enabled is False)
check("config has sfx fields",
      hasattr(settings, "sfx_gen_model_path"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
