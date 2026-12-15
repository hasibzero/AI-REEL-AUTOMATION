"""A fragmented script is caught; a connected one is not.

The failure is not vocabulary or length -- it is whether each line leans on
the one before it. Eight lines that each name the subject in full and open a
new thought could sit in any order, which is what makes a reel read as a list
of trivia. Scene 1 is never flagged, because introducing the subject is its job.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path("H:/AI REEL")))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.llm.models import fragmented_scenes, Scene, SceneType, TransitionType, CaptionPosition


def sc(n, narration, prompt="A brass armillary sphere showing a slow tilted axis of rotation, cold light"):
    return Scene(
        scene_number=n, type=SceneType.FACT,
        visual_prompt=prompt, narration=narration,
        duration_seconds=4.0,
        transition=TransitionType.CROSSFADE,
        caption_position=CaptionPosition.CENTER,
    )


print("=== a list of separate facts is flagged ===")
fragmented = [
    sc(1, "A glass window is not a solid material at all."),
    sc(2, "A glass window actually flows over hundreds of centuries."),
    sc(3, "A glass window sags at the bottom of old cathedrals."),
    sc(4, "A glass window has puzzled scientists for decades now."),
    sc(5, "A glass window thickens measurably at the lower edge."),
    sc(6, "A glass window panes survive for many human lifespans."),
    sc(7, "A glass window can be poured into enormous sheets."),
    sc(8, "A glass window remains one of the strangest solids."),
]
got = fragmented_scenes(fragmented)
print("   flagged:", got)
check("the separated lines are flagged", len(got) >= 5,
      f"(flagged {len(got)} of 7 non-first scenes)")
check("scene 1 is never flagged", 1 not in got)

print()
print("=== a continuous narration is not flagged ===")
connected = [
    sc(1, "That window in the cathedral is not what you think."),
    sc(2, "It is not a solid at all. It flows, a few microns every century."),
    sc(3, "Which is why the oldest panes are always thicker at the bottom."),
    sc(4, "Scientists measured the sag and argued for years about what it meant."),
    sc(5, "Some say the glass was poured badly, others say it simply settled."),
    sc(6, "Either way, that slow slump is the clearest proof of it moving."),
    sc(7, "So every old cathedral window is a clock, of a sort."),
    sc(8, "And nobody reading this will ever see it finish."),
]
got2 = fragmented_scenes(connected)
print("   flagged:", got2)
check("the continuous script is clean", not got2, str(got2))

print("\n=== a mixed script is judged line by line ===")
mixed = [
    sc(1, "Glass is not a solid material at all."),                    # fine: subject intro
    sc(2, "It flows, a few microns every single century."),            # carries on
    sc(3, "Volcanic ash fertilises farmland across the whole continent."),  # unrelated jump
    sc(4, "That is why cathedrals have thicker panes at the very bottom."),
]
got3 = fragmented_scenes(mixed)
print("   flagged:", got3)
check("only the disconnected line is flagged", got3 == [3], str(got3))

print()
print("=== too-short lines are not flagged ===")
tiny = [sc(1, "It flows."), sc(2, "Slowly."), sc(3, "Yes.")]
check("no crash and nothing flagged on tiny input",
      fragmented_scenes(tiny) == [])
check("an empty list is safe", fragmented_scenes([]) == [])
check("a single scene is safe", fragmented_scenes([sc(1, "One line only.")]) == [])

print()
print("=== ordering does not matter, only connection ===")
reordered = [connected[0]] + [connected[2], connected[1]] + connected[3:]
print("   same eight lines, two swapped:", fragmented_scenes(reordered))
check("a swapped pair still reads as connected",
      not fragmented_scenes(reordered),
      str(fragmented_scenes(reordered)))

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
