"""Renderer that combines generated video clips and scene audio into one reel.

Each scene holds a generated clip (motion) instead of a still image. This
renderer scales each clip to the target frame, joins the clips, joins the scene
audio, and muxes the two tracks with FFmpeg.

Opt-in: used only when `video_gen_engine` is set in config. The normal
image + Ken Burns path is untouched.
"""
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


def _ffmpeg_bin() -> str:
    from src.utils.config import settings
    exe = "ffmpeg.exe" if __import__("os").name == "nt" else "ffmpeg"
    candidate = Path(settings.ffmpeg_dir) / exe
    return str(candidate) if candidate.exists() else "ffmpeg"


class VideoGenRenderer:
    """Join generated scene clips + audio into a final mp4."""

    def __init__(self, width: int = 1080, height: int = 1920, fps: int = 24):
        self.width = width
        self.height = height
        self.fps = fps

    def render(
        self,
        clips: List[Dict],
        audio_tracks: List[Optional[Path]],
        output: Path,
        expected_duration: Optional[float] = None,
        cancel_check=None,
    ) -> Path:
        """Build the final video.

        clips: [{"path": Path, "duration": float}] one per scene.
        audio_tracks: one audio file per scene (same order).
        """
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        if not clips:
            raise ValueError("no clips to render")

        ffmpeg = _ffmpeg_bin()
        with tempfile.TemporaryDirectory(prefix="vg_render_") as tmp:
            tmpdir = Path(tmp)
            # 1. Normalise each clip to the target frame and trim to its scene.
            normalized = []
            for i, clip in enumerate(clips):
                if cancel_check is not None and cancel_check():
                    raise RuntimeError("video render cancelled")
                src = Path(clip["path"])
                if not src.exists():
                    raise FileNotFoundError(f"missing clip: {src}")
                dur = float(clip.get("duration") or 3.0)
                dest = tmpdir / f"clip_{i:03d}.mp4"
                vf = (
                    f"scale={self.width}:{self.height}:force_original_aspect_ratio=decrease,"
                    f"pad={self.width}:{self.height}:(ow-iw)/2:(oh-ih)/2:black,"
                    f"fps={self.fps},trim=duration={dur:.3f},setpts=PTS-STARTPTS"
                )
                cmd = [ffmpeg, "-y", "-i", str(src), "-an", "-vf", vf,
                       "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                       str(dest)]
                self._run(cmd)
                normalized.append(dest)

            # 2. Join the normalized clips.
            list_file = tmpdir / "clips.txt"
            list_file.write_text(
                "".join(f"file '{p.as_posix()}'\n" for p in normalized),
                encoding="utf-8")
            video_only = tmpdir / "video_only.mp4"
            self._run([ffmpeg, "-y", "-f", "concat", "-safe", "0",
                       "-i", str(list_file), "-c", "copy", str(video_only)])

            # 3. Join the scene audio.
            existing_audio = [Path(a) for a in audio_tracks if a and Path(a).exists()]
            if existing_audio:
                audio_list = tmpdir / "audio.txt"
                audio_list.write_text(
                    "".join(f"file '{p.as_posix()}'\n" for p in existing_audio),
                    encoding="utf-8")
                audio_only = tmpdir / "audio_only.wav"
                self._run([ffmpeg, "-y", "-f", "concat", "-safe", "0",
                           "-i", str(audio_list), "-c:a", "pcm_s16le",
                           str(audio_only)])
                cmd = [ffmpeg, "-y", "-i", str(video_only), "-i", str(audio_only),
                       "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                       "-c:a", "aac", "-b:a", "192k", "-shortest",
                       str(output)]
                self._run(cmd)
            else:
                self._run([ffmpeg, "-y", "-i", str(video_only), "-c", "copy",
                           str(output)])
        return output

    @staticmethod
    def _run(cmd: List[str]) -> None:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            tail = (proc.stderr or "")[-800:]
            raise RuntimeError(f"FFmpeg failed ({proc.returncode}): {tail}")
