"""Generation profiles: how big to render and how many steps, chosen from the
topic's platforms and quality setting.

Diffusion cost scales with pixel count and step count, so both are budgeted
explicitly and exposed per topic rather than hardcoded.

Measured on an RTX 3060 (12 GB, torch cu130, 1024x1792):
    14 steps -> ~49s      30 steps -> ~95s
Cost is ~linear in both megapixels and steps, which is what these budgets assume.
"""

# Quality tiers. `scale` multiplies the platform's base resolution so
# 'high_detail' supersamples: the render downsamples to 1080x1920, which
# recovers genuine sharpness rather than just adding steps.
QUALITY_TIERS = {
    "fast":        {"steps": 14, "scale": 1.00, "label": "Fast"},
    "balanced":    {"steps": 22, "scale": 1.00, "label": "Balanced"},
    "high_detail": {"steps": 30, "scale": 1.25, "label": "High detail"},
}

DEFAULT_QUALITY = "high_detail"

# Aspect per platform, at ~1.8 MP. Every current target is 9:16 vertical;
# the others exist so adding square/4:5 feeds needs no code change.
ASPECTS = {
    "tiktok": (1024, 1792),
    "youtube_shorts": (1024, 1792),
    "instagram_reels": (1024, 1792),
    "facebook_reels": (1024, 1792),
    "square": (1344, 1344),
    "portrait_4x5": (1024, 1280),
    "landscape": (1792, 1024),
}

DEFAULT_ASPECT = (1024, 1792)


def _round_to(value: int, multiple: int = 64) -> int:
    return max(multiple, int(round(value / multiple)) * multiple)


def resolve_profile(platforms, quality: str = DEFAULT_QUALITY) -> dict:
    """Pick generation size and steps for the topic's platforms and quality.

    The largest selected aspect wins so one generation can be cropped for every
    target; the render does the per-platform cropping.
    """
    tier = QUALITY_TIERS.get((quality or "").lower(), QUALITY_TIERS[DEFAULT_QUALITY])
    aspect = max(
        (ASPECTS[p] for p in (platforms or []) if p in ASPECTS),
        key=lambda wh: wh[0] * wh[1],
        default=DEFAULT_ASPECT,
    )
    w, h = aspect
    width = _round_to(w * tier["scale"])
    height = _round_to(h * tier["scale"])
    return {
        "width": width,
        "height": height,
        "steps": tier["steps"],
        "quality": quality if quality in QUALITY_TIERS else DEFAULT_QUALITY,
        "label": f"{tier['label']} {width}x{height}",
        "megapixels": round(width * height / 1e6, 2),
        "supersampled": tier["scale"] > 1.0,
    }

