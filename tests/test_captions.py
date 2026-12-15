"""Caption segmentation: one sentence per block, commas split, timed to speech."""
import sys
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


style = {"typography": {"fonts": {"primary": "Space Grotesk"}, "font_size": 96,
                        "colors": {"accent": "#F39C12"}},
         "platform_adjustments": {"tiktok": {"safe_zone": {
             "top": 150, "bottom": 250, "left": 80, "right": 80}}}}
b = FFmpegBuilder(style, "tiktok")


def timed(words, start=0.0, step=0.4):
    return [{"start": round(start + i * step, 2), "end": round(start + (i + 1) * step, 2),
             "word": w} for i, w in enumerate(words)]


# 1. Two sentences, matching timings -> two segments, none holding 2 sentences.
nar = "A black hole is not a place you visit. It is a place where visiting ends forever."
words = timed(nar.split())
segs = b._segment_by_clause(nar, [{"start": w["start"], "end": w["end"], "text": w["word"]}
                                  for w in words], 96, 99)
check("two sentences -> two segments", len(segs) == 2, f"got {len(segs)}")
check("no segment holds 2 sentences",
      all(s["text"].count(".") <= 1 for s in segs), [s["text"] for s in segs])
check("timed to speech", segs[0]["end"] <= segs[1]["start"] and segs[0]["start"] == 0.0)

# 2. Comma clauses still split.
nar2 = "Gravity outruns light itself, a boundary no signal ever crosses"
words2 = timed(nar2.split())
segs2 = b._segment_by_clause(nar2, [{"start": w["start"], "end": w["end"], "text": w["word"]}
                                    for w in words2], 96, 99)
check("comma splits", len(segs2) == 2, [s["text"] for s in segs2])
check("no dangling comma", all(not s["text"].rstrip().endswith(",") for s in segs2))

# 3. Whisper mismatch fallback: narration punctuated, timed words bare + short.
nar3 = "Time flies fast. Brains keep ticking."
bare = timed(["Time", "flies", "fast", "Brains", "keep", "ticking"])
segs3 = b._segment_by_clause(nar3, [{"start": w["start"], "end": w["end"], "text": w["word"]}
                                    for w in bare], 96, 99)
check("mismatch still splits sentences", len(segs3) == 2, [s["text"] for s in segs3])
check("fallback keeps true timings",
      segs3[0]["start"] == 0.0 and segs3[1]["end"] == round(6 * 0.4, 2))

# 4. Guards: abbreviations and decimals don't split.
check("no break on e.g.", not b._is_clause_break("e.g."))
check("no break on decimal", not b._is_clause_break("3.5"))
check("break on question", b._is_clause_break("really?"))
check("break on exclaim", b._is_clause_break("Wow!"))

# 5. Single short line stays one segment (wrapping is display-level only).
words5 = [{"start": i * 0.4, "end": (i + 1) * 0.4, "text": w}
          for i, w in enumerate(["Octopuses", "have", "three", "hearts"])]
segs5 = b._segment_by_clause("Octopuses have three hearts", words5, 96, 99)
check("single line stays whole",
      len(segs5) == 1 and segs5[0]["text"].replace("\\N", " ") == "Octopuses have three hearts")

# Fade behavior: smooth swaps, clamped on short flashes.
check("fade tag full", FFmpegBuilder._fade_tag(0.0, 4.0, 120) == "{\\fad(120,120)}")
check("fade clamped to third", FFmpegBuilder._fade_tag(0.0, 0.3, 120) == "{\\fad(100,100)}")
check("fade empty on zero span", FFmpegBuilder._fade_tag(1.0, 1.0, 120) == "")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL CAPTION CHECKS PASSED")
