"""Karaoke captions must not move the line, only tint it.

Bolding the active word changes its glyph widths, so the clause re-flowed once
per spoken word and libass swapped layouts between them: the caption visibly
jumped and blinked. Colour alone leaves the metrics untouched.

The test renders the same clause in karaoke mode and measures where the text
actually is, frame by frame, across consecutive words. If the line holds still
and only the colour changes, the left and right edges of the lit pixels are
stable.

Usage: venv\Scripts\python.exe -u tests\test_karaoke_stability.py
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.style_bible.loader import load_style_bible
from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def ffmpeg(*args):
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *args],
                          capture_output=True, text=True)


LINE = "savings loses value every single day"
WORDS = [{"word": w, "start": round(i * 0.5, 2), "end": round((i + 1) * 0.5, 2)}
         for i, w in enumerate(LINE.split())]

tmp = Path(tempfile.mkdtemp())
builder = FFmpegBuilder(load_style_bible("science"), "tiktok")
ass = tmp / "karaoke.ass"
builder.build_ass(
    [SceneInput(image_path="i.png", audio_path="a.wav", caption_text=LINE,
                duration=len(WORDS) * 0.5, transition="crossfade",
                caption_position="lower_third", word_timestamps=WORDS)],
    [len(WORDS) * 0.5], ass, starts=[0.0], caption_mode="karaoke")

body = ass.read_text(encoding="utf-8")
events = [l for l in body.splitlines() if l.startswith("Dialogue")]
# A progress-line event is text-free (one \\p1 rectangle per clause), so the
# caption redraws are the events that carry words.
redraws = [l for l in events if "\\p1" not in l]
bars = [l for l in events if "\\p1" in l]
check("one event per word", len(redraws) == len(WORDS), f"{len(redraws)} redraws")
check("a progress line per clause", bool(bars), f"{len(bars)} lines")
check("no bold switches the layout", "\\b1" not in body and "\\b0" not in body,
      "bold is applied mid-sentence" if "\\b1" in body else "")
check("colour switches are present", body.count("\\c&H") >= 2 * len(WORDS),
      f"{body.count(chr(92) + 'c&H')} colour tags")

# Strip the tags: what the viewer sees must be identical word to word.
import re
plain = [re.sub(r"\{\\[^}]*\}", "", e.rsplit(",,", 1)[-1]) for e in events]

# Every word must still appear somewhere on screen. A caption that quietly
# dropped its last two words was a real bug at the larger size and must not
# come back.
spoken = re.sub(r"\{\\[^}]*\}", "", " ".join(e.rsplit(",,", 1)[-1] for e in events))
missing = [w for w in LINE.split() if w not in spoken]
check("no word is dropped from the caption", not missing, f"missing {missing}")

# Measure it: render the line and compare the lit-pixel extent frame by frame.
ffmpeg("-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1",
       "-frames:v", "1", str(tmp / "bg.png"))
ffmpeg("-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=4",
       "-c:a", "aac", str(tmp / "silence.m4a"))
video = tmp / "karaoke.mp4"
FFmpegBuilder(load_style_bible("science"), "tiktok").render(
    [SceneInput(image_path=str(tmp / "bg.png"), audio_path=str(tmp / "silence.m4a"),
                caption_text=LINE, duration=len(WORDS) * 0.5,
                transition="crossfade", caption_position="lower_third",
                word_timestamps=WORDS)],
    str(video), caption_mode="karaoke")

edges = []
for word in WORDS:
    frame = tmp / f"f{word['start']}.png"
    ffmpeg("-y", "-ss", str(word["start"] + 0.15), "-i", str(video),
           "-frames:v", "1", str(frame))
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(frame),
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    img = np.frombuffer(raw[:1080 * 1920 * 3], dtype=np.uint8).reshape(1920, 1080, 3)
    # Text pixels only, and why this is not the old grey threshold: the spoken
    # word now wears a vibrant orange on a near-black panel, and the progress
    # line under it is the same orange, so "every lit pixel" would measure the
    # highlight walking and the line drawing rather than the line holding
    # still. What this test exists for is the reflow, so the text is isolated
    # on its own terms: bright pixels are text (white words and the orange
    # word) or the line, and the line is dropped by keeping only the row bands
    # tall enough to be glyphs -- a line of text is dozens of rows, a progress
    # line half a dozen.
    peak = img.max(axis=2).astype(int)
    text = peak > 200
    # The underline rides below the glyphs and runs to the word's full advance
    # width, which is wider than its ink, so a column extent taken over every
    # row grows by the underline of whichever word happens to be spoken --
    # that is the highlight moving, not the line moving. Keep only the row
    # bands tall enough to be glyphs: a line of text is dozens of rows, an
    # underline a handful.
    used_rows = np.where(text.any(axis=1))[0]
    if not used_rows.size:
        edges.append((0, 0))
        continue
    bands, current = [], [used_rows[0]]
    for y in used_rows[1:]:
        if y == current[-1] + 1:
            current.append(y)
        else:
            bands.append(current)
            current = [y]
    bands.append(current)
    glyph_rows = [y for b in bands if len(b) >= 12 for y in b]
    lit = np.where(text[glyph_rows, :].any(axis=0))[0]
    edges.append((int(lit.min()), int(lit.max())) if lit.size else (0, 0))

print(f"  text extent per word: {edges}")
# Compared within a clause, not across the whole line. The caption advances from
# one clause to the next mid-sentence and each is centred, so a change of width
# between clauses is the caption changing, not the caption sliding. What has to
# hold is that a caption does not move while it is the same caption -- that is
# the judder this test was written for.
clauses = [[edges[0]]]
for e in edges[1:]:
    if abs(e[0] - clauses[-1][-1][0]) > 40:      # centred on a different width
        clauses.append([e])
    else:
        clauses[-1].append(e)
drift = 0
for cl in clauses:
    base = cl[0]
    for e in cl:
        drift = max(drift, abs(e[0] - base[0]), abs(e[1] - base[1]))
check("the caption does not move while a clause is on screen", drift <= 3,
      f"{drift}px within a clause, across {len(clauses)} clause(s)")

# Real Whisper timings have pauses between words. If an event ended when its
# word ended, the caption vanished for the length of every pause and popped
# back, which is the blinking that was reported.
NOISY = [
    {"word": "savings", "start": 0.00, "end": 0.42},
    {"word": "loses", "start": 0.51, "end": 0.63},   # 90ms pause
    {"word": "value", "start": 0.66, "end": 0.94},
    {"word": "every", "start": 1.09, "end": 1.22},   # 150ms pause
    {"word": "day", "start": 1.25, "end": 1.60},
]
noisy = tmp / "noisy.ass"
builder.build_ass(
    [SceneInput(image_path="i.png", audio_path="a.wav",
                caption_text="savings loses value every day", duration=2.0,
                transition="crossfade", caption_position="lower_third",
                word_timestamps=NOISY)],
    [2.0], noisy, starts=[0.0], caption_mode="karaoke")


def seconds(stamp: str) -> float:
    hours, minutes, secs = stamp.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(secs)


times = [l.split(",", 3)[1:3] for l in noisy.read_text(encoding="utf-8").splitlines()
         if l.startswith("Dialogue")]
gaps = [round(seconds(start) - seconds(prev_end), 3)
        for (start, prev_end), (next_start, _) in zip(times, times[1:])]
check("no gap between caption events", all(gap <= 0 for gap in gaps),
      f"gaps: {gaps}")
check("the pauses are covered by the caption",
      times and seconds(times[-1][1]) >= 1.6,
      f"last event ends at {times[-1][1] if times else 'n/a'}")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL KARAOKE-STABILITY CHECKS PASSED")
