"""Caption position must reach every engine, and box on the active word.

The box already exists on all of them -- ASS draws it with \\3c/\\3a at
BorderStyle 3, and the Remotion and Pillow renderers draw a rounded rect --
so this checks the position instead, which is the setting that was only
offered at topic creation and never on the topic page.
"""
import sys
sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


print("=== the position override, for every setting ===")
from src.queue.worker import CAPTION_OVERRIDE
for setting, expect in [("top", "upper_third"), ("middle", "center"),
                        ("bottom", "lower_third"),
                        ("mixed", None),      # AI-varied: no override
                        (None, None)]:
    got = CAPTION_OVERRIDE.get(setting or "mixed")
    check("{!r} -> {!r}".format(setting, got), got == expect)
check("default (unset) keeps the per-scene choice",
      CAPTION_OVERRIDE.get("mixed") is None)

print("\n=== each renderer path applies the override ===")
src = open('H:/AI REEL/src/queue/worker.py', encoding='utf-8').read()
check("the Remotion package reads the override",
      'override = CAPTION_OVERRIDE.get(\n            getattr(topic, "caption_position", "mixed") or "mixed")' in src)
check("the Remotion publish path reads it too",
      src.count('CAPTION_OVERRIDE.get(') >= 2,
      "({} uses)".format(src.count('CAPTION_OVERRIDE.get(')))
check("the Pillow path reads the override",
      'caption_position=override or s.caption_position or "center"' in src)

print("\n=== the box on the active word, in the FFmpeg path ===")
from src.video.ffmpeg_builder import RenderConfig
cfg = RenderConfig()
check("the box defaults on", cfg.active_word_box is True)
check("the box has a colour", isinstance(cfg.active_word_box_color, str)
      and cfg.active_word_box_color.startswith("&H"))
check("the box has padding", cfg.active_word_box_padding > 0)
from src.video.ffmpeg_builder import FFmpegBuilder

class _T:
    caption_position = "top"
    niche = "science"

tokens = ["Venus", "takes", "243", "days"]
# A real instance: _highlight ends on self._rejoin, so a stub self will not do.
from src.style_bible.loader import load_style_bible
builder = FFmpegBuilder(load_style_bible("science"), "tiktok")
rows = [["Venus", "takes", "243", "days"]]
marked = builder._highlight(tokens, 2, rows, cfg)
check("the active word carries the panel tag", "\\3c" in marked)
check("the panel alpha is applied", "\\3a&H" in marked)
check("the alpha resets after the word", "\\3a&HFF" in marked)
check("only the active word is tagged", marked.count("{") == 2,
      f"(was {marked.count('{')})")
print("   ", marked)

print("\n=== the API accepts the setting the UI now sends ===")
import sqlite3
c = sqlite3.connect('H:/AI REEL/data/topics.db')
api = open('H:/AI REEL/web_ui/backend/app/main.py', encoding='utf-8').read()
check("settings model accepts caption_position",
      "caption_position: Optional[str] = None" in api)
check("update validates ", 
      'caption_position not in ("top", "middle", "bottom", "mixed")' in api
      or 'caption_position not in ("top", "middle", "bottom", "mixed")' in api)

print("\n=== the UI offers it on the topic page ===")
ui = open('H:/AI REEL/web_ui/frontend/src/pages/TopicDetail.tsx',
          encoding='utf-8').read()
check("TopicDetail has a Position selector", "CAPTION_OPTIONS.map" in ui)
check("the Position selector saves through the settings API",
      "topicsApi.updateSettings(topic.id, { caption_position })" in ui)
check("it is available on a done topic too (canChangeEngine)",
      "{canChangeEngine && (" in ui)

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
