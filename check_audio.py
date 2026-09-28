"""Check a rendered reel: stream lengths, and whether narration clips overlap.

Usage: venv\Scripts\python.exe check_audio.py <video.mp4> [<video.mp4> ...]
"""
import json
import subprocess
import sys


def probe(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def silence_windows(path: str, noise_db: int = -35, min_len: float = 0.25) -> list:
    """Windows where the audio is quieter than `noise_db`, via silencedetect."""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path, "-af",
         f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    windows = []
    for line in out.stderr.splitlines():
        if "silence_start" in line:
            windows.append([float(line.split("silence_start:")[1].split("|")[0]), None])
        elif "silence_end" in line and windows:
            windows[-1][1] = float(line.split("silence_end:")[1].split("|")[0])
    return [w for w in windows if w[1] is not None]


for path in sys.argv[1:]:
    info = probe(path)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    v_len = float(video["duration"])
    a_len = float(audio["duration"])
    print(f"\n{path}")
    print(f"  video {v_len:.2f}s  audio {a_len:.2f}s  drift {abs(v_len - a_len):.3f}s")
    print(f"  {video['width']}x{video['height']} @ {video.get('r_frame_rate')}")
    wins = silence_windows(path)
    print(f"  silent windows >=0.25s: {len(wins)}")
    for start, end in wins:
        print(f"    {start:6.2f}s -> {end:6.2f}s  ({end - start:.2f}s)")
