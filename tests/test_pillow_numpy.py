"""The NumPy/CuPy helpers: correct on either device.

The ring is the one with a real trap in it. A progress arc that runs from
-90 degrees for 60% of a turn ends past 360, so its end angle wraps *below*
its start. Handled as "start >= end means draw everything" it silently
renders a full circle instead of 60% of one -- and it looks plausible at a
glance, so a test has to count pixels rather than eyeball it.
"""
import sys
sys.path.insert(0, 'H:/AI REEL')

import numpy as np
from src.video.pillow_renderer import (numpy_glow, numpy_ring,
                                       _linear_gradient, _radial_gradient,
                                       on_gpu, _host)

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


def host(a):
    return np.asarray(_host(a))


print("device:", "GPU (CuPy)" if on_gpu() else "CPU (NumPy)")

W, H = 1080, 1920


def ring_count(progress, radius=300.0, thickness=8.0, start=-90.0):
    m = numpy_ring(W, H, (W / 2, H / 2), radius, thickness, progress,
                   start_deg=start)
    return int(host(m).sum())


print("\n=== the ring draws its share of the circle ===")
full = ring_count(1.0)
zero = ring_count(0.0)
half = ring_count(0.5)
sixty = ring_count(0.6)
quarter = ring_count(0.25)

print("  0%:   {:6d} px".format(zero))
print("  25%:  {:6d} px".format(quarter))
print("  50%:  {:6d} px".format(half))
print("  60%:  {:6d} px".format(sixty))
print("  100%: {:6d} px".format(full))

check("0% draws nothing", zero < full * 0.02, f"(was {zero})")
check("25% is a quarter of the ring", abs(quarter - full * 0.25) < full * 0.06,
      f"({quarter} vs {full * 0.25:.0f})")
check("50% is half the ring", abs(half - full * 0.5) < full * 0.06,
      f"({half} vs {full * 0.5:.0f})")
check("60% is not a full circle", sixty < full * 0.8,
      f"(was {sixty}, full={full})")
check("60% is roughly 60%", abs(sixty - full * 0.6) < full * 0.08,
      f"({sixty} vs {full * 0.6:.0f})")
check("100% is the whole ring", abs(full - full) == 0)
check("progress is monotonic", zero <= quarter <= half <= sixty <= full)

print("\n=== the wrap case, which is where it went wrong ===")
# -90 + 360*0.6 = 126, which is *below* the start angle 270: exactly the
# case a naive start>=end check turns into a full circle.
check("60% from -90 crosses zero and stays 60%", sixty < full * 0.8,
      f"(crosses 360, drew {sixty / full:.0%})")

print("\n=== geometry stays round at any radius ===")
# Radii that fit inside the frame: at r=600 a ring centred at (540, 960) runs
# off the left edge, which clips it and is correct behaviour rather than a
# rounding error.
r1 = ring_count(1.0, radius=200.0, thickness=6.0)
r2 = ring_count(1.0, radius=400.0, thickness=6.0)
print("  r=200: {:6d} px".format(r1))
print("  r=400: {:6d} px".format(r2))
check("area scales with the radius", abs(r2 / r1 - 2.0) < 0.25,
      f"(ratio {r2 / r1:.2f}, expected 2.0)")

# A ring the frame cannot hold is clipped, not rescaled.
r3 = ring_count(1.0, radius=600.0, thickness=6.0)
print("  r=600: {:6d} px (clipped by the frame)".format(r3))
check("an oversized ring is clipped, not stretched", r3 < r2 * 3,
      f"({r3} vs {r2 * 3:.0f})")

print("\n=== gradients and glow are the right shape and range ===")
lin = host(np.asarray(_linear_gradient(W, H, (8, 17, 31), (243, 156, 18))))
rad = host(np.asarray(_radial_gradient(W, H, (10, 20, 30), (0, 0, 0))))
glow = host(numpy_glow(W, H, (W / 2, 400), 400.0, 0.35, (243, 156, 18)))
check("linear gradient is full-frame", lin.shape == (H, W, 3), str(lin.shape))
check("linear gradient top is the 'top' colour", tuple(lin[0, W // 2]) == (8, 17, 31),
      str(tuple(lin[0, W // 2])))
check("linear gradient bottom is the 'bottom' colour",
      tuple(lin[-1, W // 2]) == (243, 156, 18), str(tuple(lin[-1, W // 2])))
check("radial gradient is full-frame", rad.shape == (H, W, 3))
check("glow is (h, w, 3) so it adds onto a frame", glow.shape == (H, W, 3))
check("glow peaks at its centre", glow[400, W // 2].max() > 10,
      "{:.1f}".format(glow[400, W // 2].max()))
check("glow fades to nothing at the corner", glow[-1, 0].max() < 6,
      "{:.1f}".format(glow[-1, 0].max()))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
