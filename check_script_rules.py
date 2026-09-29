"""Ad-hoc: script length rules, scene count and the final prompt composition.

Usage: venv\Scripts\python.exe check_script_rules.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.llm.models import (
    MIN_LINE_WORDS,
    MIN_SCENES,
    MIN_SCRIPT_WORDS,
    merge_scenes,
    normalize_package,
    scene_gap,
    script_word_count,
    word_count,
)
from src.style_bible.loader import build_comfy_prompt, load_style_bible

print(f"rules: >= {MIN_SCENES} scenes, >= {MIN_SCRIPT_WORDS} words, "
      f"{MIN_LINE_WORDS}+ words per line\n")

print("--- a thin script is reported as short on both counts ---")
thin = normalize_package({"scenes": [
    {"visual_prompt": f"A distinct sculptural scene {i} in marble and bronze",
     "narration": "This is line number one."}
    for i in range(1, 6)
]})
print(f"scenes={len(thin.scenes)} scene_gap={scene_gap(thin)} "
      f"words={script_word_count(thin)} (needs {MIN_SCRIPT_WORDS})")
print("lines flagged for rewrite:",
      [s.scene_number for s in thin.scenes if word_count(s.narration) < MIN_LINE_WORDS])

print("\n--- filling it up closes both gaps ---")
merge_scenes(thin, [
    {"visual_prompt": f"An object study {i}, stone and glass, single hard light",
     "narration": "A full line of narration that actually explains the idea behind "
                  f"this particular beat of the story, number {i}."}
    for i in range(6, 12)
])
print(f"scenes={len(thin.scenes)} scene_gap={scene_gap(thin)} "
      f"words={script_word_count(thin)}")

print("\n--- prompts keep the AI's sentence, vector-cartoon terms are gone ---")
style = load_style_bible("science")
cases = [
    "A massive, glowing nebula with swirling clouds of gas and dust, representing "
    "the curvature of spacetime around a supermassive black hole, dramatic "
    "volumetric lighting, macro detail of texture and structure.",
    "A weathered stone clock tower with gears melting into a vortex, representing "
    "the distortion of time, dramatic chiaroscuro lighting, 8k, masterpiece.",
]
for case in cases:
    final, _ = build_comfy_prompt(case, style)
    print(f"\n  in : {case[:100]}")
    print(f"  out: {final}")
    for banned in ("vector", "cel shading", "cartoon", "infographic", "8k"):
        assert banned not in final.lower(), banned
    print("  (starts with the object:", final.split(".")[0][:60], ")")
