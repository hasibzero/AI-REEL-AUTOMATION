"""Captions must stay inside the frame, measured rather than assumed.

Wraps the captions onto a solid background, renders a real frame, then reads
the pixels back: if any bright text touches the leftmost or rightmost column,
or runs past the top or bottom, the caption left the viewport.

Usage: venv\Scripts\python.exe -u tests\test_caption_viewport.py
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import CAPTION_MODES, FFmpegBuilder, SceneInput

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def ffmpeg(*args):
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *args],
                          capture_output=True, text=True)


LONG_LINE = (
    "The prefrontal cortex stays active well into adulthood, which is why an "
    "old idea can feel brand new to a young mind"
)
WORDS = [{"word": w, "start": i * 0.25, "end": (i + 1) * 0.25}
         for i, w in enumerate(LONG_LINE.split())]

tmp = Path(tempfile.mkdtemp())
style = load_style_bible("science")

# --- structural: the ASS itself
builder = FFmpegBuilder(style, "tiktok")
for mode in ("word", "sentence", "karaoke"):
    size = builder._font_size_for(mode)
    budget = builder._chars_per_line(size)
    ass = tmp / f"{mode}.ass"
    builder.build_ass(
        [SceneInput(image_path="i.png", audio_path="a.wav",
                    caption_text=LONG_LINE, duration=6.0,
                    transition="crossfade", caption_position="center",
                    word_timestamps=WORDS)],
        [6.0], ass, starts=[0.0], caption_mode=mode,
    )
    body = ass.read_text(encoding="utf-8")
    check(f"{mode}: wraps long lines",
          "WrapStyle: 0" in body, "WrapStyle: 2 means no wrapping")

    events = [l for l in body.splitlines()
              if l.startswith("Dialogue") and "\\p1" not in l]
    # \p1 marks a progress-line event: one vector rectangle per clause that
    # draws itself under the caption. It carries no caption text, so it is not
    # one of the captions being measured here.
    check(f"{mode}: has events", bool(events), f"{len(events)} events")
    # The Dialogue line ends with ",,0,0,0,,<text>"; rsplit on ",," is the
    # only safe way to get the text, since the style name may contain commas.
    texts = [l.rsplit(",,", 1)[-1] for l in events]
    # Undo the karaoke colour tags before measuring the text.
    import re
    clean = [re.sub(r"\{\\[^}]*\}", "", t) for t in texts]
    widest_row = max(
        ((len(part), part) for t in clean for part in t.split("\\N")),
        default=(0, ""),
    )
    widest = widest_row[0]
    check(f"{mode}: longest line fits the column", widest <= budget,
          f"{widest} chars vs {budget} allowed at {size}px :: {widest_row[1][:70]!r}")
    rows = max((len(t.split("\\N")) for t in clean), default=0)
    check(f"{mode}: block is not taller than the cap",
          rows <= builder.config.max_caption_lines, f"{rows} lines")

# --- measured: render a frame and look at the pixels
frame = tmp / "frame.png"
# bottom is the new default position, so that is what gets measured.
position = sys.argv[1] if len(sys.argv) > 1 else "lower_third"
for mode in ("karaoke", "sentence"):
    video = tmp / f"{mode}.mp4"
    # A still PNG, because the render feeds images through `-loop 1`.
    ffmpeg("-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1",
           "-frames:v", "1", str(tmp / "bg.png"))
    ffmpeg("-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=3",
           "-c:a", "aac", str(tmp / "silence.m4a"))
    b = FFmpegBuilder(style, "tiktok")
    b.render([SceneInput(image_path=str(tmp / "bg.png"),
                         audio_path=str(tmp / "silence.m4a"),
                         caption_text=LONG_LINE, duration=3.0,
                         transition="crossfade", caption_position=position,
                         word_timestamps=[dict(w, start=w["start"] * 0.5,
                                               end=w["end"] * 0.5) for w in WORDS])],
             str(video), caption_mode=mode)
    check(f"{mode}: rendered", video.exists() and video.stat().st_size > 0,
          f"{video.stat().st_size // 1024} KB" if video.exists() else "missing")

    ffmpeg("-y", "-ss", "1.2", "-i", str(video), "-frames:v", "1", str(frame))
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(frame),
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True)
    data = raw.stdout
    width, height = 1080, 1920
    if len(data) < width * height:
        check(f"{mode}: frame readable", False, f"{len(data)} bytes")
        continue
    brightest = {}
    for y in range(height):
        row = data[y * width:(y + 1) * width]
        # Captions are white on black, so a mean over 24 rows is enough to
        # find where any text is.
        for x in range(0, width, 1):
            v = row[x]
            if v > 120:
                brightest.setdefault(x, 0)
                brightest[x] += 1
    lit_rows = []
    for y in range(height):
        row = data[y * width:(y + 1) * width]
        if max(row) > 120:
            lit_rows.append(y)
    if not brightest or not lit_rows:
        check(f"{mode}: text found in frame", False, "no bright pixels")
        continue
    top, bottom = min(lit_rows), max(lit_rows)
    check(f"{mode}: text found in frame", True,
          f"rows {top}-{bottom} of {height}")
    left, right = min(brightest), max(brightest)
    check(f"{mode}: text stays off the left edge", left >= 4, f"leftmost lit px {left}")
    check(f"{mode}: text stays off the right edge", right <= width - 5,
          f"rightmost lit px {right}")
    check(f"{mode}: text stays inside the platform safe zone",
          left >= 75 and right <= width - 75,
          f"text spans {left}-{right} of {width}, safe zone is 75-{width - 75}")
    check(f"{mode}: text spans a sane width", right - left < width - 8,
          f"text block is {right - left}px wide of {width}")
    if position == "lower_third":
        # Bottom captions must sit low, and above the platform UI (the safe
        # zone puts 280px at the bottom of the frame).
        check(f"{mode}: bottom captions sit in the lower half",
              top > height * 0.5, f"first lit row {top} of {height}")
        check(f"{mode}: bottom captions clear the platform UI",
              bottom <= height - 150, f"last lit row {bottom} of {height}")

# --- a long comma-joined line is never one block, and no words are lost
#
# The assertion used to be "one segment per comma". That was a proxy for "never
# a giant block", and it stopped being true the moment a caption was allowed to
# be a single row: a clause that does not fit one line is now shown as
# successive captions rather than wrapped, so there are more of them than there
# are commas. What still has to hold is the row budget, no words lost, and
# each caption timed to its own words.
CLAUSE_LINE = (
    "Your brain rebuilds its memories every single night, while you sleep, "
    "folding the day's noise into something smaller, and by morning it feels "
    "like your own life"
)
CLAUSE_WORDS = [{"word": w, "start": round(i * 0.22, 2), "end": round((i + 1) * 0.22, 2)}
                for i, w in enumerate(CLAUSE_LINE.split())]
clause_scene = SceneInput(
    image_path="i.png", audio_path="a.wav", caption_text=CLAUSE_LINE,
    duration=len(CLAUSE_WORDS) * 0.22, transition="crossfade",
    caption_position="lower_third", word_timestamps=CLAUSE_WORDS,
)
import re as _re

budget = builder.config.max_caption_lines
for mode in ("sentence", "karaoke"):
    ass = tmp / f"clauses_{mode}.ass"
    builder.build_ass([clause_scene], [clause_scene.duration], ass,
                      starts=[0.0], caption_mode=mode)
    events = [l for l in ass.read_text(encoding="utf-8").splitlines()
              if l.startswith("Dialogue") and "\\p1" not in l]
    texts = [_re.sub(r"\{\\[^}]*\}", "", l.rsplit(",,", 1)[-1]) for l in events]
    tallest = max(len(t.split("\\N")) for t in texts)
    check(f"{mode}: no caption is taller than the row budget",
          tallest <= budget, f"tallest {tallest}, budget {budget}")
    check(f"{mode}: far shorter than the whole line",
          max(len(p) for t in texts for p in t.split("\\N")) < len(CLAUSE_LINE) // 2,
          f"widest row {max(len(p) for t in texts for p in t.split(chr(92) + 'N'))} chars "
          f"vs {len(CLAUSE_LINE)} in one block")
    check(f"{mode}: segments carry no comma", all("," not in t for t in texts))
    # A clause is never merged with the next one, so there can never be fewer
    # captions than clauses -- only more, where one clause needed a second row.
    check(f"{mode}: at least one caption per clause",
          len(texts) >= CLAUSE_LINE.count(",") + 1,
          f"{len(texts)} captions for {CLAUSE_LINE.count(',')} commas")
    if mode == "sentence":
        joined = " ".join(texts).replace("\\N", " ")
        check("no words lost in the split",
              joined.split() == CLAUSE_LINE.replace(",", " ").split())
        # each segment is timed to the words it covers, not the whole scene
        starts = [l.split(",")[1] for l in events]
        check("segments advance over time", len(set(starts)) == len(texts),
              f"{len(set(starts))} distinct start times for {len(texts)} captions")
    else:
        # Karaoke redraws the whole line once per word to tint the spoken one,
        # so the words cannot simply be summed. What has to hold is that the
        # distinct captions between them cover the line.
        distinct = list(dict.fromkeys(texts))
        joined = " ".join(distinct).replace("\\N", " ")
        check("every word is shown across the distinct captions",
              joined.split() == CLAUSE_LINE.replace(",", " ").split(),
              f"{len(distinct)} distinct captions")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL CAPTION-VIEWPORT CHECKS PASSED")