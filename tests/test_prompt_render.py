"""The prompt template must still render, with every block intact.

The continuity, no-slop and grammar sections are additive text inside a
Jinja-ish template that is string-substituted. A stray brace or a broken
frontmatter split would silently drop rules the model needs, so this renders
it the way the worker does and checks the sections survive.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path("H:/AI REEL")))

import re
from src.queue.worker import PipelineWorker

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


wk = PipelineWorker.__new__(PipelineWorker)
system, user = wk._load_prompt_parts(
    "master_pipeline.md",
    niche="science",
    topic="Elephants hear rain forty kilometres away",
    platforms=["tiktok", "youtube_shorts", "instagram_reels"],
    style_bible_summary="Visual Identity (Surreal Conceptual Fine Art)",
    visual_style_block="Surrealism, oil-like render",
    visual_example="A cracked marble hourglass with ash instead of sand")

check("system prompt rendered", len(system) > 500, f"({len(system)} chars)")
check("user prompt rendered", len(user) > 500, f"({len(user)} chars)")
check("every placeholder was substituted", "{{" not in system + user,
      ([m for m in re.findall(r"\{\{[^}]+\}\}", system + user)] or "none left")[:2])

print()
for marker in ("CONTINUITY", "NO SLOP", "GRAMMAR", "VISUAL SPEC",
               "PRE-OUTPUT VERIFICATION", "MODEL-SPECIFIC"):
    check("{} survived".format(marker), marker in system or marker in user)

raw = Path("H:/AI REEL/src/llm/prompts/master_pipeline.md").read_text(encoding="utf-8")
print()
check("the template still has YAML frontmatter", raw.lstrip().startswith("---"))
check("the template is valid length", len(raw) > 5000, f"({len(raw)} chars)")

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
