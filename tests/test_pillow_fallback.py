"""The Pillow fallback spec must be unique per scene and reproducible.

A fixed template per scene type would draw the same "hook" for every reel,
which is exactly what the engine is not for. This checks that different lines
produce different compositions, and that the same line always produces the
same one.
"""
import sys
sys.path.insert(0, 'H:/AI REEL')

from src.queue.worker import PipelineWorker


class S:
    def __init__(self, n, text, kind="fact"):
        self.scene_number = n
        self.narration_text = text
        self.scene_type = kind


def signature(spec):
    return spec["background"]["type"], tuple(
        (e["shape"], e.get("x"), e.get("y"), e.get("motion"),
         e.get("color"), e.get("size")) for e in spec["elements"])


failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


LINES = [
    S(1, "Venus takes 243 Earth days to spin once.", "hook"),
    S(2, "60% of your body is not human at all."),
    S(3, "Three of those hearts are branchial hearts."),
    S(4, "Astronauts grow two inches taller in space."),
    S(5, "The heart beats one hundred thousand times a day."),
    S(6, "Glass flows over centuries, slower than we can see."),
    S(7, "Three drafts. I miss you. None sent.", "story"),
    S(8, "Her voice is still on my phone.", "quote"),
    S(9, "Look again at the window by your bed.", "cta"),
]

sigs = [signature(PipelineWorker._fallback_spec(s)) for s in LINES]

print("=== every scene differs ===")
seen = {}
for s, sig in zip(LINES, sigs):
    key = repr(sig)
    dup = key in seen
    print("  scene {} ({:6s}) {}{}".format(
        s.scene_number, s.scene_type,
        "UNIQUE" if not dup else "DUPLICATE of scene %d" % seen[key],
        "  shapes=" + ",".join(e["shape"] for e in PipelineWorker._fallback_spec(s)["elements"])))
    if not dup:
        seen[key] = s.scene_number
    dup = False

distinct = len(set(repr(x) for x in sigs))
check("all {} scenes are distinct".format(len(LINES)),
      distinct == len(LINES), "(distinct={})".format(distinct))

print("\n=== same script, same frames ===")
again = [signature(PipelineWorker._fallback_spec(s)) for s in LINES]
check("re-run produces identical specs", again == sigs)

print("\n=== scenes from two different reels do not collide ===")
other = [S(1, "A single teaspoon of the sun weighs three tonnes."),
         S(2, "Venus takes 243 Earth days to spin once.", "hook"),
         S(3, "Honey never spoils, even after three thousand years.")]
mixed = sigs + [signature(PipelineWorker._fallback_spec(s)) for s in other]
check("no collision across reels",
      len(set(repr(x) for x in mixed)) == len(mixed),
      "(distinct {} of {})".format(len(set(repr(x) for x in mixed)), len(mixed)))

print("\n=== the line's own number becomes the headline ===")
for s in (S(1, "Venus takes 243 Earth days"), S(2, "60% of it is not human"),
          S(3, "No numbers in this line at all")):
    head = [e for e in PipelineWorker._fallback_spec(s)["elements"]
            if e["shape"] == "text"]
    print("  {!r} -> headline {!r}".format(s.narration_text[:38],
                                           head[0]["text"] if head else None))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
