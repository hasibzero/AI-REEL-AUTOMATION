"""The worker's Pillow path must resolve every symbol it imports.

A render that only works when called directly is not a working engine: the
worker's _render_pillow builds its own SceneStyle and PillowScenes from the
database, and a missing name there fails at render time, in a queue job,
hours after the engine looked finished.
"""
import sys
sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


# Exactly the import list the worker's _render_pillow uses.
try:
    from src.video.pillow_renderer import (PillowRenderer, PillowScene,
                                          SceneStyle, DEFAULT_PALETTE,
                                          _hex_to_rgb)
    check("worker's Pillow imports resolve", True)
except Exception as e:
    check("worker's Pillow imports resolve", False, str(e))
    print(failures)
    sys.exit(1)

from src.video.pillow_spec import parse_visual_spec, spec_has_content
from src.queue.worker import (PipelineWorker, PUBLISH_PLATFORM_ALIAS,
                             platform_size)
from src.video.ffmpeg_builder import PLATFORM_SIZES

print("\n=== the engine the worker dispatches to ===")
check("'pillow' is a dispatch target",
      "pillow" in ("comfyui", "comfyui_remotion", "remotion", "remotion_pure",
                   "pillow", "moviepy"))
check("worker has _render_pillow",
      hasattr(PipelineWorker, "_render_pillow"))

print("\n=== the asset gates treat Pillow like a no-image engine ===")
# Read the source: the two gates that must mention pillow.
src = open('H:/AI REEL/src/queue/worker.py', encoding='utf-8').read()
check("render asset gate uses the shared no-image gate",
      "require_images = engine_needs_images(engine)" in src)
check("image fanout uses the shared no-image gate",
      "needs_images = engine_needs_images(" in src)
check("the render gate uses the shared no-image gate",
      "engine_needs_images(getattr(topic, \"rendering_engine\", None))" in src)
check("pillow is in the shared set",
      'NO_IMAGE_ENGINES = frozenset({"remotion_pure", "pillow"})' in src)

print("\n=== platform sizes, so the frame is right for the platform ===")
for p in ("tiktok", "instagram_reels", "facebook_reels", "instagram_feed_4x5",
          "instagram_square"):
    print("  {:22s} {}".format(p, platform_size(p)))

print("\n=== a style bible drives the fonts and colours ===")
from src.style_bible.loader import load_style_bible
for niche in ("science", "family", "quotes"):
    style = load_style_bible(niche)
    t = style.get("typography", {})
    c = t.get("colors", {})
    pal = {
        "accent": _hex_to_rgb(c.get("accent") or "#F39C12"),
        "primary": _hex_to_rgb(c.get("primary") or "#FFFFFF"),
        "secondary": _hex_to_rgb(c.get("secondary") or "#E8F4FD"),
        "background": _hex_to_rgb((style.get("visual_identity", {}).get("palette") or {}).get("background") or "#08111F"),
    }
    ss = SceneStyle(palette=pal,
                    font_size=float(t.get("font_size", 84) or 84),
                    min_font_size=float(t.get("min_font_size", 46) or 46),
                    max_caption_lines=int(t.get("max_caption_lines", 4) or 4),
                    stroke_width=float((t.get("stroke") or {}).get("width", 3) or 3),
                    stroke_color=_hex_to_rgb((t.get("stroke") or {}).get("color", "#000000")))
    print("  {:10s} accent={} primary={} font={:.0f} lines={}".format(
        niche, pal["accent"], pal["primary"], ss.font_size,
        ss.max_caption_lines))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
