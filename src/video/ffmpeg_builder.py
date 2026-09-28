"""FFmpeg video builder: Ken Burns images + sequential voiceover + burned-in
word-pop captions (ASS) + transitions + background music.

Output: 1080x1920 vertical MP4 per platform.
"""
from dataclasses import dataclass, field
from typing import List, Optional
from pathlib import Path
import os
import subprocess
import logging

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).parent.parent.parent


@dataclass
class SceneInput:
    image_path: str
    audio_path: str
    caption_text: str
    duration: float
    transition: str
    caption_position: str  # center | upper_third | lower_third
    word_timestamps: List[dict] = field(default_factory=list)


@dataclass
class RenderConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    transition_duration: float = 0.5
    # Silence inserted between narration clips. acrossfade() used to
    # cross-mix them, which is audible as two voices talking over each other.
    audio_gap: float = 0.5
    font_size: int = 96
    font_color: str = "&HFFFFFF"       # ASS BGR: white
    highlight_color: str = "&H2DA9F3"  # ASS BGR: accent orange
    outline_color: str = "&H80000000"  # ASS BGR: black
    outline_width: int = 3
    shadow_depth: int = 2
    fonts_dir: str = ""


def _ff_escape(path: str) -> str:
    """Escape a filesystem path for use inside an ffmpeg filter argument."""
    p = str(path).replace("\\", "/")
    return p.replace(":", "\\:").replace("'", "\\'")


def _probe_duration(audio_path: str, fallback: float) -> float:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
            capture_output=True, text=True, timeout=30)
        d = float(r.stdout.strip())
        if d > 0.5:
            return d
    except Exception as e:
        logger.warning(f"ffprobe failed for {audio_path}: {e}")
    return max(fallback, 1.0)


