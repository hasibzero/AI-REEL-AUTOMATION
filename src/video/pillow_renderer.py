"""Pillow video renderer: draws every frame, then hands the stream to FFmpeg.

The engine is script-driven, the same contract `remotion_pure` uses. A scene's
`visual_spec` says which shapes it wants, where, in what colour, moving how;
this module draws exactly that, one frame at a time, and pipes the raw frames
straight into FFmpeg so nothing is ever written to disk.

Division of labour, which is what the engine is for:
  Pillow   shapes, glyphs, text and the captions
  NumPy    the animated background glow and the progress rings
  FFmpeg   the encode (NVENC on the RTX 3060, libx264 without it)

No ComfyUI: nothing here reads an image file, so a Pillow topic renders with
ComfyUI stopped.
"""
import logging
import math
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# The array work runs on the GPU when CuPy is present, which it is on this
# machine (CuPy 14.2). Pillow itself has no GPU path, so the split is:
# gradients, glow, rings and alpha compositing happen on the device, and a
# frame is copied to the host only when it is handed to Pillow as a buffer.
# That single copy per frame is the whole cost of the arrangement.
try:
    import cupy as _xp
    _HAS_GPU = True
except Exception:                                    # pragma: no cover
    _xp = np
    _HAS_GPU = False


def on_gpu() -> bool:
    return _HAS_GPU


def _host(array) -> np.ndarray:
    """A host (NumPy) array, from whichever device the work ran on."""
    if _HAS_GPU:
        return _xp.asnumpy(array)
    return array

from src.video.pillow_spec import (Background, Element, VisualSpec,
                                   parse_visual_spec, spec_has_content)
from src.utils.media import ffmpeg_exe

logger = logging.getLogger(__name__)

FONTS_DIR = Path("H:/AI REEL/fonts")

