"""Focused checks for spoken-text prosody preparation."""
import sys

sys.path.insert(0, "H:/AI REEL")

from src.tts.service import spoken_text


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        raise AssertionError(name)


check(
    "breath continuation gets a comma",
    spoken_text("I was raised by a man / who gave more than life asked") ==
    "I was raised by a man, who gave more than life asked.",
)
check(
    "completed breath gets a sentence pause",
    spoken_text("The porch light stayed on. / I never asked why.") ==
    "The porch light stayed on. I never asked why.",
)
check(
    "slash inside a word is preserved",
    spoken_text("and/or remains spoken") == "and/or remains spoken.",
)
check(
    "model punctuation is normalized",
    spoken_text("“Wait” — then  listen") == '"Wait", then listen.',
)
check(
    "written clause punctuation becomes speech punctuation",
    spoken_text("The signal: it travels fast; the receiver responds") ==
    "The signal, it travels fast, the receiver responds.",
)
check(
    "missing sentence ending is supplied",
    spoken_text("The signal travels through water") ==
    "The signal travels through water.",
)

print("ALL TTS NATURALNESS CHECKS PASSED")
