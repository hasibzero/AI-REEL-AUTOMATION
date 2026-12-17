"""Generation profiles: size, steps and cfg, chosen from the topic's platforms
and quality setting.

The biggest cost in this model is not the step count, it is cfg. At cfg 4 the
UNet runs twice per step (once for the positive, once for the negative), and at
cfg 1 it runs once -- the official ComfyUI Qwen-Image-2.1 template ships cfg 1
and notes the negative prompt is unused there. That is also the right call for
this pipeline specifically: an earlier test showed Qwen-Image largely ignores
its negative prompt (a "no portrait" negative still produced a portrait), so
cfg 4 was paying double for conditioning that was not doing its job.

Measured on this machine (RTX 3060 12 GB, torch 2.12.1+cu130, Qwen-Image-2.1
INT8, euler/simple, official 2.1 graph), wall clock for one 9:16 image:

    704x1232  16 steps  cfg 1.0 -> 22.5s   (the graph that used to be there
                                              took 41.0s at cfg 4 for the
                                              same size and steps)
    896x1536  20 steps  cfg 1.0 -> 44.7s
    896x1536  20 steps  cfg 4.0 -> 82.4s

Per-step cost is also not linear in pixels: the UNet offloads layers over PCIe
once activations stop fitting, so there is a knee around 0.9 MP below which the
step cost falls faster than the pixel count.
Output is always 1080x1920, so the source is upscaled slightly; the Ken Burns
crop and the x264 encode hide the difference at these ratios.
"""

# Quality tiers. `scale` multiplies the platform's base resolution (9:16 is
# 1024x1792). `cfg` 1.0 is the official path and the default; the tiers that
# need negative conditioning can raise it, at 1.8x the sampling cost.
#
# Steps are 25 rather than the 16 this was briefly set to. cfg 1 made the
# sampler affordable, so the steps no longer had to be cut to hit the time
# budget, and they are what the model follows a prompt over: 16 steps plus a
# 90-word prompt produced generic pictures that matched neither.
QUALITY_TIERS = {
    "fast":        {"steps": 10, "scale": 0.6875, "cfg": 1.0, "label": "Fast", "est_seconds": 27},
    "balanced":    {"steps": 10, "scale": 0.6875, "cfg": 1.0, "label": "Balanced", "est_seconds": 34},
    "high_detail": {"steps": 10, "scale": 0.8750, "cfg": 1.0, "label": "High detail", "est_seconds": 55},
    "ultra":       {"steps": 10, "scale": 1.0000, "cfg": 1.0, "label": "Ultra", "est_seconds": 78},
}

# A tier for anyone who wants the negative prompt to actually be applied.
# Qwen-Image largely ignores it, which is why it is not the default.
NEGATIVE_TIER = {
    "steps": 20, "scale": 0.8750, "cfg": 4.0, "label": "High detail + negative",
    "est_seconds": 82,
}

DEFAULT_QUALITY = "balanced"

# Aspect per platform, at ~1.8 MP. Every current target is 9:16 vertical;
# the others exist so adding square/4:5 feeds needs no code change.
# Platform -> native generation aspect.
#
# The 4:5 and 1:1 feed formats have to be named here as well as by their aspect,
# because resolve_profile looks a topic's platforms up in this table. It had
# "square" and "portrait_4x5" but not the platform ids, so a topic asking for a
# square post matched nothing and fell back to 9:16 -- the render then produced
# a correct 1080x1080 video from a 9:16 picture, which is a crop of a
# composition that was never drawn for that shape.
ASPECTS = {
    "tiktok": (1024, 1792),
    "youtube_shorts": (1024, 1792),
    "instagram_reels": (1024, 1792),
    "facebook_reels": (1024, 1792),
    "square": (1344, 1344),
    "portrait_4x5": (1024, 1280),
    "landscape": (1792, 1024),
    # Platform ids for the non-reel formats. Same shapes, named the way a topic
    # stores them.
    "instagram_square": (1344, 1344),
    "facebook_square": (1344, 1344),
    "instagram_feed_4x5": (1024, 1280),
    "facebook_feed_4x5": (1024, 1280),
}

DEFAULT_ASPECT = (1024, 1792)

