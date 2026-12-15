"""Caption row budget: one line on screen at a time, and nothing dropped.

`max_caption_lines` used to be a truncation limit. A clause taller than the
budget was drawn as one block and `_wrap` silently discarded the rows that did
not fit, so the tail of a long sentence was never said on screen. It is now the
height a single caption may occupy, and anything longer is shown as successive
captions timed to its own words.
"""
import sys
import re
import tempfile
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

import yaml

from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


REPO = Path("H:/AI REEL")
LONG = ("A man who has never been loved writes poetry about it for the rest of "
        "his life, and calls the work a hobby.")


def builder(**typo):
    base = {"fonts": {"primary": "Space Grotesk"}, "font_size": 72,
            "colors": {"accent": "#F39C12"}}
    base.update(typo)
    return FFmpegBuilder(
        {"typography": base,
         "platform_adjustments": {"tiktok": {"safe_zone": {
             "top": 150, "bottom": 250, "left": 80, "right": 80}}}}, "tiktok")


def events(b, mode, text=LONG, timings=True, duration=None):
    words = text.split()
    dur = duration if duration is not None else len(words) * 0.4
    stamps = ([{"start": round(i * 0.4, 2), "end": round((i + 1) * 0.4, 2),
                 "word": w} for i, w in enumerate(words)] if timings else [])
    scene = SceneInput(image_path="", audio_path="", caption_text=text, duration=dur,
                       transition="crossfade", caption_position="center",
                       word_timestamps=stamps)
    tmp = Path(tempfile.mkdtemp())
    ass = b.build_ass([scene], [dur], tmp / "c.ass", starts=[0.0], caption_mode=mode)
    out = []
    for line in ass.read_text(encoding="utf-8").splitlines():
        if line.startswith("Dialogue") and "\\p1" not in line:
            # \p1 marks a progress-line event: one vector rectangle per clause
            # that draws itself under the caption. It carries no caption text,
            # so it is not one of the captions being counted here.
            body = re.sub(r"\{\\[^}]*\}", "", line.rsplit(",,", 1)[-1])
            out.append(body)
    return out, words


# 1. At a budget of one, no caption is ever two lines tall.
one = builder(max_caption_lines=1, line_font_scale=0.7, min_font_size=36)
texts, words = events(one, "sentence")
check("budget 1 -> no caption taller than one line",
      all("\\N" not in t for t in texts), f"{len(texts)} captions")
check("budget 1 -> a long sentence advances",
      len(texts) > 1, f"{len(texts)} captions")

# 2. The whole sentence is still said: splitting must not lose or repeat words.
# Punctuation is compared loosely because the clause break itself is dropped on
# purpose, to avoid a dangling comma at the end of a caption.
def loose(seq):
    return [re.sub(r"[^\w']", "", w).lower() for w in seq]


check("no words dropped when split",
      loose(" ".join(texts).split()) == loose(words),
      f"shown {len(' '.join(texts).split())} of {len(words)}")
check("captions are in spoken order",
      " ".join(texts).split() == " ".join(words).replace("life,", "life").split())

# 3. Successive captions do not overlap and cover the scene.
seg = one._segment_by_clause(LONG, [{"start": round(i * 0.4, 2),
                                     "end": round((i + 1) * 0.4, 2), "text": w}
                                    for i, w in enumerate(words)],
                             one._font_size_for("sentence"), len(words) * 0.4)
check("segments do not overlap",
      all(seg[i]["end"] <= seg[i + 1]["start"] + 1e-6 for i in range(len(seg) - 1)),
      [(round(s["start"], 2), round(s["end"], 2)) for s in seg])
check("every segment is within the scene",
      seg and seg[0]["start"] >= 0 and seg[-1]["end"] <= len(words) * 0.4 + 1e-6)

# 4. A bigger budget still groups, so this is a setting and not a hardcoded rule.
for budget in (2, 3, 4):
    b = builder(max_caption_lines=budget)
    t, _ = events(b, "sentence")
    tallest = max(len(x.split("\\N")) for x in t)
    check(f"budget {budget} -> nothing taller than {budget}", tallest <= budget,
          f"tallest {tallest}, {len(t)} captions")
check("a bigger budget means fewer captions",
      len(events(builder(max_caption_lines=4), "sentence")[0])
      < len(texts))

# 5. The untimed fallback advances too, instead of one block for the scene.
t, _ = events(one, "sentence", timings=False, duration=6.0)
check("no word timings -> still one line per caption",
      all("\\N" not in x for x in t), f"{len(t)} captions")
check("no word timings -> still says everything",
      loose(" ".join(t).split()) == loose(words), f"shown {len(' '.join(t).split())}")

# 6. Karaoke keeps its per-word tint while the line stays one line.
t, words_k = events(one, "karaoke")
check("karaoke stays one line", all("\\N" not in x for x in t))
check("karaoke still emits an event per word", len(t) == len(words_k),
      f"{len(t)} events for {len(words_k)} words")
# The clause's progress line is a separate, text-free event, so it does not
# disturb the per-word redraw the tint needs.
tmp = Path(tempfile.mkdtemp())
scene = SceneInput(image_path="", audio_path="", caption_text=LONG,
                   duration=len(LONG.split()) * 0.4, transition="crossfade",
                   caption_position="center",
                   word_timestamps=[{"start": round(i * 0.4, 2),
                                     "end": round((i + 1) * 0.4, 2),
                                     "word": w}
                                    for i, w in enumerate(LONG.split())])
ass = one.build_ass([scene], [len(LONG.split()) * 0.4], tmp / "k.ass",
                    starts=[0.0], caption_mode="karaoke")
lines = [l for l in ass.read_text(encoding="utf-8").splitlines()
         if l.startswith("Dialogue")]
bars = [l for l in lines if "\\p1" in l]
check("a progress line per clause", 0 < len(bars) < len(lines),
      f"{len(bars)} bars among {len(lines)} events")
check("the progress line grows over the clause",
      all("\\fscx0" in b and "\\t(0," in b for b in bars),
      "no animated \\fscx" if bars else "")

# 7. Every shipped bible asks for one line.
for path in sorted(REPO.glob("style_bibles/*.yaml")):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    b = FFmpegBuilder(data, "tiktok")
    check(f"{path.stem}: row budget is 1", b.config.max_caption_lines == 1,
          b.config.max_caption_lines)
    t, _ = events(b, "sentence")
    check(f"{path.stem}: one line per caption",
          all("\\N" not in x for x in t), f"{len(t)} captions")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL ROW BUDGET CHECKS PASSED")