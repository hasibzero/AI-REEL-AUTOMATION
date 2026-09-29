"""Ad-hoc: show the exact positive prompts built from real scene wording.

Usage: venv\Scripts\python.exe check_prompts.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.image_gen.profiles import resolve_profile
from src.llm.models import content_words, visual_is_unrelated
from src.style_bible.loader import build_comfy_prompt, load_style_bible

print("--- generation profiles (9:16) ---")
for quality in ("fast", "balanced", "high_detail"):
    p = resolve_profile(["tiktok", "youtube_shorts"], quality)
    print(f"{quality:12} {p['width']}x{p['height']} steps={p['steps']:2} "
          f"{p['megapixels']:>4} MP  ~{p['est_seconds']}s")

style = load_style_bible("science")

print("\n--- narration vs image prompt ---")
cases = [
    ("Our brains process time in a linear way",
     "A ceramic sphere suspended in mid-air, surrounded by a halo of light, "
     "macro detail of glaze and stone grain, deep negative space"),
    ("But what really happens in our brains?",
     "A fractured glass sculpture of a human brain, neurons turning into golden "
     "rivers flowing into cracked porcelain vessels"),
]
for narration, visual in cases:
    shared = sorted(content_words(narration) & content_words(visual))
    print(f"shared={shared} unrelated={visual_is_unrelated(narration, visual)} "
          f"| {narration[:40]}")

print("\n--- prompts actually sent to ComfyUI ---")
scenes = [
    # What the 8B model actually produces, keyword soup and all.
    "A ceramic sphere suspended in mid-air, surrounded by a halo of light, "
    "macro detail of glaze and stone grain, deep negative space, 9:16 vertical, "
    "highly detailed, masterpiece, editorial illustration, museum installation",
    "A weathered stone hourglass filled with glowing blue-green sand, oxidized "
    "copper lattice surrounding it, macro detail of patina, dramatic low angle, "
    "4k, award winning, trending on artstation",
    "A cracked marble heart with veins of gold leaf, dramatic chiaroscuro "
    "lighting, macro close-up, fine art photography, 8k, hyperrealistic",
]
for scene in scenes:
    positive, _ = build_comfy_prompt(scene, style, scene_text="ignore me")
    print(f"\n  in : {scene[:70]}...")
    print(f"  out: {positive}")
    print(f"  words: {len(positive.split())}")

print("\n--- a hand-written prompt is never emptied ---")
manual, _ = build_comfy_prompt("irrelevant", style, manual_override="A lighthouse inside a glass bell jar")
print(" ", manual)