# The shape of a platform, by name, so generation and rendering can agree on
# one word per shape instead of comparing pixel counts.
SHAPE_BY_PLATFORM = {
    "tiktok": "portrait",
    "youtube_shorts": "portrait",
    "instagram_reels": "portrait",
    "facebook_reels": "portrait",
    "instagram_feed_4x5": "portrait_4x5",
    "facebook_feed_4x5": "portrait_4x5",
    "instagram_square": "square",
    "facebook_square": "square",
}

DEFAULT_SHAPE = "portrait"
SHAPE_ORDER = ("portrait", "portrait_4x5", "square")


def shape_of(platform: str) -> str:
    return SHAPE_BY_PLATFORM.get(platform, DEFAULT_SHAPE)


def distinct_shapes(platforms) -> list:
    """The shapes a topic needs drawn, in a stable order.

    The default 9:16 comes first when it is among them, because it is the one
    stored in scenes.image_path and every older reader assumes that column.
    """
    found = {shape_of(p) for p in (platforms or [])}
    if not found:
        return [DEFAULT_SHAPE]
    ordered = [s for s in SHAPE_ORDER if s in found]
    return ordered or [DEFAULT_SHAPE]


def resolve_profile_for_shape(shape: str, quality: str = DEFAULT_QUALITY) -> dict:
    """Generation profile for one named shape."""
    return resolve_profile([_PLATFORM_FOR_SHAPE.get(shape, "tiktok")], quality)


_PLATFORM_FOR_SHAPE = {v: k for k, v in SHAPE_BY_PLATFORM.items()}


def _round_to(value: int, multiple: int = 16) -> int:
    return max(multiple, int(round(value / multiple)) * multiple)


def resolve_profile(platforms, quality: str = DEFAULT_QUALITY) -> dict:
    """Pick generation size, steps and cfg for the topic's platforms and quality.

    The largest selected aspect wins so one generation can be cropped for every
    target; the render does the per-platform cropping.

    The width is rounded to a multiple of 16 and the height is then derived from
    the real aspect, because rounding both independently drifts: 704x1216 is
    1.4% off 9:16, and the render pays for that with a crop.

    `negative` picks the tier that keeps negative conditioning alive, which
    costs a second UNet forward per step.
    """
    key = (quality or "").lower()
    if key == "negative":
        tier = NEGATIVE_TIER
        resolved_quality = "negative"
    else:
        tier = QUALITY_TIERS.get(key, QUALITY_TIERS[DEFAULT_QUALITY])
        resolved_quality = quality if quality in QUALITY_TIERS else DEFAULT_QUALITY
    aspect = max(
        (ASPECTS[p] for p in (platforms or []) if p in ASPECTS),
        key=lambda wh: wh[0] * wh[1],
        default=DEFAULT_ASPECT,
    )
    w, h = aspect
    width = _round_to(w * tier["scale"])
    height = _round_to(width * h / w)
    return {
        "width": width,
        "height": height,
        "steps": tier["steps"],
        "cfg": tier.get("cfg", 1.0),
        "quality": resolved_quality,
        "label": f"{tier['label']} {width}x{height}",
        "megapixels": round(width * height / 1e6, 2),
        "supersampled": tier["scale"] > 1.0,
        "est_seconds": tier["est_seconds"],
    }


# Fixed profiles for the other image models in the local-AI plan.
# Each one is a drop-in dict for ComfyClient._apply_profile() and for the
# A1111 / Invoke / Fooocus clients (width, height, steps, cfg).
MODEL_PROFILES = {
    "flux_schnell": {"width": 1024, "height": 1024, "steps": 4, "cfg": 1.0},
    "sdxl_turbo": {"width": 1024, "height": 1024, "steps": 4, "cfg": 0.0},
    "sdxl_base": {"width": 1024, "height": 1024, "steps": 25, "cfg": 7.0},
}


def resolve_model_profile(name: str, platforms=None, quality: str = DEFAULT_QUALITY) -> dict:
    """Profile for a named model (flux_schnell, sdxl_turbo, sdxl_base).

    The width and height follow the platform aspect when the model allows it,
    while steps and cfg come from the model's preset. Falls back to the normal
    Qwen profile for an unknown name, so an old setting cannot crash a topic.
    """
    preset = MODEL_PROFILES.get((name or "").lower())
    if not preset:
        return resolve_profile(platforms, quality)
    base = resolve_profile(platforms, quality)
    return {**base, **preset, "quality": name, "label": f"{name} {preset['width']}x{preset['height']}"}

