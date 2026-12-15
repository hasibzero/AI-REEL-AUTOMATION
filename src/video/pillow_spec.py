"""The visual spec in Python: the same vocabulary the script model writes.

`remotion_pure` reads this from TypeScript (utils/visualSpec.ts). The Pillow
engine needs the same contract in Python, so a scene composed once renders
identically whichever engine draws it. Anything not in the vocabulary falls
back the same way it does there, so one odd element costs that element and
not the reel.
"""

from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

SHAPES = ("circle", "ring", "rect", "bar", "line", "blob", "dot", "arc",
          "triangle", "text", "icon")

MOTIONS = ("none", "pulse", "spin", "drift", "grow", "count", "sweep", "bob",
           "expand", "fadeIn", "orbit", "fill")

COLORS = ("accent", "primary", "secondary", "muted")

SPREADS = ("horizontal", "vertical", "circle", "arc", "grid", "diagonal")

GLYPHS = ("heart", "bulb", "drop", "star", "clock", "book", "phone", "gate",
          "leaf", "bolt")

TEXT_SIZES = ("xs", "sm", "lg", "hero")

_SHAPE_SET = set(SHAPES)
_MOTION_SET = set(MOTIONS)
_COLOR_SET = set(COLORS)
_SPREAD_SET = set(SPREADS)
_GLYPH_SET = set(GLYPHS)
_TEXT_SIZE_SET = set(TEXT_SIZES)
_BG_TYPES = set(("solid", "gradient", "radial"))

# Kinds whose visual is meaningless without a number, matching the router in
# ScriptSceneViz.tsx.
NEEDS_VALUE = frozenset({"stat", "span", "count", "compare"})


@dataclass
class Element:
    shape: str = "circle"
    text: Optional[str] = None
    glyph: Optional[str] = None
    x: float = 0.5
    y: float = 0.5
    size: float = 0.12
    w: Optional[float] = None
    h: Optional[float] = None
    angle: Optional[float] = None
    thickness: Optional[float] = None
    opacity: float = 0.85
    color: str = "accent"
    count: int = 1
    spread: str = "circle"
    motion: str = "none"
    speed: float = 1.0
    delay: float = 0.0
    value: Optional[float] = None
    progress: Optional[float] = None
    text_size: Optional[str] = None


@dataclass
class Background:
    type: str = "gradient"
    hue: float = 220.0
    color: Optional[str] = None


@dataclass
class VisualSpec:
    background: Background = field(default_factory=Background)
    elements: List[Element] = field(default_factory=list)


EMPTY_SPEC = VisualSpec()


def _num(value: Any, fallback: float, lo: float, hi: float) -> float:
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return fallback
    if not isinstance(value, (int, float)) or value != value:  # NaN
        return fallback
    return max(lo, min(hi, float(value)))


def _opt_num(value: Any, lo: float, hi: float) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or value != value:
        return None
    return max(lo, min(hi, float(value)))


def _str(value: Any, allowed: set, fallback: str) -> str:
    if isinstance(value, str) and value.strip() in allowed:
        return value.strip()
    return fallback


def parse_element(raw: Any) -> Optional[Element]:
    if not isinstance(raw, dict):
        return None
    # An unknown shape means the model named something no renderer can draw.
    # It falls back to a circle rather than being dropped, so the scene keeps
    # the position and motion it asked for instead of gaining a gap.
    el = Element(
        shape=_str(raw.get("shape"), _SHAPE_SET, "circle"),
        x=_num(raw.get("x"), 0.5, -0.2, 1.2),
        y=_num(raw.get("y"), 0.5, -0.2, 1.2),
        size=_num(raw.get("size"), 0.12, 0.01, 0.9),
        opacity=_num(raw.get("opacity"), 0.85, 0.0, 1.0),
        color=_str(raw.get("color"), _COLOR_SET, "accent"),
        count=int(_num(raw.get("count"), 1, 1, 12)),
        spread=_str(raw.get("spread"), _SPREAD_SET, "circle"),
        motion=_str(raw.get("motion"), _MOTION_SET, "none"),
        speed=_num(raw.get("speed"), 1.0, 0.1, 3.0),
        delay=_num(raw.get("delay"), 0.0, 0.0, 2.0),
    )
    el.w = _opt_num(raw.get("w"), 0.01, 1.0)
    el.h = _opt_num(raw.get("h"), 0.005, 1.0)
    el.angle = _opt_num(raw.get("angle"), 0.0, 360.0)
    el.thickness = _opt_num(raw.get("thickness"), 0.002, 0.08)
    el.value = _opt_num(raw.get("value"), 0.0, 1e9)
    el.progress = _opt_num(raw.get("progress"), 0.0, 1.0)
    if isinstance(raw.get("text"), str):
        el.text = raw["text"][:24]
    if isinstance(raw.get("glyph"), str) and raw["glyph"] in _GLYPH_SET:
        el.glyph = raw["glyph"]
    if isinstance(raw.get("textSize"), str) and raw["textSize"] in _TEXT_SIZE_SET:
        el.text_size = raw["textSize"]
    return el


def parse_visual_spec(raw: Any) -> VisualSpec:
    """Whatever the script model produced, as a renderable spec.

    Tolerant by design: every unknown value falls back, so a bad scene costs
    that scene and never the reel.
    """
    if not isinstance(raw, dict):
        return EMPTY_SPEC
    bg_raw = raw.get("background")
    bg = Background()
    if isinstance(bg_raw, dict):
        bg.type = _str(bg_raw.get("type"), _BG_TYPES, "gradient")
        bg.hue = _num(bg_raw.get("hue"), 220.0, 0.0, 360.0)
        if isinstance(bg_raw.get("color"), str) and bg_raw["color"] in _COLOR_SET:
            bg.color = bg_raw["color"]

    raw_elements = raw.get("elements")
    elements: List[Element] = []
    if isinstance(raw_elements, list):
        for item in raw_elements:
            el = parse_element(item)
            if el is not None:
                elements.append(el)
            if len(elements) >= 10:
                break
    return VisualSpec(background=bg, elements=elements)


def spec_has_content(spec: VisualSpec) -> bool:
    return bool(spec.elements)
