"""How much of the Pillow render is GPU work now.

Renders the same short scene twice -- once as the shipping configuration, and
once with the device work forced back to CPU -- to report what the GPU is
worth. This is a measurement, not a fixture, so it renders real frames.
"""
import sys, time
sys.path.insert(0, 'H:/AI REEL')

import numpy as np
from PIL import Image

import src.video.pillow_renderer as pr
from src.video.pillow_renderer import PillowRenderer, SceneStyle

W, H = 1080, 1920
FPS = 30


def build_renderer():
    style = SceneStyle(palette=dict(pr.DEFAULT_PALETTE))
    return PillowRenderer(width=W, height=H, fps=FPS, style=style)


class Spec:
    def __init__(self):
        self.background = type("B", (), {"type": "gradient", "hue": 200})()
        self.elements = [
            type("E", (), {"shape": "ring", "x": 0.5, "y": 0.4, "size": 0.28,
                           "color": "accent", "motion": "spin", "speed": 1.0,
                           "delay": 0.0, "count": 1, "spread": "circle",
                           "w": None, "h": None, "angle": None,
                           "thickness": None, "opacity": 0.85,
                           "value": None, "progress": 0.6,
                           "text": None, "glyph": None,
                           "text_size": None})(),
        ]


def bench(label, frames):
    r = build_renderer()
    spec = Spec()
    cap = pr.CaptionTrack("Glass flows over centuries, slower than we can see.",
                          W, H, r.style, spans=pr._caption_spans(
                              pr.PillowScene(1, "Glass flows over centuries.",
                                             4.0), 4.0),
                          position="lower_third")
    t0 = time.time()
    for f in range(frames):
        img = r._frame(spec, f / FPS, 0, cap)
        # The render loop converts and writes every frame; do the same here so
        # the copy cost is measured, not just the drawing.
        img.convert("RGBA").tobytes()
    dt = time.time() - t0
    print("{:28s} {:6.1f} ms/frame   ({} frames in {:.1f}s)".format(
        label, dt / frames * 1000, frames, dt))
    # Seconds per frame, despite the name.
    return dt / frames


if __name__ == "__main__":
    N = 20
    print("rendering {} frames of 1080x1920".format(N))
    gpu_ms = bench("GPU (CuPy, as shipped)", N)

    # Force the same work on the CPU by swapping the module's device module.
    saved = pr._xp, pr._HAS_GPU
    pr._xp = np
    pr._HAS_GPU = False
    pr._GRIDS.clear()
    cpu_ms = bench("CPU (NumPy, forced)", N)
    pr._xp, pr._HAS_GPU = saved
    pr._GRIDS.clear()

    print()
    print("GPU is {:.2f}x the CPU speed for the device work".format(
        cpu_ms / gpu_ms if gpu_ms else 0))
    reel_frames = 60 * FPS
    print("Per 60s reel ({} frames): GPU {:.0f}s vs CPU {:.0f}s".format(
        reel_frames, gpu_ms * reel_frames, cpu_ms * reel_frames))
    print("(one-element scene; a real 4-5 element scene costs more per frame")
    print(" on both, so the ratio is what transfers, not these totals)")