# Hex colours are what the style bibles and the spec both use, but Pillow
# wants tuples; this is the one place the conversion happens.
def _hex_to_rgb(value: str) -> Tuple[int, int, int]:
    h = (value or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (255, 255, 255)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def _rgba(color: Tuple[int, int, int], alpha: float) -> Tuple[int, int, int, int]:
    a = int(max(0, min(1, alpha)) * 255)
    return (color[0], color[1], color[2], a)


def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def seg(t: float, i: int, n: int) -> float:
    """Progress of item i of n, staggered so a set arrives in sequence."""
    w = 1 / max(1, n)
    return max(0.0, min(1.0, (t - i * w) / w))


def rand(seed: float) -> float:
    x = math.sin(seed * 12.9898) * 43758.5453
    return x - math.floor(x)


# ---------------------------------------------------------------------- fonts

_FONT_CACHE = {}


def _font(size_px: float, bold: bool = True) -> ImageFont.FreeTypeFont:
    key = (int(size_px), bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    names = (["verdana-bold.ttf", "verdanab.ttf", "verdana.ttf", "arialbd.ttf"]
             if bold else
             ["verdana.ttf", "arial.ttf"])
    font = ImageFont.load_default()
    for name in names:
        path = FONTS_DIR / name
        if path.is_file():
            try:
                font = ImageFont.truetype(str(path), max(6, int(size_px)))
                break
            except OSError:
                continue
    _FONT_CACHE[key] = font
    return font


# --------------------------------------------------------------------- glyphs

# A glyph is a list of closed polygons (or (points, closed) pairs) on a 0..100
# box, so the same drawing code serves both an outline and a fill. Keeping
# them as geometry rather than SVG keeps the engine dependency-free.
GLYPH_PATHS = {
    "heart": [((50, 86), (18, 58), (6, 42), (6, 27), (18, 5), (30, 5),
               (39, 11), (47, 15), (50, 19), (53, 15), (61, 11), (70, 5),
               (82, 5), (94, 27), (94, 42), (82, 58))],
    "bulb": [((50, 6), (76, 42), (76, 56), (66, 58), (62, 66), (38, 66),
              (34, 58), (24, 56), (24, 42))],
    "drop": [((50, 6), (74, 42), (74, 55), (26, 55), (26, 42))],
    "star": [((50, 6), (61, 38), (95, 38), (67, 57), (78, 90), (50, 69),
              (22, 90), (33, 57), (5, 38), (39, 38))],
    "clock": [((50, 6), (94, 6), (94, 94), (6, 94), (6, 6))],  # ring drawn as stroke
    "book": [((12, 12), (46, 18), (46, 88), (12, 82)),
             ((88, 12), (54, 18), (54, 88), (88, 82))],
    "phone": [((36, 6), (64, 6), (68, 94), (32, 94))],
    "gate": [],  # drawn as lines
    "leaf": [((88, 12), (50, 12), (16, 32), (12, 74), (54, 78), (88, 58))],
    "bolt": [((58, 4), (22, 54), (46, 54), (40, 96), (78, 42), (52, 42))],
}

# Line strokes for glyphs whose shape is strokes, not a filled outline.
GLYPH_LINES = {
    "gate": [((20, 20), (20, 90)), ((40, 20), (40, 90)), ((60, 20), (60, 90)),
             ((80, 20), (80, 90)), ((8, 20), (92, 20)), ((8, 80), (92, 80))],
    "clock": [((50, 22), (50, 52)), ((50, 52), (72, 64))],
}


def _draw_glyph(draw: ImageDraw.ImageDraw, glyph: str, box: Tuple[float, float, float, float],
                color: Tuple[int, int, int, int], scale: float = 1.0) -> None:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0

    def to_xy(pt) -> Tuple[float, float]:
        return (x0 + pt[0] / 100.0 * w, y0 + pt[1] / 100.0 * h)

    if glyph in GLYPH_LINES:
        for a, b in GLYPH_LINES[glyph]:
            draw.line([to_xy(a), to_xy(b)], fill=color,
                      width=max(2, int(0.06 * h * scale)))
        if glyph == "clock":
            r = min(w, h) * 0.47
            cx, cy = x0 + w / 2, y0 + h / 2
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color,
                         width=max(2, int(0.05 * h)))
    for pts in GLYPH_PATHS.get(glyph, []):
        draw.polygon([to_xy(p) for p in pts], fill=color)


# ------------------------------------------------------------------ placement

def placements(el: Element, width: int, height: int) -> List[Tuple[float, float]]:
    """Where the copies of an element sit, in pixels, from its spread."""
    n = el.count
    if n <= 1:
        return [(el.x * width, el.y * height)]
    out: List[Tuple[float, float]] = []
    cx, cy = el.x * width, el.y * height
    for i in range(n):
        f = i / (n - 1)
        if el.spread == "horizontal":
            span = min(width * 0.42, el.size * height * n * 0.16)
            out.append((cx + (f - 0.5) * span, cy))
        elif el.spread == "vertical":
            span = min(height * 0.42, el.size * height * n * 0.16)
            out.append((cx, cy + (f - 0.5) * span))
        elif el.spread == "diagonal":
            out.append((cx + (f - 0.5) * width * 0.24,
                        cy + (f - 0.5) * height * 0.16))
        elif el.spread == "grid":
            cols = max(1, int(math.sqrt(n)))
            rows = max(1, math.ceil(n / cols))
            r_idx = i // cols
            c_idx = i % cols
            fx = (c_idx / (cols - 1) - 0.5) if cols > 1 else 0.0
            fy = (r_idx / (rows - 1) - 0.5) if rows > 1 else 0.0
            out.append((cx + fx * width * 0.4, cy + fy * height * 0.3))
        elif el.spread == "arc":
            a = math.pi * (0.15 + 0.7 * f)
            r = min(width, height) * el.size * 1.6
            out.append((cx - math.cos(a) * r, cy - math.sin(a) * r))
        else:  # circle
            a = f * math.pi * 2 - math.pi / 2
            r = min(width, height) * el.size * 0.9
            out.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    return out


# -------------------------------------------------------------------- palette

Palette = dict


@dataclass
class SceneStyle:
    """Render-time look: the niche palette plus the typography it draws with."""
    palette: Palette
    font_size: float = 84.0
    line_font_scale: float = 0.7
    min_font_size: float = 46.0
    caption_width: float = 0.815      # fraction of frame width
    max_caption_lines: int = 4
    stroke_width: float = 3.0
    stroke_color: Tuple[int, int, int] = (0, 0, 0)
    letter_spacing: float = 0.0
    bold: bool = True


DEFAULT_PALETTE: Palette = {"accent": (243, 156, 18), "primary": (255, 255, 255),
                            "secondary": (232, 244, 253), "muted": (120, 130, 140),
                            "background": (8, 17, 31)}


# ------------------------------------------------------------------- captions

@dataclass
class CaptionWord:
    word: str
    start: float
    end: float


class CaptionTrack:
    """The caption line for one scene, with the spoken word's span highlighted.

    Mirrors TextOverlay's karaoke: a box behind the word being said now, and a
    tint on it, so the Pillow output matches the Remotion output rather than
    offering a third, different look.
    """

    def __init__(self, text: str, width: int, height: int, style: SceneStyle,
                 spans: Optional[List[CaptionWord]] = None,
                 position: str = "center",
                 safe_top: float = 150.0, safe_bottom: float = 280.0):
        self.text = text
        self.style = style
        self.position = position
        self.safe_top = safe_top
        self.safe_bottom = safe_bottom
        self.width = width
        self.height = height
        self.spans = spans or []
        self.size_px = max(style.min_font_size,
                           min(style.font_size,
                               style.font_size * style.line_font_scale))
        self.font = _font(self.size_px, bold=style.bold)
        self.max_w = style.caption_width * width
        self.words = self._wrap(text)
        self.line_h = int(self.size_px * 1.25)
        self._segments()
        # How many word timings there are to bracket a segment against.
        self._total_spoken = len(self.spans)

    def _wrap(self, text: str) -> List[List[Tuple[str, int, int]]]:
        """Wrap into lines, each entry (word, x, width) so the box can be placed.

        Every word is kept: a clause that would need more rows than the row
        budget is handed back in full and split into segments by
        `_segments`, so nothing is silently dropped off the bottom.
        """
        probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
        tokens = (text or "").split()
        if not tokens:
            return []
        lines: List[List[Tuple[str, int, int]]] = []
        current: List[Tuple[str, int, int]] = []
        cur_w = 0
        space_w = probe.textlength(" ", font=self.font)
        for tok in tokens:
            w = probe.textlength(tok, font=self.font)
            if current and cur_w + space_w + w > self.max_w:
                lines.append(current)
                current, cur_w = [], 0
            if current:
                cur_w += space_w
            current.append((tok, int(cur_w), int(w)))
            cur_w += w
        if current:
            lines.append(current)
        return lines

    def _segments(self) -> None:
        """Group the wrapped lines into segments no taller than the row budget.

        `max_caption_lines` is a row budget, not a limit: a sentence that
        needs six rows is not cut short, it is shown as three segments of two
        rows each, each held for the time its own words are being said. That
        is what the FFmpeg builder does, and the reason a long clause still
        reads on screen instead of its tail vanishing.
        """
        budget = max(1, self.style.max_caption_lines)
        self.segments: List[List[List[Tuple[str, int, int]]]] = []
        if not self.words:
            return
        for first in range(0, len(self.words), budget):
            self.segments.append(self.words[first:first + budget])
        # Word index each segment starts at, so the spoken word can be found
        # inside the right segment.
        self.seg_first_word = []
        running = 0
        for seg in self.segments:
            self.seg_first_word.append(running)
            running += sum(len(line) for line in seg)

    def _layout_top(self, rows: int) -> float:
        """Where a block starts, in pixels, for its caption position."""
        block_h = self.line_h * max(1, rows)
        if self.position == "upper_third":
            top = self.safe_top
        elif self.position == "lower_third":
            top = self.height - self.safe_bottom - block_h
        else:
            top = self.height * 0.38
        return max(0.0, min(self.height - block_h, top))

    def draw(self, base: Image.Image, time: float) -> None:
        if not self.words or not self.spans:
            return
        # Which segment is being said now: the one whose words bracket `time`.
        seg_idx = 0
        for si, seg in enumerate(self.segments):
            n_words = sum(len(line) for line in seg)
            first = self.seg_first_word[si]
            if first + n_words > self._total_spoken:
                break
            seg_start = self.spans[first].start
            seg_end = self.spans[first + n_words - 1].end
            if time < seg_end:
                seg_idx = si
                break
            seg_idx = min(si + 1, len(self.segments) - 1)
        segment = self.segments[seg_idx]
        n_words = sum(len(line) for line in segment)
        first = self.seg_first_word[seg_idx]

        # 120ms fade in and out, so a caption eases rather than blinking.
        fade = 0.12
        seg_start = self.spans[first].start if first < len(self.spans) else time
        seg_end = (self.spans[first + n_words - 1].end
                   if first + n_words - 1 < len(self.spans) else time + 1)
        opacity = (min(1.0, max(0.0, (time - seg_start) / fade))
                   * min(1.0, max(0.0, (seg_end - time) / fade)))
        if opacity <= 0.01:
            return

        spoken_idx = -1
        for i, w in enumerate(self.spans):
            if w.start <= time < w.end:
                spoken_idx = i
                break

        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        top = self._layout_top(len(segment))
        space_w = self.font.getlength(" ")
        block_w = max(sum(w[2] for w in line) + space_w * (len(line) - 1)
                      for line in segment)
        x0 = (base.width - block_w) / 2

        idx = first
        for li, line in enumerate(segment):
            y_top = top + li * self.line_h
            lx = x0
            for (word, wx, ww) in line:
                cx = lx + wx
                is_spoken = idx == spoken_idx
                box_xy = [cx - 6, y_top - 2, cx + ww + 6, y_top + self.line_h - 4]
                if is_spoken:
                    # The box behind the spoken word: the highlight this
                    # engine is expected to show, drawn under the glyphs.
                    d.rounded_rectangle(
                        box_xy, radius=8,
                        fill=_rgba(self.style.palette["accent"], 0.35 * opacity))
                d.text((cx, y_top), word, font=self.font,
                       fill=_rgba(self.style.palette["accent"] if is_spoken
                                  else self.style.palette["primary"], opacity),
                       stroke_width=int(self.style.stroke_width),
                       stroke_fill=_rgba(self.style.stroke_color, opacity))
                idx += 1
        base.alpha_composite(overlay)


# ---------------------------------------------------------------- background

# The coordinate grids are the same every frame, so they are built once per
# size and kept on the device. Allocating a 1080x1920 float grid per frame is
# exactly the per-frame cost a cached grid removes.
_GRIDS = {}


def _grids(width: int, height: int):
    key = (width, height)
    got = _GRIDS.get(key)
    if got is None:
        yy, xx = _xp.mgrid[0:height, 0:width].astype(_xp.float32)
        got = {"yy": yy, "xx": xx, "norm_y": yy / float(height),
               "norm_x": xx / float(width)}
        _GRIDS[key] = got
    return got


def _linear_gradient(width: int, height: int, top, bottom) -> Image.Image:
    t = _xp.linspace(0.0, 1.0, height, dtype=_xp.float32)[:, None, None]
    a = _xp.asarray(top, _xp.float32)[None, None, :]
    b = _xp.asarray(bottom, _xp.float32)[None, None, :]
    # (h, 1, 3) -> (h, w, 3): the ramp is vertical only.
    arr = a * (1 - t) + b * t
    arr = _xp.broadcast_to(arr, (height, width, 3))
    return Image.fromarray(_host(arr.astype(_xp.uint8)), "RGB")


def _radial_gradient(width: int, height: int, inner, outer, cx=0.5,
                     cy=0.42) -> Image.Image:
    g = _grids(width, height)
    d = _xp.sqrt((g["norm_x"] - cx) ** 2 + (g["norm_y"] - cy) ** 2)
    d = (d / d.max()).astype(_xp.float32)[:, :, None]
    arr = (_xp.asarray(inner, _xp.float32)[None, None, :] * (1 - d)
           + _xp.asarray(outer, _xp.float32)[None, None, :] * d)
    return Image.fromarray(_host(arr.astype(_xp.uint8)), "RGB")


def numpy_glow(width: int, height: int, center, radius: float, strength: float,
               colour):
    """An additive radial glow.

    Runs on the GPU when CuPy is present. Radius and strength move with time,
    which is the animation: one array per frame, no blending of pre-rendered
    sprites.
    """
    g = _grids(width, height)
    cx, cy = center
    d = _xp.sqrt((g["xx"] - cx) ** 2 + (g["yy"] - cy) ** 2) / max(1.0, radius)
    fall = _xp.exp(-d * d) * float(strength)
    # (h, w, 3) so it adds straight onto an (h, w, 3) frame.
    return fall[:, :, None] * _xp.asarray(colour, _xp.float32)[None, None, :]


def numpy_ring(width: int, height: int, center, radius: float, thickness: float,
               progress: float, start_deg: float = 0.0):
    """A progress ring as a boolean mask.

    `progress` sweeps the drawn arc from `start_deg`; because the mask is
    computed from polar coordinates it stays perfectly round at any radius,
    which is the reason to do it here rather than with an arc primitive.
    """
    g = _grids(width, height)
    cx, cy = center
    dy = g["yy"] - cy
    dx = g["xx"] - cx
    ang = (_xp.degrees(_xp.arctan2(dy, dx)) + 360.0) % 360.0
    r = _xp.sqrt(dx * dx + dy * dy)
    on_ring = _xp.abs(r - radius) <= thickness
    # A full turn is the whole ring, not a zero-width slice of it: at
    # progress == 1 the end angle lands exactly on the start, which would
    # otherwise intersect to a single ray.
    if progress >= 1.0:
        in_arc = _xp.ones_like(ang, dtype=bool)
    else:
        lo = start_deg % 360.0
        sweep = (start_deg + 360.0 * max(0.0, min(1.0, progress))) % 360.0
        # Going clockwise in screen space the arc runs from `lo` to `sweep`;
        # when that passes 360 the end angle wraps *below* the start, so the
        # drawn set is the union of the two halves. Treating that as "start
        # >= end means draw everything" is what renders a full circle where
        # 60% was asked for -- which looks plausible, so it needs counting.
        if lo <= sweep:
            in_arc = (ang >= lo) & (ang <= sweep)
        else:
            in_arc = (ang >= lo) | (ang <= sweep)
    return on_ring & in_arc


# ------------------------------------------------------------------- elements

class SceneAnimator:
    """One scene's shapes, animated by absolute scene time.

    Every value is a pure function of `t` and the element's own delay/speed,
    so the same frame is produced on every re-render and on either engine's
    timing basis.
    """

    def __init__(self, width: int, height: int, fps: float,
                 style: SceneStyle, seed: int = 0):
        self.w = width
        self.h = height
        self.fps = fps
        self.style = style
        self.seed = seed

    def progress(self, el: Element, t: float) -> float:
        local = (t - el.delay) * el.speed
        if local <= 0:
            return 0.0
        return max(0.0, min(1.0, local / 1.2))

    def transform(self, el: Element, t: float) -> Tuple[float, float, float]:
        """(scale, offset_x_px, offset_y_px) for an element at time t."""
        a = self.progress(el, t)
        tau = math.pi * 2
        s = el.speed
        if el.motion == "pulse":
            k = 0.14 * max(0.0, math.sin(t * s * tau / 1.1)) ** 2
            return (1.0 + k, 0.0, 0.0)
        if el.motion == "spin":
            return (1.0, 0.0, 0.0)
        if el.motion == "drift":
            return (1.0, math.sin(t * s * tau * 0.5) * self.w * 0.03,
                    math.cos(t * s * tau * 0.4) * self.h * 0.02)
        if el.motion == "bob":
            return (1.0, 0.0, math.sin(t * s * tau * 0.6) * self.h * 0.012)
        if el.motion in ("grow", "expand"):
            k = ease_out(min(1.0, t * s * 0.6)) if el.motion == "expand" else a
            return (0.35 + 0.65 * k if el.motion == "grow" else 1.0 + 0.25 * k,
                    0.0, 0.0)
        if el.motion == "orbit":
            ang = t * s * tau * 0.4
            return (1.0, math.cos(ang) * self.w * 0.06,
                    math.sin(ang) * self.h * 0.03)
        return (1.0, 0.0, 0.0)

    def opacity(self, el: Element, t: float) -> float:
        a = self.progress(el, t)
        if el.motion == "fadeIn":
            return el.opacity * a
        if el.motion == "none":
            return el.opacity
        return el.opacity * (0.55 + 0.45 * a)

    def draw(self, base: Image.Image, el: Element, t: float,
             scene_index: int) -> None:
        colour = self.style.palette.get(el.color, (255, 255, 255))
        pts = placements(el, self.w, self.h)
        for i, (cx, cy) in enumerate(pts):
            # Stagger the copies so a set arrives in sequence, not all at once.
            local_t = max(0.0, t - i * 0.09)
            el_i = Element(**{**el.__dict__})
            scale, ox, oy = self.transform(el_i, local_t)
            op = self.opacity(el_i, local_t)
            if op <= 0.01:
                continue
            self._draw_one(base, el_i, cx + ox, cy + oy, scale, op, colour,
                           t, scene_index, i)

    def _draw_one(self, base: Image.Image, el: Element, cx: float, cy: float,
                  scale: float, op: float, colour, t: float, scene_index: int,
                  copy: int) -> None:
        rgb = (int(colour[0]), int(colour[1]), int(colour[2])) if len(colour) >= 3 else (255, 255, 255)
        # Rotation and per-element scaling need their own layer, so the shape
        # is drawn on a transparent tile and composited.
        if el.motion == "spin" or abs(scale - 1.0) > 1e-3:
            pad = int(max(el.size * self.h, el.size * self.w) * 3) + 8
            tile = Image.new("RGBA", (pad * 2, pad * 2), (0, 0, 0, 0))
            td = ImageDraw.Draw(tile)
            self._shape(td, el, pad, pad, 1.0, rgb, 1.0, t, scene_index, copy)
            if el.motion == "spin":
                ang = (t * el.speed * 360.0) % 360.0
                tile = tile.rotate(ang, resample=Image.BICUBIC, center=(pad, pad))
            if abs(scale - 1.0) > 1e-3:
                nw = max(1, int(tile.width * scale))
                nh = max(1, int(tile.height * scale))
                tile = tile.resize((nw, nh), Image.BICUBIC)
                pad = nw // 2
            if op < 0.999:
                a = tile.getchannel("A").point(lambda v: int(v * op))
                tile.putalpha(a)
            base.alpha_composite(tile, (int(cx - pad), int(cy - pad)))
            return
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        self._shape(d, el, cx, cy, 1.0, rgb, op, t, scene_index, copy)
        base.alpha_composite(overlay)

    def _shape(self, d: ImageDraw.ImageDraw, el: Element, cx: float, cy: float,
               scale: float, rgb, op: float, t: float, scene_index: int,
               copy: int) -> None:
        h = self.h
        fill = _rgba(rgb, op)

        if el.shape == "text":
            size = h * {"xs": 0.035, "sm": 0.055, "lg": 0.09,
                        "hero": 0.17}.get(el.text_size or "lg", 0.09)
            font = _font(size, bold=self.style.bold)
            label = el.text or ""
            if el.motion == "count" and el.value is not None:
                shown = int(el.value * self.progress(el, t))
                label = str(shown)
            d.text((cx, cy), label, font=font, fill=fill, anchor="mm",
                   stroke_width=int(self.style.stroke_width),
                   stroke_fill=_rgba(self.style.stroke_color, op))
            return

        if el.shape == "icon":
            s = el.size * h
            _draw_glyph(d, el.glyph or "star",
                        (cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2),
                        fill, scale=max(0.4, scale))
            return

        if el.shape in ("bar", "rect"):
            bw = (el.w if el.w is not None else 0.24) * self.w
            bh = (el.h if el.h is not None else 0.05) * h
            if el.motion == "fill" and el.progress is not None:
                bw *= ease_out(self.progress(el, t)) * 0.08 + el.progress * 0.92
            if el.motion == "grow":
                bw *= 0.08 + 0.92 * ease_out(self.progress(el, t))
            d.rounded_rectangle([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2],
                                radius=min(bh, bw) * 0.28, fill=fill)
            return

        if el.shape == "line":
            lw = (el.w if el.w is not None else 0.3) * self.w
            th = (el.thickness if el.thickness is not None else 0.006) * h
            if el.motion == "sweep":
                x0 = cx - lw / 2 + ((t * (26 + copy * 5)
                                     + rand(self.seed + scene_index + copy) * self.w)
                                    % (self.w * 1.5)) - self.w * 0.25
            else:
                x0 = cx - lw / 2
            d.line([(x0, cy), (x0 + lw, cy)], fill=fill,
                   width=max(1, int(th)))
            return

        if el.shape in ("circle", "dot", "blob", "ring"):
            s = max(el.size * h * 0.5, 8) if el.shape == "dot" else el.size * h
            if el.shape == "blob":
                # An organic outline: perturb the radius with warped sin/cos.
                pts = []
                steps = 48
                for k in range(steps):
                    a = k / steps * math.pi * 2
                    r = s * (0.5 + 0.12 * math.sin(3 * a + t * el.speed)
                             + 0.06 * math.cos(5 * a - t * el.speed * 0.7))
                    pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
                d.polygon(pts, fill=fill)
            elif el.shape == "ring":
                th = max(2, s * 0.045)
                d.ellipse([cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2],
                          outline=fill, width=int(th))
            else:
                d.ellipse([cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2],
                          fill=fill)
            return

        if el.shape == "arc":
            r = el.size * h
            th = max(2, (el.thickness if el.thickness is not None else 0.01) * h)
            d.arc([cx - r, cy - r, cx + r, cy + r],
                  start=(el.angle or -90) + 90, end=(el.angle or -90) + 320,
                  fill=fill, width=int(th))
            return

        if el.shape == "triangle":
            s = el.size * h
            d.polygon([(cx, cy - s / 2), (cx - s / 2, cy + s / 2),
                       (cx + s / 2, cy + s / 2)], fill=fill)
            return


# -------------------------------------------------------------------- render

@dataclass
class PillowScene:
    scene_number: int
    narration: str
    duration: float
    image_path: Optional[str] = None   # accepted, never used: no ComfyUI here
    visual_spec: Any = None
    caption_position: str = "lower_third"
    word_timestamps: Optional[list] = None
    scene_type: str = "fact"


class PillowRenderer:
    """Draws a production package frame by frame and encodes it with FFmpeg."""

    def __init__(self, width: int = 1080, height: int = 1920, fps: int = 30,
                 style: Optional[SceneStyle] = None, encoder: str = "auto",
                 cancel_check: Optional[Callable[[], bool]] = None):
        self.w = width
        self.h = height
        self.fps = fps
        self.style = style or SceneStyle(palette=DEFAULT_PALETTE)
        self.encoder = encoder
        self.cancel_check = cancel_check

    # -- background --------------------------------------------------------

    def _background(self, bg: Background, t: float,
                    scene_index: int) -> Image.Image:
        pal = self.style.palette
        accent = pal.get("accent", (243, 156, 18))
        bg_colour = pal.get("background", (8, 17, 31))
        sec = pal.get("secondary", (232, 244, 253))
        if bg.type == "solid":
            arr = _xp.asarray(bg_colour, _xp.float32)[None, None, :] * _xp.ones(
                (self.h, self.w, 1), _xp.float32)
        else:
            if bg.type == "radial":
                inner, outer = _mix(bg_colour, accent, 0.22), bg_colour
            else:
                inner, outer = _mix(bg_colour, accent, 0.10), bg_colour
            ramp = _xp.linspace(0.0, 1.0, self.h, dtype=_xp.float32)[:, None, None]
            arr = (_xp.asarray(inner, _xp.float32)[None, None, :] * (1 - ramp)
                   + _xp.asarray(outer, _xp.float32)[None, None, :] * ramp)
            arr = _xp.broadcast_to(arr, (self.h, self.w, 3))
        # Animated glow centre, breathing on its own phase per scene.
        phase = t * (0.4 + 0.12 * (scene_index % 3))
        cx = self.w * (0.5 + 0.10 * math.sin(phase))
        cy = self.h * (0.42 + 0.05 * math.cos(phase * 1.3))
        radius = self.w * (0.42 + 0.06 * math.sin(phase * 1.7))
        # The glow is added on the device, and the frame crosses to the host
        # exactly once, here, so Pillow receives a plain buffer.
        arr = arr + numpy_glow(self.w, self.h, (cx, cy), radius, 0.35,
                               _mix(accent, sec, 0.15))
        host = _host(_xp.clip(arr, 0, 255).astype(_xp.uint8))
        return Image.fromarray(host, "RGB")

    # -- frame ------------------------------------------------------------

    def _frame(self, spec: VisualSpec, t: float, scene_index: int,
               captions) -> Optional[Image.Image]:
        img = self._background(spec.background, t, scene_index).convert("RGBA")

        # The script's shapes, drawn with Pillow: the rasteriser has no GPU
        # path, so the shapes stay on the host while everything around them
        # (gradient, glow, ring, alpha) runs on the device.
        anim = SceneAnimator(self.w, self.h, self.fps, self.style,
                             seed=scene_index * 131 + 7)
        for el in spec.elements:
            anim.draw(img, el, t, scene_index)

        # The progress ring, when the scene's beat carries a number.
        ring_el = next((e for e in spec.elements if e.shape == "ring"), None)
        if ring_el is not None and ring_el.progress:
            prog = min(1.0, max(0.0, ring_el.progress))
            colour = self.style.palette.get(ring_el.color, (255, 255, 255))
            mask = numpy_ring(
                self.w, self.h,
                (ring_el.x * self.w, ring_el.y * self.h),
                ring_el.size * self.h * 0.5,
                max(2, (ring_el.thickness or ring_el.size * 0.045) * self.h),
                prog, start_deg=-90.0)
            # The ring is composited on the device, so the frame goes back up
            # once rather than per shape.
            dev = _xp.asarray(np.asarray(img.convert("RGB")), dtype=_xp.float32)
            tint = _xp.asarray(colour, _xp.float32)
            dev[mask] = _xp.clip(dev[mask] * 0.35 + tint * 0.65, 0, 255)
            img = Image.fromarray(_host(dev.astype(_xp.uint8)), "RGB").convert("RGBA")

        if captions is not None:
            captions.draw(img, t)
        return img

    # -- encode -----------------------------------------------------------

    def _encoder_args(self) -> List[str]:
        if self.encoder == "libx264":
            return ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]
        # auto: probe for the GPU encoder the way ffmpeg_builder does.
        try:
            from src.video.ffmpeg_builder import _nvenc_available
            has_nvenc = _nvenc_available()
        except Exception:
            has_nvenc = False
        if has_nvenc:
            return ["-c:v", "h264_nvenc", "-preset", "p7", "-cq", "18",
                    "-b:v", "0", "-maxrate", "8M", "-bufsize", "16M"]
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]

    def render(self, scenes: List[PillowScene], output_path: str,
               music_path: Optional[str] = None,
               progress_cb: Optional[Callable[[int, int], None]] = None,
               music_db: float = -18.0) -> str:
        """Draw every frame and pipe it to FFmpeg.

        Frames are piped as rawvideo into ffmpeg's stdin, so a 60s reel never
        touches the disk as images -- which is the difference between this and
        a render that writes thousands of PNGs first.
        """
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        specs = []
        for s in scenes:
            specs.append((s, parse_visual_spec(s.visual_spec)))

        total_frames = int(round(sum(max(1.0, s.duration) for s, _ in specs)
                                 * self.fps))
        args = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "rawvideo", "-pix_fmt", "rgba",
                "-s", f"{self.w}x{self.h}", "-r", str(self.fps),
                "-i", "-"]
        if music_path and Path(music_path).is_file():
            args += ["-i", music_path]
        args += ["-map", "0:v"]
        if music_path and Path(music_path).is_file():
            # Same bible-level bed gain the other engines use; without it the
            # music went out at full level.
            args += ["-map", "1:a", "-af", f"volume={music_db}dB",
                     "-c:a", "aac", "-b:a", "192k",
                     "-shortest"]
        args += ["-pix_fmt", "yuv420p", "-movflags", "+faststart",
                 *self._encoder_args(), str(out)]

        proc = subprocess.Popen(args, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE,
                                creationflags=(subprocess.CREATE_NO_WINDOW
                                               if os.name == "nt" else 0))

        frame_no = 0
        try:
            for idx, (scene, spec) in enumerate(specs):
                dur = max(1.0, scene.duration)
                n = max(1, int(round(dur * self.fps)))
                spans = _caption_spans(scene, dur)
                # The caption is wrapped and positioned once per scene, not
                # once per frame: the wrap does not change over the scene's
                # life, and 90 re-wraps per second of video is wasted work.
                cap = CaptionTrack(scene.narration, self.w, self.h, self.style,
                                   spans=spans,
                                   position=scene.caption_position,
                                   safe_top=150.0, safe_bottom=280.0)
                for f in range(n):
                    if self.cancel_check and self.cancel_check():
                        proc.kill()
                        raise RuntimeError("Pillow render cancelled")
                    t = f / self.fps
                    img = self._frame(spec, t, idx, cap)
                    proc.stdin.write(img.convert("RGBA").tobytes())
                    frame_no += 1
                    if progress_cb and frame_no % 30 == 0:
                        progress_cb(frame_no, total_frames)
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
        err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"Pillow render ffmpeg failed ({rc}): {err[-800:]}")
        if progress_cb:
            progress_cb(total_frames, total_frames)
        return str(out)


def _mix(a, b, k: float):
    k = max(0.0, min(1.0, k))
    return (int(a[0] * (1 - k) + b[0] * k), int(a[1] * (1 - k) + b[1] * k),
            int(a[2] * (1 - k) + b[2] * k))


def _caption_spans(scene: PillowScene, duration: float) -> List[CaptionWord]:
    """Word spans for the caption, from the script's word timestamps.

    Falls back to spreading the line evenly across the scene when the TTS
    stage produced no alignment, so a caption always has a span to highlight.
    """
    ts = scene.word_timestamps or []
    out: List[CaptionWord] = []
    words = (scene.narration or "").split()
    if ts and len(ts) == len(words):
        for w, t in zip(words, ts):
            start = float(t.get("start", 0.0)) if isinstance(t, dict) else float(getattr(t, "start", 0.0))
            end = float(t.get("end", start)) if isinstance(t, dict) else float(getattr(t, "end", start))
            out.append(CaptionWord(w, start, max(start + 0.05, end)))
    elif words:
        step = duration / len(words)
        for i, w in enumerate(words):
            out.append(CaptionWord(w, i * step, (i + 1) * step))
    return out


