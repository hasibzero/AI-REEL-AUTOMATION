"""Generation profiles: how big to render, chosen from the topic's platforms.

Diffusion cost scales with pixel count, so the selected platforms decide the
generation size. Every current target is 9:16 vertical, so they share one
profile; square and 4:5 variants are defined here so adding them later needs no
code change. When several platforms are selected the largest profile wins, so
one generation satisfies all of them and the render crops per platform.
"""

# Cost ~= megapixels, measured ~74s/MP at 14 steps on an RTX 3060 with cu130.
VERTICAL_9x16 = {"width": 1024, "height": 1792, "steps": 14, "label": "9:16 vertical"}
SQUARE_1x1 = {"width": 1024, "height": 1024, "steps": 14, "label": "1:1 square"}
PORTRAIT_4x5 = {"width": 896, "height": 1120, "steps": 14, "label": "4:5 portrait"}
LANDSCAPE_16x9 = {"width": 1344, "height": 768, "steps": 14, "label": "16:9 landscape"}

PROFILES: dict[str, dict] = {
    "tiktok": VERTICAL_9x16,
    "youtube_shorts": VERTICAL_9x16,
    "instagram_reels": VERTICAL_9x16,
    "facebook_reels": VERTICAL_9x16,
    "square": SQUARE_1x1,
    "portrait_4x5": PORTRAIT_4x5,
    "landscape": LANDSCAPE_16x9,
}

DEFAULT_PROFILE = VERTICAL_9x16


def resolve_profile(platforms) -> dict:
    """Pick the generation profile that satisfies every selected platform."""
    if not platforms:
        return dict(DEFAULT_PROFILE)
    chosen = [PROFILES[p] for p in platforms if p in PROFILES]
    if not chosen:
        return dict(DEFAULT_PROFILE)
    # Largest area wins so a single generation can be cropped for all targets.
    best = max(chosen, key=lambda p: p["width"] * p["height"])
    return {
        "width": best["width"],
        "height": best["height"],
        "steps": best["steps"],
        "label": best["label"],
        "megapixels": round(best["width"] * best["height"] / 1e6, 2),
    }
