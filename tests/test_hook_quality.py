"""Openings that lose the viewer, on the topic side and the script side.

The ideas queue and the script both asked for something "clickable", which is
too vague to act on: the model returned subjects ("Why octopuses have three
hearts") and the hook then had to be invented from nothing. Both now ask for a
claim with the payoff in the first five words, and both check the result, so an
unskippable opening is enforced rather than requested.

Usage: venv\Scripts\python.exe -u tests\test_hook_quality.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "web_ui/backend"))

from src.llm.models import opening_is_skippable

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def _opening_is_unskippable(line: str) -> bool:
    from app.main import _opening_is_unskippable as check_line
    return check_line(line)


# --- openings that are genuinely unskippable
STRONG = [
    "Two of an octopus's three hearts stop beating the moment it swims",
    "Your brain rebuilds itself every night while you sleep",
    "The ocean has absorbed a third of everything we have ever burned",
    "A debt spiral is not a money problem, it is a timing problem",
    "Venus rotates backwards, and it is the only planet that does",
]
for line in STRONG:
    check(f"keeps a strong opening: {line[:44]!r}", not opening_is_skippable(line))
    check(f"  accepted by the miner", _opening_is_unskippable(line))

# --- openings that get scrolled past
WEAK = [
    "What if I told you octopuses have three hearts?",
    "Did you know that octopuses have three hearts?",
    "Have you ever wondered why octopuses have three hearts?",
    "In this video we'll look at octopuses.",
    "Let's talk about something fascinating today.",
    "Imagine a creature with three hearts.",
    "The history of the octopus",
    "Octopuses are fascinating creatures.",
]
for line in WEAK:
    check(f"rejects a weak opening: {line[:44]!r}", opening_is_skippable(line))
    check(f"  dropped by the miner", not _opening_is_unskippable(line))

# --- the prompt states the requirement, with a worked example
template = (ROOT / "src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
for phrase in ("THE FIRST SENTENCE IS THE WHOLE VIDEO",
               "in the first five words",
               "WEAK:", "STRONG:",
               "Retention shape"):
    check(f"prompt states {phrase!r}", phrase in template)

# --- the miner asks for opening lines, not subjects
mined = (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("miner asks for opening lines", "opening lines for short-form videos" in mined)
check("miner bans the throat-clearing openers", "Did you know" in mined)
check("miner shares the one definition",
      "opening_is_skippable" in mined and "_SKIPPABLE_OPENERS" not in mined)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL HOOK-QUALITY CHECKS PASSED")
