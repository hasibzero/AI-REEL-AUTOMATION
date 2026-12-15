"""Caption typography: the style bible owns size, weight, face and tracking.

These fields used to be ignored. The ASS style line set Bold unconditionally,
so every caption was drawn bold whatever the bible asked for, and the outline
was a fixed constant even though every bible carries a stroke block. A bible
can now pick a weight-specific font file, which is the only way a light cut of
a family that ships one file per weight can be loaded at all.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

import yaml

from src.video.ffmpeg_builder import FFmpegBuilder, SceneInput

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


REPO = Path("H:/AI REEL")
FONTS = REPO / "fonts"


def bible_face(typo) -> str:
    """The file a typography block asks for, named or derived."""
    named = typo.get("font_file")
    if named:
        return named
    base = str(typo.get("fonts", {}).get("primary", "Space Grotesk")).replace(" ", "")
    return f"{base}-Bold.ttf"


def bible(**typo):
    base = {"fonts": {"primary": "Space Grotesk"}, "font_size": 72,
            "colors": {"accent": "#F39C12"}}
    base.update(typo)
    return {"typography": base,
            "platform_adjustments": {"tiktok": {"safe_zone": {
                "top": 150, "bottom": 250, "left": 80, "right": 80}}}}


def ass_styles(builder, mode="sentence"):
    scene = SceneInput(
        image_path="", audio_path="", caption_text="Some men are strong.",
        duration=3.0, transition="crossfade", caption_position="center",
        word_timestamps=[{"start": i * 0.3, "end": (i + 1) * 0.3, "word": w}
                        for i, w in enumerate("Some men are strong.".split())])
    tmp = Path(tempfile.mkdtemp())
    path = builder.build_ass([scene], [3.0], tmp / "c.ass", starts=[0.0],
                             caption_mode=mode)
    return [l for l in path.read_text(encoding="utf-8").splitlines()
            if l.startswith("Style:")]


def fields(style_line):
    """Style: Name,Font,Size,Primary,Secondary,Outline,Back,Bold,Italic,Under,
    Strike,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Align,..."""
    return style_line.split(":", 1)[1].split(",")


# 1. Every shipped bible is internally consistent: the font_file it names is
#    on disk, and the family it asks libass for is that file's real family.
for path in sorted(REPO.glob("style_bibles/*.yaml")):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    typo = data.get("typography", {})
    named = typo.get("font_file")
    check(f"{path.stem}: names a font file", bool(named), named)
    check(f"{path.stem}: font file exists", (FONTS / str(named)).exists(), named)
    b = FFmpegBuilder(data, "tiktok")
    check(f"{path.stem}: resolves that exact file",
          Path(b._font_file()).name == named, Path(b._font_file()).name)
    # The bound is 110, not 72. It exists to stop the RenderConfig default of
    # 96 leaking past the bible -- it was 72 because the bibles said 66, and the
    # captions were raised to 84 on request. What has to hold is that the bible
    # decides and the size stays inside the frame, not that it stays where it
    # was.
    check(f"{path.stem}: word size under the 110 that still fits",
          b._font_size_for("word") < 110, b._font_size_for("word"))
    check(f"{path.stem}: line size under the 74 that still fits",
          b._font_size_for("sentence") < 74, b._font_size_for("sentence"))
    # Not "is not bold": these bibles deliberately ask for bold, because
    # SpaceGrotesk-Bold.ttf is a Light cut and the smeared weight is the look
    # that was chosen. What has to hold is that the bible decides.
    typo = data.get("typography", {})
    declared = typo["bold"] if "bold" in typo else int(typo.get("weight") or 400) >= 600
    check(f"{path.stem}: bold comes from the bible", b.config.bold is declared,
          f"declared {declared}, got {b.config.bold}")
    check(f"{path.stem}: the face it names is the face it loads",
          Path(b._font_file()).name == Path(bible_face(typo)).name,
          Path(b._font_file()).name)

# 2. Bold follows the bible instead of being hardcoded on.
bold_bible = bible(bold=True)
check("bold: true is honoured", bold_bible and
      FFmpegBuilder(bold_bible, "tiktok").config.bold is True)
check("an unspecified weight defaults to regular, not smeared bold",
      FFmpegBuilder(bible(), "tiktok").config.bold is False)
f = fields(ass_styles(FFmpegBuilder(bible(bold=False), "tiktok"))[0])
check("ASS Bold field off for light bible", f[7] == "0", f"got {f[7]}")
f = fields(ass_styles(FFmpegBuilder(bible(bold=True), "tiktok"))[0])
check("ASS Bold field on for bold bible", f[7] == "-1", f"got {f[7]}")

# 3. Tracking and line sizing are per-bible, not constants.
b = FFmpegBuilder(bible(letter_spacing=4, line_font_scale=0.5, min_font_size=20,
                        font_size=80), "tiktok")
check("line scale from bible", b._font_size_for("sentence") == 40,
      b._font_size_for("sentence"))
check("min size floor from bible",
      FFmpegBuilder(bible(line_font_scale=0.1, min_font_size=30, font_size=80),
                    "tiktok")._font_size_for("sentence") == 30)
f = fields(ass_styles(b)[0])
check("ASS Spacing field set", f[13] == "4", f"got {f[13]}")
check("ASS Fontsize uses the bible size", f[2] == "80", f"got {f[2]}")

# 4. The stroke block reaches the renderer instead of only the LLM prompt.
check("stroke width honoured",
      FFmpegBuilder(bible(stroke={"width": 6, "color": "#000000AA"}),
                    "tiktok").config.outline_width == 6)
check("stroke absent keeps the default",
      FFmpegBuilder(bible(), "tiktok").config.outline_width == 3)
f = fields(ass_styles(FFmpegBuilder(bible(stroke={"width": 6}), "tiktok"))[0])
check("ASS Outline field set", f[16] == "6", f"got {f[16]}")

# 5. Weight drives bold, an explicit font_file names the cut, and a missing
#    family still fails loudly instead of rendering the wrong face.
check("weight 300 is not bold",
      FFmpegBuilder(bible(fonts={"primary": "Jost Light"}, weight=300),
                    "tiktok").config.bold is False)
check("weight 700 is bold",
      FFmpegBuilder(bible(weight=700), "tiktok").config.bold is True)
check("weight 400 is not bold",
      FFmpegBuilder(bible(weight=400), "tiktok").config.bold is False)
check("explicit bold overrides the weight",
      FFmpegBuilder(bible(weight=300, bold=True), "tiktok").config.bold is True)
# The family named here is deliberately one the pack cannot supply: the point is
# that font_file wins over the family lookup. The file it points at is one the
# project actually ships, so this cannot rot the way a check against a font that
# was later removed would.
SHIPPED = "SegoePrint-Bold.ttf"
b2 = FFmpegBuilder(bible(fonts={"primary": "Jost Light"}, weight=300,
                         font_file=SHIPPED), "tiktok")
b2.config.fonts_dir = str(FONTS)
check("explicit font_file resolves",
      Path(b2._font_file()).name == SHIPPED,
      Path(b2._font_file()).name)
b3 = FFmpegBuilder(bible(fonts={"primary": "Jost Light"}, weight=300,
                         font_file="NoSuchCut.ttf"), "tiktok")
b3.config.fonts_dir = str(FONTS)
check("a missing font_file warns and falls back, not silently wrong",
      Path(b3._font_file()).name.endswith(".ttf"))
b4 = FFmpegBuilder(bible(fonts={"primary": "No Such Face"}), "tiktok")
b4.config.fonts_dir = str(FONTS / "does-not-exist")
try:
    b4._font_file()
    check("missing family raises", False, "no error raised")
except FileNotFoundError as exc:
    check("missing family raises", "No Such Face" in str(exc))

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL TYPOGRAPHY CHECKS PASSED")
