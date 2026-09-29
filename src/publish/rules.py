"""Per-platform publishing rules and validation.

Limits below are the conservative, documented values for each platform's
posting API as of 2026. They are enforced BEFORE any upload starts so a
rejected video fails fast with a clear reason instead of a cryptic API error.
"""
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass
class MediaInfo:
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    size_mb: float = 0.0
    ext: str = ""


@dataclass
class RuleViolation:
    level: str  # "error" (will be rejected) or "warn" (may underperform)
    message: str


@dataclass
class PlatformRules:
    key: str
    label: str
    min_duration_s: float
    max_duration_s: float
    aspect: str            # required aspect label, e.g. "9:16"
    aspect_tolerance: float
    max_size_mb: float
    formats: List[str]
    title_max: int
    description_max: int
    hashtags_max: int
    notes: List[str] = field(default_factory=list)


RULES: dict[str, PlatformRules] = {
    "youtube": PlatformRules(
        key="youtube", label="YouTube Shorts",
        min_duration_s=3, max_duration_s=180,
        aspect="9:16", aspect_tolerance=0.05,
        max_size_mb=2048, formats=[".mp4"],
        title_max=100, description_max=5000, hashtags_max=15,
        notes=[
            "Include #Shorts in the title or description to be shelved as a Short.",
            "Each upload costs ~1600 YouTube API quota units (default 10k/day ≈ 6 uploads).",
        ],
    ),
    "tiktok": PlatformRules(
        key="tiktok", label="TikTok",
        min_duration_s=3, max_duration_s=600,
        aspect="9:16", aspect_tolerance=0.05,
        max_size_mb=250, formats=[".mp4"],
        title_max=150, description_max=150, hashtags_max=10,
        notes=[
            "Your TikTok developer app must pass review for public posting; "
            "use SELF_ONLY privacy until it is approved.",
        ],
    ),
    "instagram": PlatformRules(
        key="instagram", label="Instagram Reels",
        min_duration_s=3, max_duration_s=900,
        aspect="9:16", aspect_tolerance=0.05,
        max_size_mb=1000, formats=[".mp4", ".mov"],
        title_max=0, description_max=2200, hashtags_max=30,
        notes=[
            "Needs an Instagram Business/Creator account linked to a Facebook Page.",
            "The video file must be reachable at a PUBLIC https URL (set PUBLIC_MEDIA_URL).",
        ],
    ),
    "facebook": PlatformRules(
        key="facebook", label="Facebook Reels",
        min_duration_s=4, max_duration_s=90,
        aspect="9:16", aspect_tolerance=0.08,
        max_size_mb=1024, formats=[".mp4"],
        title_max=0, description_max=2000, hashtags_max=10,
        notes=[
            "Posted to a Facebook Page (not a personal profile) via the Graph API.",
        ],
    ),
}


def probe_media(video_path: str) -> MediaInfo:
    """Duration/dimensions/size via ffprobe. Raises on unreadable files."""
    p = Path(video_path)
    if not p.is_file():
        raise FileNotFoundError(f"Video not found: {video_path}")
    try:
        from src.utils.media import ffprobe_exe
        kwargs = {}
        if os.name == "nt":
            import subprocess as _sp
            si = _sp.STARTUPINFO()
            si.dwFlags |= _sp.STARTF_USESHOWWINDOW
            kwargs = {"startupinfo": si, "creationflags": _sp.CREATE_NO_WINDOW}
        r = subprocess.run(
            [ffprobe_exe(), "-v", "error", "-show_entries",
             "format=duration,size:stream=width,height",
             "-of", "default=noprint_wrappers=1", str(p)],
            capture_output=True, text=True, timeout=30, **kwargs)
    except FileNotFoundError:
        raise RuntimeError("ffprobe not found on PATH")
    info = MediaInfo(ext=p.suffix.lower(), size_mb=p.stat().st_size / 1e6)
    for line in r.stdout.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        try:
            if k == "duration":
                info.duration_s = float(v)
            elif k == "width" and not info.width:
                info.width = int(v)
            elif k == "height" and not info.height:
                info.height = int(v)
        except ValueError:
            pass
    return info


def count_hashtags(text: str) -> int:
    return sum(1 for w in (text or "").split() if w.startswith("#"))


def validate(platform: str, video_path: str, title: str = "",
             description: str = "") -> tuple[MediaInfo, List[RuleViolation]]:
    """Check a video + copy against a platform's rules. Errors block posting."""
    if platform not in RULES:
        raise ValueError(f"Unsupported platform: {platform}")
    rules = RULES[platform]
    info = probe_media(video_path)
    problems: List[RuleViolation] = []

    if info.ext not in rules.formats:
        problems.append(RuleViolation("error", f"Format {info.ext} not accepted (use {', '.join(rules.formats)})"))
    if info.duration_s < rules.min_duration_s:
        problems.append(RuleViolation(
            "error", f"Too short: {info.duration_s:.1f}s (minimum {rules.min_duration_s:g}s)"))
    if info.duration_s > rules.max_duration_s:
        problems.append(RuleViolation(
            "error", f"Too long: {info.duration_s:.1f}s (maximum {rules.max_duration_s:g}s)"))
    if info.width and info.height:
        ratio = info.width / info.height
        if abs(ratio - 9 / 16) > rules.aspect_tolerance:
            problems.append(RuleViolation(
                "warn", f"Aspect is {info.width}x{info.height}, not vertical 9:16 — may be cropped/letterboxed"))
    if info.size_mb > rules.max_size_mb:
        problems.append(RuleViolation(
            "error", f"File is {info.size_mb:.0f}MB (limit {rules.max_size_mb:g}MB)"))
    if rules.title_max and len(title or "") > rules.title_max:
        problems.append(RuleViolation(
            "error", f"Title is {len(title)} chars (limit {rules.title_max})"))
    if len(description or "") > rules.description_max:
        problems.append(RuleViolation(
            "error", f"Description is {len(description)} chars (limit {rules.description_max})"))
    n_tags = count_hashtags(f"{title} {description}")
    if n_tags > rules.hashtags_max:
        problems.append(RuleViolation(
            "warn", f"{n_tags} hashtags (recommended max {rules.hashtags_max})"))
    return info, problems


def blocking_errors(problems: List[RuleViolation]) -> List[str]:
    return [p.message for p in problems if p.level == "error"]
