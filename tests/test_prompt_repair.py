"""Repair path for off-topic image prompts, in place of script rejection."""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.models import (Scene, ProductionPackage, grounded_visual_prompt,
                            visual_is_unrelated, visual_is_echo)
from src.queue.resilience import StageError
from src.queue.worker import PipelineWorker

def word_count(text):
    return len((text or "").split())

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def pkg(narrations, prompts):
    scenes = [Scene(scene_number=i + 1, narration=n.strip(),
                    visual_prompt=p.strip(), duration_seconds=4.0)
              for i, (n, p) in enumerate(zip(narrations, prompts))]
    return ProductionPackage(scenes=scenes)


LINES = [
    "Octopuses have three hearts that pump blue blood through their bodies",
    "Your gut hosts trillions of bacteria deciding how food breaks down",
    "Polar ice reflects sunlight, so fewer ice sheets warm the ocean twice",
]
BAD = [
    "",  # no prompt
    LINES[1],  # echo of the line
    "a busy city street at night with neon signs",  # unrelated
]


def fake_response(content):
    return type("R", (), {"content": content, "model": "fake",
                          "tokens_used": 0})()


async def main():
    check("repair step exists", hasattr(PipelineWorker, "_repair_scene_prompts"))
    ww = object.__new__(PipelineWorker)

    package = pkg(LINES, BAD)
    numbers = ww._offending_scene_numbers(package)
    check("offender detection", sorted(numbers) == [1, 2, 3], str(numbers))

    # Repair with a working LLM: the rewrite is applied to every offender.
    llm = type("LLM", (), {})()
    llm.complete = AsyncMock(return_value=fake_response(
        '{"prompts":['
        '{"scene":1,"image_prompt":"three rocket-headed hearts, medical '
        'illustration, blue tint"},'
        '{"scene":2,"image_prompt":"swarm of gut bacteria, microscope view, '
        'green laboratory light"},'
        '{"scene":3,"image_prompt":"cracking arctic ice reflecting a pale '
        'sun, ocean horizon"}]}'))
    ww.llm = llm
    await ww._repair_scene_prompts(package, "fake")
    check("empty prompt rewritten", "hearts" in package.scenes[0].visual_prompt)
    check("echo rewritten", "microscope" in package.scenes[1].visual_prompt)
    check("unrelated rewritten", "ice" in package.scenes[2].visual_prompt)
    check("narrations untouched", package.scenes[0].narration == LINES[0])

    # LLM nonsense -> deterministic grounding still clears every gate, so the
    # validator can no longer reject this package on prompt problems.
    llm2 = type("LLM", (), {})()
    llm2.complete = AsyncMock(return_value=fake_response(
        '{"prompts":[{"scene":1,"image_prompt":"same city street with neon '
        'signage"}]}'))
    ww.llm = llm2
    package2 = pkg(LINES, BAD)
    await ww._repair_scene_prompts(package2, "fake")
    check("no prompt left empty after grounding",
          all(s.visual_prompt for s in package2.scenes))
    check("no echo left after grounding",
          not any(visual_is_echo(s.narration, s.visual_prompt)
                  for s in package2.scenes))
    check("no unrelated left after grounding",
          not any(visual_is_unrelated(s.narration, s.visual_prompt)
                  for s in package2.scenes))
    # The real validator agrees: no StageError now. The brief also wants
    # 8 scenes / 80 words, so pad the script to meet those honest minimums.
    more_lines = [
        "Octopuses change colour in an instant because their skin holds "
        "thousands of tiny light sensing pockets",
        "A single octopus arm can solve a maze even when the brain stays "
        "quiet about what the arm touches",
        "Storing energy in ice tanks lets a building ride the hot hours of "
        "the day without any machinery running",
        "Bacteria swap drug recipes on small floating loops shared between "
        "very different kinds of neighbours",
        "Wind apps today miss gusts because a model trained on one region "
        "never sees another region's coast",
    ]
    all_lines = (LINES + more_lines)[:8]
    filler_prompts = [
        "an octopus changing colour on a dim reef",
        "one octopus arm reaching into a small wooden maze",
        "glowing ice tanks stacked beneath a modern building",
        "tiny rings of bacterial dna drifting between cells",
        "a weather station on a wind battered coastline",
    ]
    prompts8 = ["", all_lines[1], "a crowded neon street at night",
                filler_prompts[0], filler_prompts[1], filler_prompts[2],
                filler_prompts[3], filler_prompts[4]]
    package3 = pkg(all_lines, prompts8)
    await ww._repair_scene_prompts(package3, "fake")
    try:
        ww._validate_package(package3, "fake")
        check("validator accepts the repaired package", True)
    except StageError as e:
        check("validator accepts the repaired package", False, str(e))

    # Grounded prompts differ per rotation (no duplicate-prompt flag).
    grounded = [grounded_visual_prompt(n, i + 1) for i, n in enumerate(LINES)]
    check("grounded prompts are distinct per rotation", len(set(grounded)) == 3)

    # A clean package costs no LLM call at all.
    llm3 = type("LLM", (), {})()
    llm3.complete = AsyncMock()
    ww.llm = llm3
    clean = pkg(LINES, [grounded_visual_prompt(n, i + 1) for i, n in enumerate(LINES)])
    numbers3 = ww._offending_scene_numbers(clean)
    check("grounded package is clean", numbers3 == [], str(numbers3))
    await ww._repair_scene_prompts(clean, "fake")
    check("clean package costs no LLM call", not llm3.complete.called)

    # Thin narration: a scene whose line is under the 8-word floor is
    # lengthened by the same repair layer instead of rejecting the script.
    from src.queue.worker import MIN_SCRIPT_SENTENCE
    short = [Scene(scene_number=1, narration="Ice melts.", visual_prompt="x",
                   duration_seconds=4.0)]
    package4 = ProductionPackage(scenes=short)
    check("thin line detected", short[0].narration in
          "Ice melts." and word_count(short[0].narration) < MIN_SCRIPT_SENTENCE)

    llm4 = type("LLM", (), {})()
    llm4.complete = AsyncMock(return_value=fake_response(
        '{"lines":[{"scene":1,"line":"The polar ice melts a little more '
        'every year because the air above it keeps warming"}]}'))
    ww.llm = llm4
    await ww._lengthen_narrations(package4, "fake")
    check("thin line lengthened",
          word_count(package4.scenes[0].narration) >= MIN_SCRIPT_SENTENCE)
    # An unusable rewrite (still short) is refused, not saved.
    llm5 = type("LLM", (), {})()
    llm5.complete = AsyncMock(return_value=fake_response(
        '{"lines":[{"scene":1,"line":"Ice melts slowly."}]}'))
    ww.llm = llm5
    before = package4.scenes[0].narration
    await ww._lengthen_narrations(package4, "fake")
    check("still-short rewrite refused",
          package4.scenes[0].narration == before)
    # A failed call leaves the line (and its scene) untouched.
    llm6 = type("LLM", (), {})()
    llm6.complete = AsyncMock(side_effect=RuntimeError("quota"))
    ww.llm = llm6
    await ww._lengthen_narrations(package4, "fake")
    check("failed call changes nothing",
          package4.scenes[0].narration == before)


asyncio.run(main())
print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILURES: {failures}"))
sys.exit(1 if failures else 0)
