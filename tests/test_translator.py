"""Local translator: config, language codes and offline safety."""
import sys

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.i18n.translator import LocalTranslator, create_translator, NLLB_LANG_CODES
from src.utils.config import settings

t = create_translator(engine="nllb", model_path="")
check("factory returns LocalTranslator", isinstance(t, LocalTranslator))
check("empty text returns unchanged", t.translate_text("", "es") == "")
check("common target languages are mapped",
      all(k in NLLB_LANG_CODES for k in ("en", "es", "hi", "pt", "fr", "ar", "ur")))

try:
    t.translate_text("hello", "es")
    check("missing model path raises a clear error", False)
except RuntimeError as e:
    check("missing model path raises a clear error", "not configured" in str(e))

try:
    LocalTranslator(engine="nllb").translate_speech("x.wav", "es")
    check("speech translation needs seamlessm4t", False)
except RuntimeError as e:
    check("speech translation needs seamlessm4t", "seamlessm4t" in str(e))

check("translation is off by default", settings.translation_enabled is False)
check("config has engine field", settings.translation_engine in ("seamlessm4t", "nllb", "m2m100"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
