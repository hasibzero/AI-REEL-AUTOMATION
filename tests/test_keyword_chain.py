"""The keyword-chain rule must be prompt-carried, not gate-enforced.

The complaint was one line: "That five-fold rush lets bare pink fingertip palm
stone chill burn blisters where steel would scald under June sun glare." It is
grammatical -- it has a subject and verbs -- so a grammar check passes it. Its
fault is five content words chained where one belongs.

The instructive part is what NOT to do about it. A word ceiling was tried and
measured: at 18 words it rejects 972 of 1,952 real narration lines -- half of
every script, most of it fine. So the rule lives in the prompt, and this test
pins that division down, because the next person to meet this failure will
reach for a gate.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path("H:/AI REEL")))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


prompt = Path("H:/AI REEL/src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")

print("=== the prompt carries the rule ===")
check("the one-proposition rule exists", "ONE PROPOSITION PER LINE" in prompt)
check("the failing line is quoted verbatim",
      "five-fold rush" in prompt and "palm stone" in prompt)
check("the rule says what a line must contain",
      "one subject, one verb, one concrete consequence" in prompt)
check("a compression test is given", "COMPRESSION TEST" in prompt)
check("a noun cap is given", "NOUN CAP" in prompt)
check("repaired versions of the line are shown",
      "Metal conducts heat five times faster than skin" in prompt)

print()
print("=== the fact range is tightened ===")
check("the fact range is 8-20 words", "8-20 words (fact)" in prompt)
check("the old 12-30 range is gone", "12-30 words" not in prompt)
check("all three listings agree",
      prompt.count("8-20 words (fact)") == 3,
      "(found {} of 3)".format(prompt.count("8-20 words (fact)")))

print()
print("=== and validation deliberately does not gate on it ===")
src = Path("H:/AI REEL/src/queue/worker.py").read_text(encoding="utf-8")
models = Path("H:/AI REEL/src/llm/models.py").read_text(encoding="utf-8")
check("MAX_LINE_WORDS is not used as a rejection",
      "MAX_LINE_WORDS" in src and "word_count(s.narration) > MAX_LINE_WORDS" not in src)
check("the constant documents why it is not a gate",
      "Deliberately NOT a validation gate" in models)
check("the measurement is recorded in the code",
      "972" in models and "1,952" in models)

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
