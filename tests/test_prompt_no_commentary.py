"""The banned-phrase list must cover the failure it was written for.

The rule lists specific banned forms. This checks the actual complaint against
them, and checks the repaired versions pass, so the rule is aimed at the real
failure rather than at a shape somebody imagined. The patterns mirror the ones
in the prompt -- a rule that names a ban the detector does not hold is only
advice.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path("H:/AI REEL")))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


# The banned families from the prompt's PROMPT-THE-CAMERA-SEES block.
BANNED = {
    "people and opinion": r"\b(?:people|folks|we|you|many|most)\s+(?:picture|imagine|think|believe|assume|say)\b",
    "as if": r"\bas if\b",
    "seems/appears to": r"\b(?:seems|appears)\s+to\b",
    "contrary to": r"\bcontrary to\b",
    "like ours": r"\b(?:unlike|like)\s+(?:ours|our own|us)\b",
    "the way we": r"\bthe way (?:we|people)\b",
    "as depicted": r"\bas (?:commonly )?depicted\b",
    "not/rather/instead of": r"\b(?:not|rather|instead)\s+(?:of|than|as)\b",
    "narrative verb": r"\b(?:suggests|symbolises|symbolizes|means that|tells us|hints at|evokes|reminds us)\b",
    "but actually": r"\bbut actually\b",
}
BANNED_RE = [(name, re.compile(p, re.I)) for name, p in BANNED.items()]


def hits(text):
    return [name for name, rx in BANNED_RE if rx.search(text)]


print("=== the complaint, verbatim ===")
BAD = ("Folks/people/many picture moons as round balls like ours, yet these "
       "two keep rough rock forms with gaps and ridges")
found = hits(BAD)
print("   matched:", found)
check("the quoted prompt is caught", bool(found))

print()
print("=== the repaired version is clean ===")
GOOD = ("Two potato-shaped moons of grey pitted stone, deep gaping craters and "
        "jagged ridges, one grazing light from the left raking across the "
        "surface, deep space behind, close macro framing")
check("the repaired prompt passes", not hits(GOOD), str(hits(GOOD)))

print()
print("=== the other examples from the prompt's ban list ===")
CASES = [
    ("Most people imagine the moon as a perfect sphere", True),
    ("It looks as if the moon were made of paper", True),
    ("A heart that seems to speak of old loss", True),
    ("Unlike our own moon, these are cratered stone", True),
    ("The moon as commonly depicted in textbooks", True),
    ("Not as round as you would expect from Earth", True),
    ("The moon suggests something ancient and worn", True),
    ("But actually the moon is much rougher", True),
    # Legitimate art direction that must NOT be caught.
    ("A moon of grey pitted stone with deep craters", False),
    ("Two moons locked in orbit around a gas giant", False),
    ("A sphere of bronze with verdigris in the crevices", False),
    ("A moon shaped like a potato, dusty and cratered", False),
    ("An irregular rocky body with jagged ridges, single grazing light", False),
]
bad_misses = []
false_pos = []
for text, expect_flagged in CASES:
    got = bool(hits(text))
    if expect_flagged and not got:
        bad_misses.append(text)
    if not expect_flagged and got:
        false_pos.append((text, hits(text)))
    print("   {} {:<16} {}".format("BAD " if expect_flagged else "good",
                                   "caught" if got else "clean", text[:52]))

check("every banned form is caught", not bad_misses, str(bad_misses))
check("no legitimate prompt is caught", not false_pos, str(false_pos))

print()
print("=== the rule is written into the prompt ===")
prompt = Path("H:/AI REEL/src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
check("the prompt has a banned-forms section", "PERMANENTLY BANNED" in prompt)
# Each family names a distinctive word in the prose; check the word itself
# rather than the family label, which is my shorthand and not the prompt's.
DISTINCTIVE = {
    "people and opinion": "people",
    "as if": "as if",
    "seems/appears to": "seems",
    "contrary to": "contrary",
    "like ours": "like ours",
    "the way we": "the way we",
    "as depicted": "depicted",
    "not/rather/instead of": "rather than",
    "narrative verb": "symbolises",
    "but actually": "but actually",
}
for family, word in DISTINCTIVE.items():
    check("prompt bans '{}'".format(family), word.lower() in prompt.lower())

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
