"""Resolve ffmpeg/ffprobe binaries, preferring the H: install over C:.

The Chocolatey install lives on C: (nearly full) with binaries copied to
H:\\ffmpeg\\bin. System PATH still points at the C: shims and cannot be
changed without admin rights, so resolve explicitly: FFMPEG_DIR setting,
then H:\\ffmpeg\\bin, then plain PATH lookup.
"""
import os
import shutil
from pathlib import Path


def _bin_dir() -> str:
    env = os.getenv("FFMPEG_DIR", "")
    if env and Path(env).is_dir():
        return env
    try:
        from src.utils.config import settings
        if settings.ffmpeg_dir and Path(settings.ffmpeg_dir).is_dir():
            return settings.ffmpeg_dir
    except Exception:
        pass
    if Path("H:/ffmpeg/bin").is_dir():
        return "H:/ffmpeg/bin"
    return ""


def ffmpeg_exe() -> str:
    d = _bin_dir()
    candidate = str(Path(d) / "ffmpeg.exe") if d else ""
    if candidate and Path(candidate).is_file():
        return candidate
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe_exe() -> str:
    d = _bin_dir()
    candidate = str(Path(d) / "ffprobe.exe") if d else ""
    if candidate and Path(candidate).is_file():
        return candidate
    return shutil.which("ffprobe") or "ffprobe"
