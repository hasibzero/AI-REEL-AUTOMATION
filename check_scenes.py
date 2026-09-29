"""Ad-hoc: scene-count rules, dedupe on merge, and short-script handling.

Usage: venv\Scripts\python.exe check_scenes.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.llm.models import (
    MAX_SCENES,
    MIN_SCENES,
    content_words,
    merge_scenes,
    normalize_package,
    scene_gap,
    visual_is_unrelated,
)

print(f"required minimum: {MIN_SCENES} scenes (max {MAX_SCENES})")

print("\n--- a 5 scene script is short, not padded with clones ---")
five = normalize_package({"scenes": [
    {"visual_prompt": f"A distinct sculptural scene number {i} with marble and bronze",
     "narration": f"This is the fifth unique line about topic number {i}."}
    for i in range(1, 6)
]})
print(f"scenes={len(five.scenes)} gap={scene_gap(five)}")
print("no duplicated lines:",
      len({s.narration for s in five.scenes}) == len(five.scenes))

print("\n--- merge_scenes grows the script and drops a repeat ---")
extra = [
    {"visual_prompt": "A cracked stone compass with a needle of frozen light, macro",
     "narration": "The sixth line adds a new idea about direction."},
    # a deliberate repeat of line 3 - must be discarded
    {"visual_prompt": "Another marble sculpture with bronze inlay, macro",
     "narration": "This is the third unique line about topic number 3."},
]
merge_scenes(five, extra)
print(f"scenes={len(five.scenes)} gap={scene_gap(five)}")
print("no duplicated lines:",
      len({s.narration for s in five.scenes}) == len(five.scenes))
print("scene numbers contiguous:",
      [s.scene_number for s in five.scenes] == list(range(1, len(five.scenes) + 1)))

print("\n--- reaching the minimum closes the gap ---")
while scene_gap(five):
    merge_scenes(five, [{
        "visual_prompt": f"An unusual object study number {len(five.scenes) + 1}, stone and glass",
        "narration": f"Extra beat {len(five.scenes) + 1} says something completely new.",
    }])
print(f"scenes={len(five.scenes)} gap={scene_gap(five)}")
