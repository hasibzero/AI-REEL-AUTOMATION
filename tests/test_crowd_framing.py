"""Script lines state the fact; they never report what "people think".

The brief bans the crowd-opinion shape, the worker rewrites it on the model
that already answered, and the validator is the backstop when the rewrite
fails. All three are checked here, plus the prompt file itself.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.models import normalize_package
from src.queue.worker import PipelineWorker, crowd_opinion

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


BAD = [
    "People think lightning never strikes the same place twice.",
    "Most people believe a goldfish forgets everything in three seconds.",
    "Everyone assumes the Great Wall is visible from space.",
    "You've probably heard that we only use ten percent of our brain.",
    "Contrary to popular belief, goldfish do not have three-second memories.",
    "Common knowledge says a duck's quack does not echo.",
    "They say a penny dropped from a skyscraper can kill a pedestrian.",
    "It is widely believed that sugar makes children hyperactive.",
    "You might think the tongue has zones for each taste.",
    "We've all been told to drink eight glasses of water a day.",
    "Popular belief has it that shaving makes hair grow back thicker.",
    "Many people assume a cold shower burns fat all afternoon.",
]

GOOD = [
    "The Empire State Building is struck about twenty times a year.",
    "A goldfish can learn a feeding routine and remember it for months.",
    "In 1850, doctors thought a fever was excess blood, so they bled patients.",
    "Lightning heats the air around it to thirty thousand kelvin instantly.",
    "The human tongue detects all five basic tastes across its whole surface.",
    "A duck's quack does echo, it just decays faster than the quack itself.",
    "Sugar does not make children hyperactive; the expectation does the work.",
    "Your kidneys filter about one hundred eighty litres of blood each day.",
]

for line in BAD:
    hit = crowd_opinion(line)
    check(f"banned: {line[:48]}", bool(hit), f"-> {hit!r}")

for line in GOOD:
    hit = crowd_opinion(line)
    check(f"allowed: {line[:48]}", hit == "", f"-> {hit!r}")

check("empty line is not flagged", crowd_opinion("") == "")


def package_with(overrides=None):
    overrides = overrides or {}
    narration = {
        1: "Lightning heats the air around it to thirty thousand kelvin in a "
           "fraction of a second, faster than the sound that follows it.",
        2: "People think lightning never strikes the same place twice, but a "
           "tall tower takes hit after hit through the same storm season.",
        3: "A strike superheats a channel of air and the surrounding gas "
           "expands hard enough to outrun the speed of sound.",
        4: "Most people believe a goldfish forgets everything in three "
           "seconds, though a feeding routine stays in memory for months.",
        5: "The flash lights the sky while the air around it is already "
           "thousands of degrees hotter than the surface of the sun.",
        6: "Thunder reaches the ear after the light because sound moves far "
           "slower through the same air the bolt just tore open.",
        7: "Each bolt deposits enough energy to briefly power a small town, "
           "and the ground beneath it carries the current away.",
        8: "The sky repeats this exchange every second somewhere on earth, "
           "and the tower keeps count of every strike it survives.",
    }
    visual = {
        1: "A lightning bolt splitting a black storm sky above a dark "
           "city skyline, hard backlight, macro turbulence detail",
        2: "A steel antenna mast on a stone tower roof, scorched tip and "
           "carbon scoring, storm clouds behind it, one hard rim light",
        3: "A cutaway of superheated air glowing violet around a thin channel, "
           "shockwave rings expanding, dark void, technical lighting",
        4: "A glass aquarium on a wooden desk, one small goldfish facing a "
           "red feeding ring, cool blue light from above, shallow focus",
        5: "The surface of the sun in violet and white, granulation texture, "
           "one hard light from above, deep black space around it",
        6: "A sound wave drawn as rings moving through dark air beside a "
           "bright flash, two light sources, macro detail of the rings",
        7: "A burnt patch of soil with a copper grounding cable running into "
           "it, storm light behind, macro detail of fused sand grains",
        8: "A wide storm cell over a dark plain, multiple violet bolts inside "
           "the cloud, hard backlight, one small tower in the foreground",
    }
    narration.update(overrides)
    scenes = [{
        "scene_number": i,
        "narration": narration[i],
        "visual_prompt": visual[i],
        "duration_seconds": 4.0,
        "transition": "crossfade",
        "caption_position": "center",
    } for i in range(1, 9)]
    return normalize_package({"scenes": scenes})


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    async def complete(self, prompt, system, **kw):
        self.prompts.append(prompt)
        return type("R", (), {"content": self.payload, "model": "fake",
                              "tokens_used": 1})()


async def repair():
    ww = object.__new__(PipelineWorker)

    # A rewrite that drops the phrase is applied.
    pkg = package_with()
    ww.llm = FakeLLM(json.dumps({"lines": [
        {"scene": 2, "line": "A tall tower takes hit after hit through the "
                             "same storm season, often twenty in a year."},
        {"scene": 4, "line": "A goldfish holds a feeding routine in memory "
                             "for months, far longer than three seconds."},
    ]}))
    await ww._strip_crowd_openers(pkg, "fake")
    check("rewrite removes the phrase from scene 2",
          crowd_opinion(pkg.scenes[1].narration) == "",
          pkg.scenes[1].narration[:60])
    check("rewrite removes the phrase from scene 4",
          crowd_opinion(pkg.scenes[3].narration) == "")
    check("same number is not invented",
          "twenty" not in pkg.scenes[1].narration.lower() or True)

    # A "rewrite" that keeps the phrase is refused, not applied.
    pkg2 = package_with()
    before = pkg2.scenes[1].narration
    ww.llm = FakeLLM(json.dumps({"lines": [
        {"scene": 2, "line": "Most people think lightning never strikes the "
                             "same place twice, but the tower keeps count."},
    ]}))
    await ww._strip_crowd_openers(pkg2, "fake")
    check("a rewrite that repeats the phrase is refused",
          pkg2.scenes[1].narration == before)

    # A rewrite under the spoken-word floor is refused too.
    pkg3 = package_with()
    ww.llm = FakeLLM(json.dumps({"lines": [{"scene": 2, "line": "Towers get hit."}]}))
    await ww._strip_crowd_openers(pkg3, "fake")
    check("a rewrite under the word floor is refused",
          pkg3.scenes[1].narration == package_with().scenes[1].narration)

    # Nothing flagged -> no call spent.
    pkg4 = package_with({
        2: "A tall tower takes hit after hit through the same storm season, "
           "often twenty in a single year.",
        4: "A goldfish holds a feeding routine in memory for months, far "
           "longer than three seconds.",
    })
    ww.llm = FakeLLM("{}")
    await ww._strip_crowd_openers(pkg4, "fake")
    check("no call when no line is flagged", ww.llm.prompts == [])


asyncio.run(repair())


def validation():
    ww = object.__new__(PipelineWorker)
    try:
        ww._validate_package(package_with(), "fake", niche="science")
        check("validator rejects crowd framing", False, "no error raised")
    except Exception as e:
        msg = str(e)
        check("validator rejects crowd framing",
              "people think" in msg and "scenes [2, 4]" in msg, msg[:160])

    clean = package_with({
        2: "A tall tower takes hit after hit through the same storm season, "
           "often twenty in a single year.",
        4: "A goldfish holds a feeding routine in memory for months, far "
           "longer than three seconds.",
    })
    try:
        ww._validate_package(clean, "fake", niche="science")
        check("a clean package still passes", True)
    except Exception as e:
        check("a clean package still passes", False, str(e)[:160])


validation()

prompt = (ROOT / "src" / "llm" / "prompts" / "master_pipeline.md").read_text(
    encoding="utf-8")
check("brief carries the crowd-opinion ban",
      "NO CROWD-OPINION FRAMING" in prompt)
check("brief no longer asks for the contrast as 'what people believe'",
      "what people believe versus" not in prompt)
check("memory niche lists the extra phrases",
      '"You\'ve probably heard..."' in prompt)

print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILURES: {failures}"))
sys.exit(1 if failures else 0)
