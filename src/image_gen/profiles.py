"""Generation profiles: how big to render and how many steps, chosen from the
topic's platforms and quality setting.

Diffusion cost scales with pixel count and step count, so both are budgeted
explicitly and exposed per topic rather than hardcoded.

Measured on this machine (RTX 3060 12 GB, torch 2.12.1+cu130, Qwen-Image-2.1
INT8, cfg 4.0, euler), wall clock for one 9:16 image, as the pipeline actually
sees it -- the 8.9 GB text encoder is evicted by the diffusion model on a 12 GB
card and reloaded for every request, which costs ~8s on top of sampling:
    1024x1792 @ 20 steps -> 127 s
    896x1536  @ 14 steps ->  68 s      896x1536  @ 10 steps ->  48 s
    832x1472  @ 10 steps ->  50 s
Steps matter more than resolution here: at 10 steps Qwen-Image stops
converging and the surface turns to mush, so the default sits at 14 and only
the Fast tier buys the sub-minute number.
The first prompt after a restart costs ~8s more while the text encoder is
reloaded, which is why a tier is budgeted with headroom.
Output is always 1080x1920, so the source is upscaled slightly; the Ken Burns
crop and the x264 encode hide the difference at these ratios.
"""

# Quality tiers. `scale` multiplies the platform's base resolution so
# 'high_detail' supersamples: the render downsamples to 1080x1920, which
# recovers genuine sharpness rather than just adding steps. `est_seconds` is the
# measured cost of one image in the live pipeline, shown in the UI so the
# trade-off against the 60s budget is explicit.
QUALITY_TIERS = {
    "fast":        {"steps": 10, "scale": 0.8125, "label": "Fast", "est_seconds": 50},
    "balanced":    {"steps": 14, "scale": 0.875,  "label": "Balanced", "est_seconds": 68},
    "high_detail": {"steps": 20, "scale": 1.00,   "label": "High detail", "est_seconds": 127},
}

DEFAULT_QUALITY = "balanced"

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
    resolved_quality = quality if quality in QUALITY_TIERS else DEFAULT_QUALITY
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
        "quality": resolved_quality,
        "label": f"{tier['label']} {width}x{height}",
        "megapixels": round(width * height / 1e6, 2),
        "supersampled": tier["scale"] > 1.0,
        "est_seconds": tier["est_seconds"],
    }