class FFmpegBuilder:
    # Names verified against ffmpeg 8.1 `xfade`. Note: xfade has `zoomin` but
    # no `zoomout`, so zoom_out maps to a real transition instead of failing.
    TRANSITION_MAP = {
        "crossfade": "fade",
        "zoom_in": "zoomin",
        "zoom_out": "fadefast",
        "slide_left": "slideleft",
        "slide_right": "slideright",
        "fade_white": "fadewhite",
    }

    # Anything not in this set falls back to a plain crossfade, so an unknown or
    # unsupported transition name can never fail an entire render.
    VALID_XFADE = {
        "fade", "fadeblack", "fadewhite", "fadefast", "fadeslow", "fadegrays",
        "wipeleft", "wiperight", "wipeup", "wipedown",
        "slideleft", "slideright", "slideup", "slidedown",
        "zoomin", "circleopen", "circleclose", "dissolve", "pixelize",
        "squeezeh", "squeezev", "coverleft", "coverright",
    }

    def __init__(self, style_bible: dict, platform: str, config: RenderConfig = None):
        self.style = style_bible
        self.platform = platform
        self.config = config or RenderConfig()
        self._apply_style_bible()
        plat = style_bible.get("platform_adjustments", {}).get(platform, {})
        self.safe_zone = plat.get("safe_zone", {"top": 150, "bottom": 280, "left": 80, "right": 80})

    # ------------------------------------------------------------------ style
    def _apply_style_bible(self):
        typo = self.style.get("typography", {})
        fonts = typo.get("fonts", {})
        family = fonts.get("primary", "Space Grotesk")
        self.font_family = family
        self.config.font_size = typo.get("font_size", 96) or 96
        colors = typo.get("colors", {})
        accent = colors.get("accent", "#F39C12")
        self.config.highlight_color = self._hex_to_ass(accent)
        if not self.config.fonts_dir:
            self.config.fonts_dir = os.getenv("FONTS_DIR", str(REPO_ROOT / "fonts"))

    @staticmethod
    def _hex_to_ass(hex_color: str) -> str:
        h = hex_color.lstrip("#")
        if len(h) == 8:  # RRGGBBAA -> drop alpha
            h = h[:6]
        if len(h) != 6:
            return "&HFFFFFF"
        r, g, b = h[0:2], h[2:4], h[4:6]
        return f"&H{b}{g}{r}".upper()

    def _font_file(self) -> str:
        """Resolve '<Family>-Bold.ttf' inside fonts dir (spaces stripped)."""
        base = self.font_family.replace(" ", "")
        for name in (f"{base}-Bold.ttf", f"{base}.ttf"):
            p = Path(self.config.fonts_dir) / name
            if p.exists():
                return str(p)
        return str(Path(self.config.fonts_dir) / f"{base}-Bold.ttf")

    # --------------------------------------------------------------- subtitles
    def _alignment(self, position: str) -> tuple:
        """>>> (ass_alignment, margin_v)."""
        sz = self.safe_zone
        if position == "upper_third":
            return 8, sz["top"]
        if position == "lower_third":
            return 2, sz["bottom"]
        return 5, 0

    def build_ass(self, scenes: List[SceneInput], durations: List[float],
                  ass_path: Path, starts: Optional[List[float]] = None) -> Path:
        """Word-pop captions: one big word at a time, positioned per scene.

        `starts` are the absolute on-screen times of each scene. They cannot be
        derived by summing durations, because the rendered timeline inserts
        silent beats between scenes and the picture is held across the
        transition overlap.
        """
        c = self.config
        lines = [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {c.width}",
            f"PlayResY: {c.height}",
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding",
        ]
        for pos in ("upper_third", "center", "lower_third"):
            align, margin_v = self._alignment(pos)
            lines.append(
                f"Style: cap_{pos},{self.font_family},{c.font_size},"
                f"{c.font_color},{c.highlight_color},{c.outline_color},&H80000000,"
                f"-1,0,0,0,100,100,0,0,1,{c.outline_width},{c.shadow_depth},"
                f"{align},60,60,{margin_v},1")

        lines += ["", "[Events]",
                  "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
                  "MarginV, Effect, Text"]
        offset = 0.0
        for index, (scene, dur) in enumerate(zip(scenes, durations)):
            style = f"cap_{scene.caption_position if scene.caption_position in ('upper_third', 'center', 'lower_third') else 'center'}"
            offset = starts[index] if starts else self._sum_to(index, durations)
            limit = offset + dur
            words = scene.word_timestamps or []
            if words:
                for w in words:
                    try:
                        s = offset + float(w["start"])
                        e = offset + float(w["end"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    # Never let a word linger past the end of its own scene.
                    e = min(e, limit)
                    if e <= s:
                        continue
                    text = str(w.get("word", "")).strip().replace("{", "").replace("}", "")
                    if not text:
                        continue
                    lines.append(
                        f"Dialogue: 0,{self._fmt_time(s)},{self._fmt_time(e)},"
                        f"{style},,0,0,0,,{text}")
            else:
                # Fallback: full narration for the whole scene
                text = (scene.caption_text or "").strip().replace("{", "").replace("}", "")
                if text:
                    lines.append(
                        f"Dialogue: 0,{self._fmt_time(offset)},"
                        f"{self._fmt_time(limit)},{style},,0,0,0,,{text}")

        ass_path.write_text("\n".join(lines), encoding="utf-8")
        return ass_path

    @staticmethod
    def _sum_to(index: int, durations: List[float]) -> float:
        return sum(durations[:index])

    @staticmethod
    def _fmt_time(sec: float) -> str:
        sec = max(sec, 0.0)
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        s = sec % 60
        return f"{h}:{m:02d}:{s:05.2f}"

    def _safe_transition(self, name: str) -> str:
        """Map a style-bible transition to a name this ffmpeg actually supports."""
        mapped = self.TRANSITION_MAP.get(name, "fade")
        if mapped not in self.VALID_XFADE:
            logger.warning(
                f"Transition '{name}' -> '{mapped}' unsupported by this ffmpeg; using fade"
            )
            return "fade"
        return mapped

    # ------------------------------------------------------------------ render
    def render_cover(self, image_path: str, title: str, output_path: str) -> str:
        """Platform cover: first-scene art + title bar. 1080x1920 JPG."""
        import subprocess as _sp
        c = self.config
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        safe_title = (title or "").replace(":", "꞉").replace("'", "’").replace("%", "％")
        font = _ff_escape(self._font_file())
        vf = (
            f"scale={c.width}:{c.height}:force_original_aspect_ratio=increase,"
            f"crop={c.width}:{c.height},"
            f"drawbox=y=ih-420:w=iw:h=420:color=black@0.55:t=fill,"
            f"drawtext=fontfile='{font}':text='{safe_title}':"
            f"fontsize=64:fontcolor=white:borderw=2:bordercolor=black@0.8:"
            f"x=(w-text_w)/2:y=h-280-text_h/2"
        )
        cmd = ["ffmpeg", "-y", "-i", image_path, "-vf", vf,
               "-frames:v", "1", "-q:v", "3", str(out)]
        r = _sp.run(cmd, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"Cover render failed: {r.stderr[-1000:]}")
        return str(out)

    def render(self, scenes: List[SceneInput], output_path: str,
               music_path: str = None, sfx_paths: List[str] = None) -> str:
        if not scenes:
            raise ValueError("No scenes to render")
        for s in scenes:
            if not Path(s.image_path).exists():
                raise FileNotFoundError(f"Scene image missing: {s.image_path}")
            if not Path(s.audio_path).exists():
                raise FileNotFoundError(f"Scene audio missing: {s.audio_path}")

        c = self.config
        durations = [_probe_duration(s.audio_path, s.duration) for s in scenes]
        n = len(scenes)
        xf = min(c.transition_duration, min(durations) / 3) if n > 1 else 0.0
        gap = min(c.audio_gap, max(0.0, min(durations) / 4)) if n > 1 else 0.0

        # Each non-final scene is followed by `gap` of silence, so no two lines
        # can overlap. The picture is held for that beat plus the transition
        # overlap, which xfade then consumes, keeping the video and audio
        # timelines exactly the same length with no narration trimmed.
        audio_slots = [d + (gap if i < n - 1 else 0.0) for i, d in enumerate(durations)]
        video_slots = [s + (xf if i < n - 1 else 0.0) for i, s in enumerate(audio_slots)]
        starts, running = [], 0.0
        for slot in audio_slots:
            starts.append(running)
            running += slot

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        ass_path = out.with_suffix(".ass")
        self.build_ass(scenes, audio_slots, ass_path, starts=starts)

        # ---- inputs: [2i]=image loop, [2i+1]=voice, [2n]=music, [2n+1..]=sfx
        inputs: List[str] = []
        for s, slot in zip(scenes, video_slots):
            inputs += ["-loop", "1", "-framerate", str(c.fps), "-t", f"{slot:.3f}",
                       "-i", s.image_path, "-i", s.audio_path]
        if music_path and Path(music_path).exists():
            inputs += ["-stream_loop", "-1", "-i", music_path]
            has_music = True
        else:
            has_music = False

        # ---- per-scene video (Ken Burns) + audio (narration + trailing silence)
        fc: List[str] = []
        for i, (d, slot) in enumerate(zip(durations, audio_slots)):
            fc.append(
                f"[{2*i}:v]scale={c.width*2}:{c.height*2}:force_original_aspect_ratio=increase,"
                f"crop={c.width*2}:{c.height*2},"
                f"zoompan=z='min(1+0.0012*on,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"s={c.width}x{c.height}:fps={c.fps},format=yuv420p[v{i}]")
            pad = max(0.0, slot - d)
            fc.append(
                f"[{2*i+1}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"apad,atrim=0:{d:.3f},apad=pad_dur={pad:.3f},asetpts=PTS-STARTPTS[a{i}]")

        # ---- video xfade chain, audio concat (never cross-faded)
        if n == 1:
            v_final, a_final = "v0", "a0"
        else:
            v_prev = "v0"
            running = video_slots[0]
            for i in range(1, n):
                trans = self._safe_transition(scenes[i - 1].transition)
                offset = running - xf
                fc.append(
                    f"[{v_prev}][v{i}]xfade=transition={trans}:duration={xf:.3f}:"
                    f"offset={offset:.3f}[vx{i}]")
                v_prev = f"vx{i}"
                running = running + video_slots[i] - xf
            v_final = v_prev
            audio_inputs = "".join(f"[a{i}]" for i in range(n))
            fc.append(f"{audio_inputs}concat=n={n}:v=0:a=1[aout0]")
            a_final = "aout0"

        # ---- captions burn-in (fontsdir so Windows fonts resolve)
        ass_arg = f"filename='{_ff_escape(str(ass_path))}'"
        if self.config.fonts_dir and Path(self.config.fonts_dir).exists():
            ass_arg += f":fontsdir='{_ff_escape(self.config.fonts_dir)}'"
        fc.append(f"[{v_final}]ass={ass_arg}[vsub]")

        # ---- music bed under voice
        if has_music:
            music_idx = 2 * n
            fc.append(
                f"[{music_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"volume=-18dB[mus]")
            fc.append(
                f"[{a_final}][mus]amix=inputs=2:duration=first:normalize=0,"
                f"alimiter=limit=0.95[aout]")
        else:
            fc.append(f"[{a_final}]alimiter=limit=0.95[aout]")

        cmd = ["ffmpeg", "-y", *inputs,
               "-filter_complex", ";".join(fc),
               "-map", "[vsub]", "-map", "[aout]",
               "-c:v", "libx264", "-preset", "medium", "-crf", "20",
               "-c:a", "aac", "-b:a", "128k",
               "-movflags", "+faststart",
               "-r", str(c.fps), str(out)]

        logger.info(f"Rendering {n} scenes -> {out}")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            logger.error(f"FFmpeg failed: {result.stderr[-3000:]}")
            raise RuntimeError(f"FFmpeg failed: {result.stderr[-2000:]}")
        return str(out)
