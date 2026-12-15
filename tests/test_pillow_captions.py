"""No caption word may be lost, at any row budget.

`max_caption_lines` is a row budget, not a limit. A sentence that needs six
rows is shown as several segments, each held for the time its own words are
spoken -- the behaviour the FFmpeg builder documents. A Pillow caption that
truncated instead would silently drop the tail of the sentence, which is the
exact class of bug that looks fine on a short test line and wrong on real
speech. So this renders frames and checks every word appears at some point.
"""
import sys
sys.path.insert(0, 'H:/AI REEL')

import numpy as np
from PIL import Image

from src.video.pillow_renderer import CaptionTrack, CaptionWord, SceneStyle, DEFAULT_PALETTE

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


W, H = 1080, 1920

TEXT = ("Three thousand year old honey pulled from royal Egyptian tombs "
        "still tastes as sweet as the day it was sealed underground")


def make_track(budget: int, spans=None):
    style = SceneStyle(palette=dict(DEFAULT_PALETTE), max_caption_lines=budget)
    if spans is None:
        words = TEXT.split()
        step = 8.0 / len(words)
        spans = [CaptionWord(w, i * step, (i + 1) * step)
                 for i, w in enumerate(words)]
    return CaptionTrack(TEXT, W, H, style, spans=spans,
                        position="lower_third")


print("=== wrapping keeps every word ===")
for budget in (1, 2, 4, 8):
    cap = make_track(budget)
    wrapped = [w for line in cap.words for (w, _, _) in line]
    check("budget {} keeps all {} words".format(budget, len(TEXT.split())),
          len(wrapped) == len(TEXT.split()),
          f"(wrapped {len(wrapped)})")
    check("budget {} segments are within the row budget".format(budget),
          all(len(seg) <= budget for seg in cap.segments),
          f"({len(cap.segments)} segments)")

print("\n=== every word is on screen at some point ===")
# Sample the whole 8s of speech and collect the words each segment shows.
cap = make_track(2)
shown = set()
for i in range(80):
    t = i * 0.1
    for si, seg in enumerate(cap.segments):
        n = sum(len(line) for line in seg)
        first = cap.seg_first_word[si]
        if first + n - 1 >= len(cap.spans):
            continue
        if cap.spans[first].start <= t <= cap.spans[first + n - 1].end:
            for line in seg:
                for (w, _, _) in line:
                    shown.add(w)
spoken = set(TEXT.split())
missing = spoken - shown
check("no word is never shown", not missing,
      "(missing: {})".format(sorted(missing) if missing else "none"))
check("no extra word is invented", not (shown - spoken),
      "(extra: {})".format(sorted(shown - spoken) if shown - spoken else "none"))

print("\n=== at budget 1 a long clause becomes several lines in sequence ===")
cap1 = make_track(1)
check("a long clause is split into several segments",
      len(cap1.segments) > 1, f"({len(cap1.segments)} segments)")
check("each segment is a single line",
      all(len(seg) == 1 and len(seg[0]) >= 1 for seg in cap1.segments))

print("\n=== a short clause is one segment, unsegmented ===")
cap_short = CaptionTrack("Glass flows forever", W, H,
                         SceneStyle(palette=dict(DEFAULT_PALETETTING := DEFAULT_PALETTE),
                                    max_caption_lines=4),
                         spans=[CaptionWord(w, i * 0.4, (i + 1) * 0.4)
                                for i, w in enumerate("Glass flows forever".split())],
                         position="lower_third")
check("a short clause stays one segment", len(cap_short.segments) == 1)

print("\n=== drawing does not raise and produces pixels ===")
cap = make_track(2)
img = Image.new("RGBA", (W, H), (0, 0, 0, 255))
cap.draw(img, 4.0)
arr = np.asarray(img.convert("RGB"))
check("caption drew something", arr.std() > 0, f"(std {arr.std():.1f})")

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
