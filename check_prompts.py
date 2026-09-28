"""Ad-hoc checks for the profile budgets and the narration/image relevance test.

Usage: venv\Scripts\python.exe check_prompts.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.image_gen.profiles import resolve_profile
from src.llm.models import content_words, visual_is_unrelated
from src.style_bible.loader import build_comfy_prompt, load_style_bible

print("--- generation profiles (9:16) ---")
for quality in ("fast", "balanced", "high_detail", "bogus"):
    p = resolve_profile(["tiktok", "youtube_shorts"], quality)
    print(f"{quality:12} {p['width']}x{p['height']} steps={p['steps']:2} "
          f"{p['megapixels']:>4} MP  ~{p['est_seconds']}s")

print("\n--- narration vs image prompt ---")
cases = [
    ("Our brains process time in a linear way",
     "A ceramic sphere suspended in mid-air, surrounded by a halo of light, "
     "macro detail of glaze and stone grain, deep negative space"),
    ("But what really happens in our brains?",
     "A fractured glass sculpture of a human brain, neurons turning into golden "
     "rivers flowing into cracked porcelain vessels"),
    ("Follow us for more science shorts",
     "A delicate ceramic clockwork mechanism with swirling clouds of smoke"),
]
for narration, visual in cases:
    shared = sorted(content_words(narration) & content_words(visual))
    print(f"shared={shared} unrelated={visual_is_unrelated(narration, visual)} "
          f"| {narration[:40]}")

print("\n--- final ComfyUI prompt keeps the spoken line ---")
style = load_style_bible("science")
positive, _ = build_comfy_prompt(
    "A fractured marble sculpture, chiaroscuro lighting", style,
    scene_text="But what really happens in our brains?",
)
print(positive[:200])
