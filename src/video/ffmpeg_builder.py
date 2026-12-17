"""FFmpeg video builder: Ken Burns images + sequential voiceover + burned-in
word-pop captions (ASS) + transitions + background music.

Output: 1080x1920 vertical MP4 per platform.
"""
from dataclasses import dataclass, field
from typing import List, Optional
from pathlib import Path
import os
import re
import subprocess
import time
import functools
import logging

from src.utils.cancellation import JobCancelled
from src.utils.media import ffmpeg_exe, ffprobe_exe

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).parent.parent.parent


def _silent_spawn_kwargs() -> dict:
    """No console windows on Windows: renders run for minutes and each
    spawned ffmpeg/ffprobe would otherwise flash (or park) a terminal."""
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return {"startupinfo": si, "creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def silent_spawn_kwargs() -> dict:
    """Public alias, for the modules that also shell out.

    nvidia-smi and pm2 are console programs too, and both are called on a poll
    -- so without this, watching the dashboard flashed a window every few
    seconds. The helper lived here and only the render path used it.
    """
    return _silent_spawn_kwargs()


@dataclass
class SceneInput:
    image_path: str
    audio_path: str
    caption_text: str
    duration: float
    transition: str
    caption_position: str  # center | upper_third | lower_third
    word_timestamps: List[dict] = field(default_factory=list)


# How a scene's line appears on screen.
#   word     one word at a time, the classic reel style
#   sentence the whole line, held for the length of the scene
#   karaoke  the whole line with the word being spoken tinted
CAPTION_MODES = ("word", "sentence", "karaoke")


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
    # A whole line does not fit at the word size: that one is sized for a
    # single word. Sentence and karaoke captions are set at this fraction of
    # it, and the text is wrapped to the resulting line width. 0.68 of 72px
    # (the size the style bibles set) is 49px, which fits a 20-word line in
    # three rows inside a 1080 frame.
    line_font_scale: float = 0.68
    min_font_size: int = 40
    # Widest text block, in px, for a wrapped caption line. Kept inside the
    # platform safe zone (80px a side at 1080) so nothing important is hidden
    # behind a platform's own UI.
    caption_width: int = 880
    # Rows allowed in a single caption, and the point of the setting: a clause
    # too long for this is not drawn as a tall block and is not cut off either,
    # it is shown as successive captions of this many rows, each held for the
    # time its own words are spoken. At 1 a caption is one line and a long
    # sentence advances line by line.
    max_caption_lines: int = 4
    # Caption fade in/out, in ms. Hard cuts make captions pop; a short fade
    # makes swaps feel smooth. Each event clamps the fade to a third of its
    # own duration, so sub-second karaoke word flashes only soften slightly
    # instead of dissolving into mush.
    caption_fade_ms: int = 120
    font_color: str = "&HFFFFFF"       # ASS BGR: white
    highlight_color: str = "&H2DA9F3"  # ASS BGR: accent orange
    outline_color: str = "&H80000000"  # ASS BGR: black
    outline_width: int = 3
    shadow_depth: int = 2
    # libass emboldens a face whenever the ASS style sets Bold, and the style
    # line set it unconditionally, so every caption was drawn bold. The bibles
    # each asked for weights [400, 600, 700] and that was never read, so the
    # weight is their call now.
    bold: bool = True
    # ASS character spacing, in pixels at PlayRes scale. Tracking is most of
    # what separates a display caption from default subtitle text.
    letter_spacing: float = 0.0
    fonts_dir: str = ""
    # Ken Burns is rendered above the output size and downscaled at the end.
    # A zoom pans a window across the source, and at 1x that window moves in
    # whole-pixel steps, so the drift shows as a faint judder on any straight
    # line in the picture. Oversampling and resampling down cuts it (motion
    # variance: 1.0x 17.0%, 1.5x 12.6%, 2.0x 11.2%) and costs time:
    # measured on 8 scenes / 69s, 1.0x is 51s, 1.5x is 90s, 2.0x is 122s.
    #
    # This is 1.0 again. Oversampling was tried and measured, and 39 seconds
    # per reel for the last few points of judder was not a good trade -- the
    # eased, scene-normalised zoom is what fixed the motion, and it costs
    # nothing. Set 1.5 or 2.0 if judder ever matters more than the wait.
    supersample: float = 1.0
    # Total zoom across a scene, as a fraction: 0.12 means 1.0 -> 1.12. Applied
    # over the scene's own length with an ease, so it never stalls partway.
    zoom_amount: float = 0.12
    # The float. On top of the zoom, the camera window drifts sideways and
    # bobs vertically by these fractions of the window's own travel. Both are
    # driven by the same smoothstep ease as the zoom -- zero velocity at the
    # first frame and the last, so the picture starts and ends motionless and
    # nothing jolts under a cut. 0 on either turns that axis off.
    #
    # At zoom=1 the window covers the whole frame, so a small drift amount
    # only becomes visible as the zoom grows; the easing makes it arrive
    # gently rather than stepping in.
    drift_amount: float = 0.35
    float_bob: float = 0.18
    # Unsharp amount applied after the upscale (see the filter graph). 0 turns
    # it off. Above about 1.0 the flat vector art this pipeline draws starts to
    # halo along its outlines, which is worse than the softness it fixes.
    sharpen: float = 0.6
    # "auto" uses NVENC when the GPU encoder exists, else libx264.
    encoder: str = "auto"
    x264_preset: str = "medium"
    nvenc_preset: str = "p7"
    # Constant quality, lower is better, with a ceiling on the bitrate.
    #
    # cq 20 was the old default. Pushing quality here feels like the obvious
    # way to make a video sharper, but measured on a real topic it is not: the
    # file went from 4 MB to 108 MB and the picture no sharper, because every
    # platform re-encodes on upload, so the extra bits are spent on karaoke
    # caption edges and transition motion that are then thrown away. Bitrate
    # buys file size here, not detail.
    #
    # The detail that does survive a re-encode is resolution, resampling and
    # motion, so those carry the quality work: see supersample, zoom_amount and
    # the image tier. This is set to 18 with a ceiling so the encode keeps
    # edges without running away on caption-heavy scenes.
    nvenc_cq: int = 18
    nvenc_maxrate: str = "8M"
    nvenc_bufsize: str = "16M"
    # libx264 equivalent, used when there is no GPU encoder.
    x264_crf: int = 18
    x264_maxrate: str = "8M"


def _nvenc_available() -> bool:
    """True when this ffmpeg build can actually open h264_nvenc."""
    return _nvenc_probe()


@functools.lru_cache(maxsize=1)
def _nvenc_probe() -> bool:
    import subprocess as _sp
    try:
        r = _sp.run(
            [ffmpeg_exe(), "-hide_banner", "-f", "lavfi", "-i",
             "nullsrc=s=1080x1920:d=1:r=30", "-t", "1", "-c:v", "h264_nvenc",
             "-f", "null", "-"],
            capture_output=True, timeout=60, **_silent_spawn_kwargs())
        return r.returncode == 0
    except Exception:
        return False


def _ff_escape(path: str) -> str:
    """Escape a filesystem path for use inside an ffmpeg filter argument."""
    p = str(path).replace("\\", "/")
    return p.replace(":", "\\:").replace("'", "\\'")


def _probe_duration(audio_path: str, fallback: float) -> float:
    try:
        r = subprocess.run(
            [ffprobe_exe(), "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
            capture_output=True, text=True, timeout=30,
            **_silent_spawn_kwargs())
        d = float(r.stdout.strip())
        if d > 0.5:
            return d
    except Exception as e:
        logger.warning(f"ffprobe failed for {audio_path}: {e}")
    return max(fallback, 1.0)


def _ffmpeg_error(stderr: str, limit: int = 1500) -> str:
    """The part of FFmpeg's log that says why it failed.

    FFmpeg prints the real error early and then keeps logging banner, font and
    filter chatter, so the tail of the log is the least useful part of it. One
    recorded failure reported 'Using font provider directwrite' and nothing
    else, because the tail happened to be font noise. Read the lines that say
    something went wrong, not the last N characters.
    """
    if not stderr:
        return "no output from ffmpeg"
    interesting = [
        line for line in stderr.splitlines()
        if re.search(
            r"error|invalid|failed|cannot|unable|not found|no such|"
            r"missing|denied|exceeds|unsupported|abort|out of memory|"
            r"invalid argument|conversion failed",
            line, re.I)
    ]
    if not interesting:
        # Nothing matched: fall back to the last few lines, which is better
        # than an empty message but still say so.
        tail = [ln for ln in stderr.splitlines() if ln.strip()][-6:]
        return " | ".join(tail) or "ffmpeg exited non-zero with no log output"
    return " | ".join(interesting[:12])[:limit]


def _commit_output(tmp_out: Path, out: Path, attempts: int = 6) -> bool:
    """Move the finished render onto its final name, retrying while it is locked.

    On Windows a rename over an existing file fails with WinError 5 while
    anything holds a handle on it: the outputs page reading it, Explorer
    previewing the thumbnail, or Defender scanning a file that was just
    written. The encode is already complete at this point, so failing here
    threw away a finished video over a lock that clears in a second or two.

    Retry with a short pause, and if the destination stays locked, keep the
    finished render under its .partial name rather than deleting it. A stray
    .partial is harmless -- the outputs probe ignores that suffix -- and
    losing the video is not. Returns True when the file is at its final name.
    """
    for attempt in range(1, attempts + 1):
        try:
            os.replace(tmp_out, out)
            return True
        except PermissionError as e:
            if attempt == attempts:
                # Access denied, not sharing violation: the destination cannot
                # be replaced at all, so a different name is the only way to
                # keep what was rendered.
                logger.warning(
                    "Could not move %s onto %s (%s); keeping the finished render "
                    "at the .partial name", tmp_out.name, out.name, e)
                return False
            wait = attempt * 1.5
            logger.warning(
                "%s is locked (WinError 5); retrying the move in %.1fs "
                "(attempt %d/%d)", out.name, wait, attempt, attempts)
            time.sleep(wait)
        except OSError as e:
            logger.warning("Could not move %s onto %s: %s", tmp_out.name, out.name, e)
            return False


# Output size per platform. The three reel formats are 9:16; feed posts are
# 4:5 and square posts are 1:1, which is what Instagram and Facebook accept for
# a non-reel post and what the image aspect table already knows how to generate.
#
# Size is set here rather than at the call site so a platform cannot be added
# to the UI and then silently render at the wrong shape -- the frame the Ken
# Burns zoom runs in, the caption safe area and the encode all read from one
# place. A platform that is not listed keeps the 9:16 default rather than
# failing, so an old topic with an unknown platform still renders.
PLATFORM_SIZES = {
    "tiktok": (1080, 1920),                # 9:16
    "youtube_shorts": (1080, 1920),       # 9:16
    "instagram_reels": (1080, 1920),      # 9:16
    "facebook_reels": (1080, 1920),       # 9:16
    "instagram_feed_4x5": (1080, 1350),   # 4:5 non-reel
    "instagram_square": (1080, 1080),     # 1:1 non-reel
}


def platform_size(platform: str) -> tuple:
    return PLATFORM_SIZES.get(platform, (1080, 1920))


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
        "split_slide": "slideleft",
        "quick_zoom": "zoomin",
        "upward_push": "slideup",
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
        # The frame the zoom runs in follows the platform, so a 4:5 or square
        # post is rendered at its own shape rather than a 9:16 one with the
        # sides cropped off afterwards. An explicit config still wins, so a
        # caller asking for a specific size is obeyed.
        if config is None:
            w, h = platform_size(platform)
            config = RenderConfig(width=w, height=h)
        self.config = config
        self._apply_style_bible()
        plat = style_bible.get("platform_adjustments", {}).get(platform, {})
        self.safe_zone = plat.get("safe_zone", {"top": 150, "bottom": 280, "left": 80, "right": 80})
        # The default safe zone is stated for 1920 tall. On a shorter frame the
        # bottom inset eats a third of the picture, so it scales with the
        # height instead of being carried over.
        if plat.get("safe_zone") is None:
            scale = self.config.height / 1920.0
            self.safe_zone = {
                "top": int(150 * scale),
                "bottom": int(280 * scale),
                "left": 80,
                "right": 80,
            }

    # ------------------------------------------------------------------ style
    def _apply_style_bible(self):
        typo = self.style.get("typography", {})
        fonts = typo.get("fonts", {})
        family = fonts.get("primary", "Space Grotesk")
        self.font_family = family
        self.config.font_size = typo.get("font_size", 96) or 96
        # How the wrapped-line size is derived from the word size, and the
        # floor under it, were fixed constants. They are per-bible now because
        # a smaller face wraps differently and a long line has to be able to
        # go below the old 40px floor to stay inside the caption column.
        self.config.line_font_scale = float(
            typo.get("line_font_scale") or self.config.line_font_scale)
        self.config.min_font_size = int(
            typo.get("min_font_size") or self.config.min_font_size)
        self.config.letter_spacing = float(typo.get("letter_spacing") or 0.0)
        self.config.max_caption_lines = int(
            typo.get("max_caption_lines") or self.config.max_caption_lines)
        # A face heavy enough not to need smearing is drawn bold; a lighter one
        # is not. libass fakes bold by smearing the outline, which is what made
        # the old captions look heavy: SpaceGrotesk-Bold.ttf is a Light cut and
        # the style line asked for bold on top of it. An explicit `bold` still
        # wins over the weight.
        weight = int(typo.get("weight") or 400)
        bold = typo.get("bold")
        self.config.bold = (weight >= 600) if bold is None else bool(bold)
        # The face to load. `font_file` names the file outright, because the
        # family a TTF reports and the name it ships under are often different
        # things -- Jost_300Light.ttf reports the family "Jost Light" -- and
        # guessing between the two can quietly load a different cut.
        self.font_file = typo.get("font_file") or None
        # The stroke block was only ever fed to the LLM as prompt text, so the
        # outline was whatever the default happened to be. A light face is
        # unreadable over a busy illustration without a real one, so the width
        # the bible asks for is now the width that gets drawn.
        stroke = typo.get("stroke") or {}
        if stroke.get("width") is not None:
            self.config.outline_width = int(stroke["width"])
        colors = typo.get("colors", {})
        accent = colors.get("accent", "#F39C12")
        self.config.highlight_color = self._hex_to_ass(accent)
        # Motion is a style call too: a children's bible may want more float,
        # a news bible none. The block is optional and the config defaults win
        # when a bible does not mention it.
        motion = self.style.get("motion", {}) or {}
        if motion.get("drift_amount") is not None:
            self.config.drift_amount = float(motion["drift_amount"])
        if motion.get("float_bob") is not None:
            self.config.float_bob = float(motion["float_bob"])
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
        """Resolve the caption face to a file inside fonts dir.

        `font_file` names the file outright and wins. Otherwise the family is
        looked up as '<Family>-Bold.ttf' then '<Family>.ttf'. There is no
        weight-suffixed guess: the name a TTF ships under and the family it
        reports are frequently different things, and a wrong guess loads a
        different cut without saying so.

        A family with no file on disk used to be returned as a path that does
        not exist, and FFmpeg's only complaint was a font line buried in its
        log. Raising here says exactly which font is missing, which is the one
        thing needed to fix it.
        """
        fonts_dir = Path(self.config.fonts_dir)
        if self.font_file:
            p = fonts_dir / self.font_file
            if p.exists():
                return str(p)
            logger.warning(
                "typography.font_file %r is not in %s; falling back to the "
                "family lookup", self.font_file, fonts_dir)

        base = self.font_family.replace(" ", "")
        for name in (f"{base}-Bold.ttf", f"{base}.ttf"):
            p = fonts_dir / name
            if p.exists():
                return str(p)
        # Fall back to any installed bold face so a renamed font family
        # degrades to a different typeface rather than failing the render.
        if fonts_dir.is_dir():
            available = sorted(fonts_dir.glob("*-Bold.ttf"))
            if available:
                logger.warning(
                    "Font family %r has no file in %s; using %s instead",
                    self.font_family, fonts_dir, available[0].name)
                return str(available[0])
        raise FileNotFoundError(
            f"No font file for family {self.font_family!r} in {fonts_dir}. "
            f"Install a '<Family>-Bold.ttf' or '<Family>.ttf' there, set "
            f"typography.font_file, or set FONTS_DIR. "
            f"Present: {[p.name for p in fonts_dir.glob('*.ttf')] if fonts_dir.is_dir() else 'no fonts directory'}"
        )

    # --------------------------------------------------------------- subtitles
    def _finish_chain(self, total_seconds: float = 0.0) -> str:
        """An optional final grade, for a bible that asks for one.

        Written as a filter string, so a niche can add its own look without
        this knowing what the look is. `look.finish_chain` in the bible is used
        verbatim, with `(dur-N)` resolved to a real number first: the filters
        that take a start time will not evaluate an expression, and
        `alpha` on `fade` is a boolean rather than a float in this build of
        ffmpeg. Both were found by a render failing rather than by reading a
        document, so the substitution is done here rather than trusting the
        bible to avoid the syntax.
        """
        raw = (self.style.get("look") or {}).get("finish_chain") or ""
        chain = raw.strip()
        if not chain or chain in ("none", "null"):
            return ""
        # (dur-0.5) -> the real start time. Clamped so a clip shorter than the
        # fade-out would otherwise ask ffmpeg to start past its own end.
        start = max(0.0, round(total_seconds - 0.5, 3))
        chain = re.sub(r"\(dur\s*-\s*([\d.]+)\)",
                       lambda m: str(max(0.0, round(total_seconds - float(m.group(1)), 3))),
                       chain)
        chain = re.sub(r"\(dur\)", f"{round(total_seconds, 3)}", chain)
        if len(chain) > 1200:
            logger.warning("look.finish_chain is very long (%d chars); using it "
                           "as written", len(chain))
        return chain

    def _font_size_for(self, mode: str) -> int:
        """Point size for a caption mode.

        The word style is sized for one word, which is about a third of the
        width a 20-word line needs. Whole-line modes are set smaller, with a
        floor so a very long line cannot become unreadable mush.
        """
        c = self.config
        if mode not in ("sentence", "karaoke"):
            return c.font_size
        scaled = int(round(c.font_size * c.line_font_scale))
        return max(c.min_font_size, min(c.font_size, scaled))

    def _chars_per_line(self, font_size: int) -> int:
        """Rough characters that fit in the caption column at this size.

        This is a per-glyph width estimate, and it has to be an over-estimate
        for the face in use or the line overflows the column.

        It was not. The old constant, 0.42em, came from a 0.37em measurement on
        one face, and the bibles moved to Space Grotesk drawn bold: libass fakes
        bold by smearing the outline, which widens every glyph. Measured on a
        real frame through this pipeline, that face costs about 21.5px per
        character at 46px, i.e. 0.47em -- so 0.42 was optimistic, a 45
        character line was laid out at 880px and drawn at 945, and it ran to
        x=66 and x=1011 on a frame whose safe zone is 75 to 1005. The tail of
        every long caption sat under the platform's own UI.

        0.47 is that measurement. It costs a couple of characters per line for
        the narrower faces, which is the right way round: a slightly short line
        is invisible, a clipped one loses words off both edges.
        """
        c = self.config
        width = min(c.caption_width, c.width - 2 * 60)
        return max(8, int(width / (0.47 * font_size)))

    def _wrap_tokens(self, tokens: List[str], font_size: int) -> List[List[str]]:
        """Split tokens into lines that fit, then even out the block.

        Balanced because a naive greedy fill leaves a two-word last line, which
        looks broken on screen -- but the balancing pass only ever moves a
        word when the line giving it up still has at least one left and the
        line receiving it stays inside the budget. An earlier version balanced
        by count alone and produced 75-character lines against a 60 budget.
        """
        budget = self._chars_per_line(font_size)
        rows: List[List[str]] = []
        current: List[str] = []
        for token in tokens:
            candidate = current + [token]
            if len(self._join_words(candidate)) <= budget or not current:
                current = candidate
            else:
                rows.append(current)
                current = [token]
        if current:
            rows.append(current)
        if len(rows) <= 1:
            return rows

        # Move words down while it evens the block without breaking the budget.
        for _ in range(len(tokens)):
            moved = False
            for i in range(len(rows) - 1):
                here, nxt = rows[i], rows[i + 1]
                if len(here) < 2:
                    continue
                trimmed = self._join_words(here[:-1])
                grown = self._join_words(here[-1:] + nxt)
                if len(grown) > budget:
                    continue
                if len(trimmed) and len(trimmed) < len(self._join_words(nxt)):
                    rows[i] = here[:-1]
                    rows[i + 1] = [here[-1]] + nxt
                    moved = True
            if not moved:
                break
        return [r for r in rows if r]

    @staticmethod
    def _rejoin(tokens: List[str], rows: List[List[str]]) -> str:
        """Re-emit tokens with the line breaks from `rows` (\\N between them)."""
        out, i = [], 0
        for row in rows:
            out.append(FFmpegBuilder._join_words(tokens[i:i + len(row)]))
            i += len(row)
        return "\\N".join(p for p in out if p)

    def _wrap(self, text: str, font_size: int) -> str:
        """Wrap a caption line to the frame, shrinking it if it will not fit."""
        c = self.config
        tokens = [t for t in (text or "").split() if t]
        if not tokens:
            return ""

        rows = self._wrap_tokens(tokens, font_size)
        if len(rows) <= c.max_caption_lines:
            return self._rejoin(tokens, rows)

        # Too many lines for the room there is. It used to join them all onto one
        # line, which fits at 66px and overflows the frame at 84 -- and an
        # overflowing caption is not merely clipped: the block grows past its own
        # box, so the text shifts sideways as the karaoke highlight walks through
        # it. A caption that moves is worse than one that is a shade smaller.
        #
        # So it shrinks, down to the floor, and wraps at whatever size finally
        # fits. That keeps the larger size where it fits and gives it up only
        # on the sentences that need the room.
        shrunk = font_size
        while shrunk > c.min_font_size:
            shrunk = max(c.min_font_size, int(shrunk * 0.94))
            rows = self._wrap_tokens(tokens, shrunk)
            if len(rows) <= c.max_caption_lines:
                return self._rejoin(tokens, rows)

        # Still too long at the floor. Wrap it onto as many lines as it needs
        # rather than cutting words: "savings loses value every" is a different
        # sentence from "savings loses value every single day", and a caption
        # that has quietly dropped its last two words is worse than one that is
        # a line taller than usual. max_caption_lines is a target, not a limit
        # on meaning.
        return self._rejoin(tokens, rows)

    _NO_BREAK = frozenset({
        "mr.", "mrs.", "ms.", "dr.", "st.", "jr.", "sr.",
        "e.g.", "i.e.", "vs.", "etc.", "no.", "fig.", "approx.", "est.",
    })

    @classmethod
    def _is_clause_break(cls, token: str) -> bool:
        """True when a token ends a caption segment.

        Commas (and ;:) always break, and so does the end of a sentence —
        otherwise a two-sentence narration with no commas stays glued into
        one block. Abbreviations and decimals never break.
        """
        stripped = token.strip()
        if stripped.endswith((",", ";", ":")) or stripped in {",", ";", ":"}:
            return True
        low = stripped.lower()
        if low in cls._NO_BREAK:
            return False
        if re.search(r"\d\.\d$", stripped):
            return False
        return bool(re.search(r"[.!?…]+[\"'”’)]?$", stripped))

    @staticmethod
    def _drop_break_char(tokens: List[str]) -> List[str]:
        """Remove the comma that ended a clause from the text that is shown."""
        if not tokens:
            return tokens
        last = tokens[-1].strip()
        if last in {",", ";", ":"}:
            return tokens[:-1]
        if last.endswith((",", ";", ":")):
            tokens = list(tokens)
            tokens[-1] = last.rstrip(",;:")
        return tokens

    def _segment_by_clause(self, sentence: str, words: List[dict],
                           font_size: int, limit: float) -> List[dict]:
        """Split a line into caption segments, timed to speech.

        Breaks on commas AND sentence ends, so neither a long comma-joined
        line nor two plain sentences ever sit in one block. Each segment
        carries the words inside it, so sentence mode can hold the clause
        for exactly the span it is spoken over, and karaoke can tint the
        word being spoken inside that clause.
        """
        tokens = self._align_to_sentence(sentence, words)
        if not tokens:
            return []
        if not any(self._is_clause_break(t) for t in tokens):
            # No punctuation survived (Whisper strips it when its word count
            # misses the narration's): fall back to the narration's own
            # sentence map so multi-sentence lines still split.
            split = self._split_by_narration_sentences(sentence, words)
            if split:
                return [seg
                        for text, span in split if text and span
                        for seg in self._segments_within_row_budget(
                            text.split(), span, font_size)]


        segments: List[dict] = []
        current: List[str] = []
        start_index = 0
        for index, token in enumerate(tokens):
            current.append(token)
            if not self._is_clause_break(token):
                continue
            span = words[start_index:index + 1]
            if not span:
                start_index = index + 1
                current = []
                continue
            # The comma is the breakpoint, not part of what is read: the next
            # segment starts a new line, so carrying the mark would leave a
            # dangling comma on screen.
            current = self._drop_break_char(current)
            segments.extend(self._segments_within_row_budget(current, span, font_size))
            current = []
            start_index = index + 1

        if current:
            span = words[start_index:]
            if not span:
                # Words ran out before the text did (Whisper dropped some):
                # hold the tail for the rest of the scene.
                start = segments[-1]["end"] if segments else words[0]["start"]
                span = [{"start": start, "end": limit}]
            segments.extend(self._segments_within_row_budget(current, span, font_size))
        return [s for s in segments if s["text"]]

    def _make_segment(self, tokens: List[str], span: List[dict],
                      font_size: int) -> dict:
        """One timed caption block from display tokens + their word timings."""
        return {
            "text": self._wrap(self._join_words(tokens), font_size),
            "tokens": list(tokens),
            "rows": self._wrap_tokens(list(tokens), font_size),
            "start": span[0]["start"],
            "end": span[-1]["end"],
            "words": [(w["start"], w["end"], tokens[i])
                      for i, w in enumerate(span) if i < len(tokens)],
        }

    def _segments_within_row_budget(self, tokens: List[str], span: List[dict],
                                    font_size: int) -> List[dict]:
        """A clause as one or more captions, none taller than the row budget.

        A clause that needs more rows than `max_caption_lines` used to be drawn
        as one tall block, and `_wrap` dropped whatever would not fit, so the
        tail of the sentence was never said on screen. It is split here instead,
        and each part is held for the time its own words are spoken, so the
        captions still advance with the voice. At a budget of one row this is
        what makes a caption a single line that hands over to the next line
        rather than a whole sentence held at once.
        """
        rows = self._wrap_tokens(list(tokens), font_size)
        budget = max(1, self.config.max_caption_lines)
        if len(rows) <= budget:
            return [self._make_segment(tokens, span, font_size)]

        out: List[dict] = []
        used = 0
        for first in range(0, len(rows), budget):
            chunk = [t for row in rows[first:first + budget] for t in row]
            if not chunk:
                continue
            part = span[used:used + len(chunk)]
            if not part:
                # Fewer timings than tokens (Whisper dropped words): hold this
                # part for the span the previous one covered rather than
                # dropping the text.
                part = [span[-1]] if span else []
            if not part:
                continue
            out.append(self._make_segment(chunk, part, font_size))
            used += len(chunk)
        return out

    def _timed_displays(self, text: str, font_size: int,
                        start: float, end: float) -> List[tuple]:
        """Split untimed text into successive captions across a span.

        Used when there are no word timings to cut on, so the rows are spread
        over the scene in proportion to their length instead of all landing on
        the first frame or being cut off at the row budget.
        """
        tokens = [t for t in (text or "").split() if t]
        if not tokens:
            return []
        rows = self._wrap_tokens(tokens, font_size)
        budget = max(1, self.config.max_caption_lines)
        groups = [rows[i:i + budget] for i in range(0, len(rows), budget)]
        groups = [[t for row in g for t in row] for g in groups]
        groups = [g for g in groups if g]
        if not groups:
            return []
        total = sum(len(g) for g in groups)
        out, at = [], start
        span = max(0.0, end - start)
        for i, group in enumerate(groups):
            if i == len(groups) - 1:
                stop = end
            else:
                stop = at + span * (len(group) / total)
            out.append((at, stop, self._rejoin(group, self._wrap_tokens(group, font_size))))
            at = stop
        return out

    @staticmethod
    def _split_sentences(text: str) -> List[List[str]]:
        """Split narration into sentences (word lists), dropping empties."""
        out = []
        for chunk in re.split(r"(?<=[.!?…])\s+", (text or "").strip()):
            words = [t for t in chunk.split() if t]
            if words:
                out.append(words)
        return out

    def _split_by_narration_sentences(self, sentence: str,
                                      words: List[dict]) -> List[tuple]:
        """Group timed words by the narration's own sentence breaks.

        Used when the aligned tokens carry no punctuation (Whisper strips it
        whenever its word count misses the narration's). Words keep their true
        timestamps; only the grouping is proportional: each narration sentence
        claims timed words in proportion to its word count.
        """
        sentences = self._split_sentences(sentence)
        if len(sentences) < 2 or not words:
            return []
        counts = [len(s) for s in sentences]
        total = sum(counts)
        groups: List[tuple] = []
        cursor = 0
        for index, want in enumerate(counts):
            if index == len(counts) - 1:
                take = words[cursor:]
            else:
                take = words[cursor:cursor + max(1, round(len(words) * want / total))]
                cursor += len(take)
            # Display what was actually spoken; punctuation is gone with
            # Whisper, but the grouping still follows the written sentences.
            groups.append((self._join_words([w["text"] for w in take]), take))
        return groups

    def _highlight(self, tokens: List[str], index: int, rows, c) -> str:
        """The clause as displayed, with one word tinted.

        Colour only, never bold. Turning bold on mid-sentence changes the
        glyph widths, so every word re-flowed the line and the caption visibly
        jumped (and blinked as libass swapped between two layouts) once per
        spoken word. A colour change leaves the metrics alone, so only the tint
        moves.
        """
        marked = list(tokens)
        marked[index] = f"{{\\c{c.highlight_color}}}{tokens[index]}{{\\c{c.font_color}}}"
        return self._rejoin(marked, rows)

    @staticmethod
    def _join_words(parts: List[str]) -> str:
        return " ".join(p for p in parts if p).strip()

    def _usable_words(self, scene: SceneInput, offset: float, limit: float) -> List[dict]:
        """Word timings for one scene, clamped to the scene and made continuous.

        Whisper reports natural pauses between words. If a caption event ended
        when its word ended, the text vanished for the length of every pause and
        popped back in, which is the blinking people reported. Each word is
        therefore held until the next one starts, so the caption is on screen
        continuously and only the highlight moves. Overlaps and overruns are
        still merged forward here.
        """
        out: List[dict] = []
        for raw in scene.word_timestamps or []:
            if not isinstance(raw, dict):
                continue
            try:
                start = offset + float(raw["start"])
                end = offset + float(raw["end"])
            except (KeyError, TypeError, ValueError):
                continue
            text = str(raw.get("word", "")).strip().replace("{", "").replace("}", "")
            if not text:
                continue
            start = max(start, offset)
            end = min(end, limit)
            if out:
                start = max(start, out[-1]["end"])
            if end <= start:
                end = min(start + 0.08, limit)
                if end <= start:
                    continue
            out.append({"start": start, "end": end, "text": text})

        # Close the pauses: a word stays up until the next one begins.
        for current, following in zip(out, out[1:]):
            if following["start"] > current["end"]:
                current["end"] = following["start"]
        return out

    def _align_to_sentence(self, sentence: str, words: List[dict]) -> List[str]:
        """Sentence tokens matching the word timings, punctuation included.

        Whisper drops punctuation, so highlighting the raw word list would show
        an unpunctuated line. When the written sentence splits into the same
        number of tokens the timings line up one to one and its words are used
        verbatim; otherwise the timed words are shown as they came.
        """
        spoken = [w["text"] for w in words]
        tokens = [t for t in re.split(r"\s+", sentence or "") if t]
        if len(tokens) == len(spoken):
            return tokens
        return spoken

    def _sentence(self, scene: SceneInput, words: List[dict]) -> str:
        """The line to display: the spoken words, or the written narration.

        Whisper drops punctuation, so the narration is preferred and the word
        list is only a fallback when a scene has no text.
        """
        text = (scene.caption_text or "").strip()
        text = text.replace("{", "").replace("}", "").replace("\n", " ")
        if text:
            return text
        return self._join_words([w["text"] for w in words])

    def _alignment(self, position: str) -> tuple:
        """>>> (ass_alignment, margin_v)."""
        sz = self.safe_zone
        if position == "upper_third":
            return 8, sz["top"]
        if position == "lower_third":
            return 2, sz["bottom"]
        return 5, 0

    def build_ass(self, scenes: List[SceneInput], durations: List[float],
                  ass_path: Path, starts: Optional[List[float]] = None,
                  caption_mode: str = "karaoke") -> Path:
        """Captions for a scene, in one of three styles.

        karaoke  the whole line, with the word being spoken tinted (default)
        word     one word at a time
        sentence the whole line, held for the length of the scene

        `starts` are the absolute on-screen times of each scene. They cannot be
        derived by summing durations, because the rendered timeline inserts
        silent beats between scenes and the picture is held across the
        transition overlap.
        """
        c = self.config
        mode = (caption_mode or "karaoke").lower()
        line_mode = mode in ("sentence", "karaoke")
        # One size for a single word, a smaller one for a whole line.
        font_size = self._font_size_for(mode)
        lines = [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {c.width}",
            f"PlayResY: {c.height}",
            # 0 = wrap long lines. The old value (2) means "no wrapping", which
            # is why a full sentence ran off both edges of the frame and the
            # captions were never visible.
            "WrapStyle: 0",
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
            # Two sizes per position: the word style and the wrapped-line style.
            for suffix, size in (("", c.font_size), ("_line", font_size)):
                lines.append(
                    f"Style: cap_{pos}{suffix},{self.font_family},{size},"
                    f"{c.font_color},{c.highlight_color},{c.outline_color},&H80000000,"
                    f"{-1 if c.bold else 0},0,0,0,100,100,{c.letter_spacing:g},0,1,"
                    f"{c.outline_width},{c.shadow_depth},"
                    f"{align},60,60,{margin_v},1")

        lines += ["", "[Events]",
                  "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
                  "MarginV, Effect, Text"]
        offset = 0.0
        for index, (scene, dur) in enumerate(zip(scenes, durations)):
            position = (scene.caption_position
                        if scene.caption_position in ("upper_third", "center", "lower_third")
                        else "center")
            style = f"cap_{position}" + ("_line" if line_mode else "")
            offset = starts[index] if starts else self._sum_to(index, durations)
            limit = offset + dur
            words = self._usable_words(scene, offset, limit)
            sentence = self._sentence(scene, words)

            if not words:
                # Fallback: no word timings to cut on, so the text is spread
                # across the scene as successive captions within the row
                # budget, rather than drawn as one block that `_wrap` would
                # have cut short.
                if sentence:
                    if line_mode:
                        for at, stop, text in self._timed_displays(
                                sentence, font_size, offset, limit):
                            lines.append(
                                f"Dialogue: 0,{self._fmt_time(at)},"
                                f"{self._fmt_time(stop)},{style},,0,0,0,,"
                                f"{self._fade_tag(at, stop, c.caption_fade_ms)}{text}")
                    else:
                        lines.append(
                            f"Dialogue: 0,{self._fmt_time(offset)},"
                            f"{self._fmt_time(limit)},{style},,0,0,0,,"
                            f"{self._fade_tag(offset, limit, c.caption_fade_ms)}{sentence}")
                continue

            if mode in ("sentence", "karaoke"):
                # One caption segment per clause. A narration written as one
                # long sentence of comma-joined clauses is unreadable as a
                # block: it fills the frame, and the eye has no anchor. Every
                # comma (or semicolon, colon or dash) starts a new segment, and
                # the segment is held for exactly the time its words are
                # spoken, so the captions advance with the voice.
                segments = self._segment_by_clause(sentence, words, font_size, limit)
                if not segments:
                    for at, stop, text in self._timed_displays(
                            sentence, font_size, offset, limit):
                        lines.append(
                            f"Dialogue: 0,{self._fmt_time(at)},"
                            f"{self._fmt_time(stop)},{style},,0,0,0,,"
                            f"{self._fade_tag(at, stop, c.caption_fade_ms)}{text}")
                    continue

                for segment in segments:
                    if mode == "sentence":
                        lines.append(
                            f"Dialogue: 0,{self._fmt_time(segment['start'])},"
                            f"{self._fmt_time(segment['end'])},"
                            f"{style},,0,0,0,,"
                            f"{self._fade_tag(segment['start'], segment['end'], c.caption_fade_ms)}"
                            f"{segment['text']}")
                        continue
                    # Karaoke: the same clause on screen, with the word being
                    # spoken inside it tinted. The clause is short, so the block
                    # never grows to the height of a whole paragraph.
                    for index, (start, end, token) in enumerate(segment["words"]):
                        text = self._highlight(segment["tokens"], index,
                                               segment["rows"], c)
                        if not text:
                            continue
                        # No fade on these. A karaoke event is drawn per word
                        # and the clause stays on screen across all of them, so
                        # fading each one fades the whole line out and back in at
                        # every word boundary. Half the time the caption is
                        # caught mid-fade, which is why the un-spoken words were
                        # hard to read and the block looked like it was
                        # changing. Only the last event of a clause fades, so the
                        # line still goes away cleanly.
                        tag = (self._fade_tag(start, end, c.caption_fade_ms)
                               if index == len(segment["words"]) - 1 else "")
                        lines.append(
                            f"Dialogue: 0,{self._fmt_time(start)},{self._fmt_time(end)},"
                            f"{style},,0,0,0,,{tag}{text}")
                continue

            for word in words:
                lines.append(
                    f"Dialogue: 0,{self._fmt_time(word['start'])},"
                    f"{self._fmt_time(word['end'])},{style},,0,0,0,,"
                    f"{self._fade_tag(word['start'], word['end'], c.caption_fade_ms)}"
                    f"{word['text']}")

        ass_path.write_text("\n".join(lines), encoding="utf-8")
        return ass_path

    @staticmethod
    def _fade_tag(start: float, end: float, max_ms: int) -> str:
        """An {\fad} tag clamped to a third of the event's own duration."""
        budget = max(0, int((end - start) * 1000 // 3))
        ms = max(0, min(max_ms, budget))
        if ms <= 0:
            return ""
        return f"{{\\fad({ms},{ms})}}"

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
    # Professional cover text styles.
    COVER_STYLES = {
        "classic": {"color": "white", "border": 3, "shadow": 3},
        "punch": {"color": "#FFD60A", "border": 3, "shadow": 3},
        "outline": {"color": "white", "border": 6, "shadow": 0},
    }

    def render_cover(self, image_path: str, title: str, output_path: str,
                       position: str = "top", style: str = "classic") -> str:
        """Professional reels cover: short punchy hook, graded art, accent bar.

        Covers work at phone-thumbnail size, so this enforces what makes them
        click: max 3 big lines (overflow is cut, not shrunk), artwork with
        boosted punch + vignette, and an accent rule under the text.
        position: top (default, clear of platform chrome), middle, or bottom.
        """
        import subprocess as _sp
        c = self.config
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        words = (title or "").split()
        if not words:
            raise ValueError("Hook text is empty")

        margin_x = 90
        usable = c.width - margin_x * 2
        size = 100
        lines: list = []
        # Big type or nothing: shrink only to 72, then cut with ellipsis.
        while size >= 72:
            char_w = size * 0.52
            per_line = max(6, int(usable // char_w))
            lines = []
            current: list = []
            for w in words:
                trial = ((" ".join(current + [w]))) if current else w
                if len(trial) <= per_line or not current:
                    current.append(w)
                else:
                    lines.append(" ".join(current))
                    current = [w]
            if current:
                lines.append(" ".join(current))
            if len(lines) <= 3:
                break
            size -= 8
        if len(lines) > 3:
            lines = lines[:3]
            lines[-1] = lines[-1][: max(0, int(usable // (size * 0.52)) - 1)].rstrip() + "…"

        line_h = int(size * 1.3)
        block_h = line_h * len(lines)
        if position == "middle":
            top = (c.height - block_h) // 2
        elif position == "bottom":
            top = c.height - 320 - block_h
        else:  # top: clear of platform chrome
            top = 190

        def safe(text: str) -> str:
            return (text.replace("\\", "").replace(":", "꞉").replace("'", "’")
                    .replace("%", "％").replace("\n", " "))

        font = _ff_escape(self._font_file())
        preset = self.COVER_STYLES.get(style, self.COVER_STYLES["classic"])
        accent = self._hex_to_ass(
            (self.style.get("typography", {}).get("colors", {}).get("accent") or "#F39C12")
            if isinstance(self.style, dict) else "#F39C12"
        ).replace("&H", "0x")
        bar_y = top + block_h + 18
        vf = [
            f"scale={c.width}:{c.height}:force_original_aspect_ratio=increase,"
            f"crop={c.width}:{c.height},"
            f"eq=saturation=1.25:contrast=1.08,"
            f"vignette=PI/4.6,"
            f"drawbox=y={bar_y}:w=220:h=10:x=(w-220)/2:color={accent}:t=fill",
        ]
        for i, line in enumerate(lines):
            y = top + i * line_h
            vf.append(
                f"drawtext=fontfile='{font}':text='{safe(line)}':"
                f"fontsize={size}:fontcolor={preset['color']}:"
                f"borderw={preset['border']}:bordercolor=black@0.9:"
                f"shadowx={preset['shadow']}:shadowy={preset['shadow']}:shadowcolor=black@0.7:"
                f"x=(w-text_w)/2:y={y}"
            )
        cmd = [ffmpeg_exe(), "-y", "-i", image_path, "-vf", ",".join(vf),
               "-frames:v", "1", "-q:v", "3", str(out)]
        r = _sp.run(cmd, capture_output=True, text=True, timeout=120,
                    **_silent_spawn_kwargs())
        if r.returncode != 0:
            raise RuntimeError(f"Cover render failed: {r.stderr[-1000:]}")
        return str(out)

    def render(self, scenes: List[SceneInput], output_path: str,
               music_path: str = None, sfx_paths: List[str] = None,
               cancel_check=None, caption_mode: str = "karaoke") -> str:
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
        # Encode to a temp name and rename on success: a cancelled or crashed
        # render must never leave a partial final_*.mp4 that the outputs
        # probe would mistake for a finished video.
        tmp_out = out.with_name(out.name + ".partial")
        # The ASS subtitle file is a working file, not an output, so it gets a
        # fixed name instead of one derived from the topic.
        #
        # It used to be named after the topic, and a topic containing an
        # apostrophe -- "When was the last time you said 'I love you' to
        # yourself" -- produced a filter argument of
        #     filename='.../When was the last time you said 'I love you' ....ass'
        # where the embedded quotes closed the argument early. libass then got
        # a truncated path and reported "fopen failed", three times, on a topic
        # that was otherwise fine. Any of ' : , ; [ ] % \ in a topic breaks it,
        # and topic text is user-supplied, so the fix is to stop putting it in a
        # path.
        ass_path = out.with_name("_captions.ass")
        self.build_ass(scenes, audio_slots, ass_path, starts=starts,
                       caption_mode=caption_mode)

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
        ss = max(1.0, float(c.supersample))
        sw, sh = int(round(c.width * ss / 2)) * 2, int(round(c.height * ss / 2)) * 2
        for i, (d, slot) in enumerate(zip(durations, audio_slots)):
            # The zoom is normalised to the scene's own length and eased, so it
            # always arrives at full strength exactly as the scene ends.
            #
            # It used to be a fixed 0.0012 per frame against a hard 1.15 cap,
            # which reached the cap at 4.2s. Every scene longer than that --
            # and narration is 3-6s -- zoomed for 4.2s and then sat frozen for
            # the rest, which reads as the picture sticking. The other half of
            # "not smooth" was the linear ramp: it starts at full speed and
            # stops at full speed, so the motion has a jolt at both ends. The
            # smoothstep below is zero velocity at the start and the end.
            frames = max(2, int(round(slot * c.fps)))
            # One eased progress term shared by zoom, drift and bob. The ease
            # has zero velocity at both ends -- that is what makes the float
            # read as smooth: the picture is still on the first frame, glides,
            # and is still again before the cut. A sine just on this progress
            # instead would move fastest exactly where the transition eats the
            # scene, and jump against the neighbouring scene's motion.
            eased = f"pow(min(1,on/{frames}),2)*(3-2*min(1,on/{frames}))"
            # Drift direction alternates per scene (left then right, bobbing up
            # then down), so a reel of cuts never looks like one repeating loop.
            hdir = -1.0 if i % 2 else 1.0
            vdir = -1.0 if (i // 2) % 2 else 1.0
            hcoef = f"{0.5 * c.drift_amount * hdir:+.6f}"
            vcoef = f"{0.5 * c.float_bob * vdir:+.6f}"
            zexp = f"1+{c.zoom_amount:.6f}*{eased}"
            # x/y are the zoom window's top-left in [0, (iw-iw/zoom)]; scaling
            # (iw-iw/zoom) by a fraction keeps the window inside the frame at
            # every zoom, including zoom=1 where the window is all of it.
            # cos(PI*p) runs 1 -> -1 with zero-velocity ends, so the bob
            # half-covers its travel each way like a floating object.
            xexp = f"(iw-iw/zoom)*(0.5{hcoef}*(2*({eased})-1))"
            yexp = f"(ih-ih/zoom)*(0.5{vcoef}*cos(PI*({eased})))"
            fc.append(
                f"[{2*i}:v]scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={sw}:{sh},"
                f"zoompan=z='{zexp}':d=1:x='{xexp}':y='{yexp}':"
                # Zoom at the supersampled size and resample down afterwards.
                # Letting zoompan do the downscale itself uses its internal
                # bilinear, which is what made edges look soft; a lanczos
                # downscale from 2x is visibly crisper on the flat vector art
                # this pipeline draws, where every edge is a hard boundary.
                f"s={sw}x{sh}:fps={c.fps},"
                # Resample down with lanczos, THEN sharpen, in that order.
                # Sharpening at 2x and downscaling after throws the sharpening
                # away -- the downscale averages it straight back out -- and
                # costs 4x the work. At output size it is both cheaper and
                # actually visible.
                #
                # It is here at all because the source is smaller than the
                # frame (704x1232 into 1080x1920 at the balanced tier), so
                # every scene is upscaled, and that upscale is the dominant
                # limit on sharpness -- no encoder setting recovers detail the
                # image never had. 5:5:0.6 is mild enough that the flat vector
                # art this pipeline draws does not halo along its outlines.
                f"scale={c.width}:{c.height}:flags=lanczos,"
                f"unsharp=5:5:{c.sharpen}:5:5:0.0,"
                f"format=yuv420p[v{i}]")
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

        # The look, if the bible asks for one. Applied after the captions, so
        # the grain and the fade fall on the text as well as the picture -- a
        # caption sitting on a faded frame with a perfectly clean edge is the
        # thing that gives a fake away.
        # `(dur-0.5)` is not something the fade filter can parse: its `st`
        # option wants a literal number, and the expression was rejected as
        # "Unable to parse st option value" before the encode started. The
        # duration is known here, so the variable is resolved to a number.
        try:
            total = float(sum(audio_slots))
        except Exception:
            total = 0.0
        look = self._finish_chain(total)
        if look:
            fc.append(f"[vsub]{look}[vout]")
        else:
            fc.append("[vsub]null[vout]")

        # ---- music bed under voice
        if has_music:
            music_idx = 2 * n
            # The bed level comes from the style bible, like Remotion reads it.
            # It used to be a hardcoded -18 dB, which mixed the old quiet tracks
            # correctly but put this niche's loud one at the narration's own
            # loudness. One number per bible keeps the two engines in step.
            try:
                music_db = float(
                    (self.style.get("audio") or {}).get("volume", {}).get("music", -18))
            except (AttributeError, TypeError, ValueError):
                music_db = -18.0
            fc.append(
                f"[{music_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                f"volume={music_db}dB[mus]")
            fc.append(
                f"[{a_final}][mus]amix=inputs=2:duration=first:normalize=0,"
                f"alimiter=limit=0.95[aout]")
        else:
            fc.append(f"[{a_final}]alimiter=limit=0.95[aout]")

        use_nvenc = (c.encoder == "nvenc" or
                     (c.encoder == "auto" and _nvenc_available()))
        if use_nvenc:
            # The ceiling matters as much as the cq here. A captioned scene is
            # expensive to encode -- every karaoke word is a sharp edge on flat
            # colour -- so an uncapped VBR spends everything on the captions
            # and produced a 108 MB file for 48s that no platform would keep.
            encode_args = ["-c:v", "h264_nvenc", "-preset", c.nvenc_preset,
                           "-tune", "hq", "-rc", "vbr",
                           "-cq", str(c.nvenc_cq), "-b:v", "0",
                           "-maxrate", c.nvenc_maxrate, "-bufsize", c.nvenc_bufsize]
            logger.info(f"Render encoder: NVENC {c.nvenc_preset} cq{c.nvenc_cq} "
                        f"max{c.nvenc_maxrate} (GPU)")
        else:
            if c.encoder == "nvenc":
                logger.warning("NVENC requested but unavailable, falling back to libx264")
            encode_args = ["-c:v", "libx264", "-preset", c.x264_preset,
                           "-crf", str(c.x264_crf),
                           "-maxrate", c.x264_maxrate, "-bufsize", "16M"]
            logger.info(f"Render encoder: libx264 {c.x264_preset} crf{c.x264_crf} (CPU)")
        cmd = [ffmpeg_exe(), "-y", *inputs,
               "-filter_complex", ";".join(fc),
               "-map", "[vout]", "-map", "[aout]",
               *encode_args,
               "-c:a", "aac", "-b:a", "128k",
               "-movflags", "+faststart",
               "-r", str(c.fps), "-f", "mp4", str(tmp_out)]

        logger.info(f"Rendering {n} scenes -> {out}")
        # stderr must not be a pipe: nothing reads it until the process exits,
        # so a render that logs more than the pipe buffer holds (~64 KB) blocks
        # ffmpeg mid-encode and the poll loop below sits there until the
        # timeout. A short clip fits in the buffer and looks fine, which is why
        # this only showed up on full-length reels. Log to a file instead:
        # no blocking, and the tail is still available when it fails.
        log_path = tmp_out.with_suffix(".ffmpeg.log")
        log_file = open(log_path, "w", encoding="utf-8", errors="replace")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=log_file,
                                text=True, **_silent_spawn_kwargs())

        def _drop_partial() -> None:
            # Best effort: the .partial name is already invisible to the
            # outputs probe, this just frees disk sooner.
            try:
                tmp_out.unlink(missing_ok=True)
            except OSError:
                pass

        started = time.time()
        try:
            while proc.poll() is None:
                if cancel_check is not None and cancel_check():
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=10)
                    _drop_partial()
                    raise JobCancelled("render cancelled by user")
                if time.time() - started > 1500:
                    proc.kill()
                    raise RuntimeError("FFmpeg timed out after 1500s")
                time.sleep(1)
        except JobCancelled:
            # Already terminated above; make sure no stray process survives.
            if proc.poll() is None:
                proc.kill()
            _drop_partial()
            raise
        finally:
            log_file.close()
        proc.wait()

        stderr = ""
        try:
            stderr = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        log_path.unlink(missing_ok=True)
        # The subtitle file is a working file, not an output, and was being
        # left behind on every render -- 15 of them had accumulated beside the
        # finished videos, one per platform per topic. It is only useful while
        # ffmpeg is running and for a few seconds after, for reading a caption
        # problem; it is not something to keep forever.
        ass_path.unlink(missing_ok=True)

        if proc.returncode != 0:
            reason = _ffmpeg_error(stderr)
            logger.error("FFmpeg failed (exit %s): %s", proc.returncode, reason)
            _drop_partial()
            raise RuntimeError(f"FFmpeg failed (exit {proc.returncode}): {reason}")
        landed = _commit_output(tmp_out, out)
        if not landed:
            # The encode is finished and on disk, but under the .partial name.
            # Do not report success: the outputs probe ignores that suffix, so
            # a "done" topic here would have no playable video. Say where the
            # file actually is and what to release, and keep the file.
            existed = out.exists()
            hint = (
                "another program has it open (WinError 5). Close anything "
                "playing or previewing it -- a media player, Explorer's "
                "preview pane, or antivirus scanning it -- and render again."
                if existed else
                "the folder was briefly locked (WinError 5), which antivirus "
                "scanning or a backup can cause. Rendering again normally "
                "clears it."
            )
            raise PermissionError(
                f"Render finished but {out.name} could not be written: {hint} "
                f"The finished video is kept at {tmp_out.name}.")
        return str(out)

    # ------------------------------------------------- generated audio (opt-in)
    def build_with_generated_audio(self, scenes: List[SceneInput], output_path: str,
                                   music_prompt: str = None,
                                   sfx_prompts: List[str] = None,
                                   cancel_check=None) -> str:
        """Render as usual, then mix generated background music.

        Opt-in: needs music_gen_enabled in config and a local MusicGen model.
        When disabled or the model is missing, the plain render is returned,
        so an optional extra can never fail a topic.
        """
        rendered = self.render(scenes, output_path, cancel_check=cancel_check)
        try:
            from src.utils.config import settings
            if not settings.music_gen_enabled or not music_prompt:
                return rendered
            import asyncio as _asyncio
            import tempfile as _tempfile
            from src.audio.musicgen_client import MusicGenClient
            total = sum(float(getattr(s, "duration", 0) or 3.0) for s in scenes)
            tmp_dir = Path(_tempfile.mkdtemp(prefix="music_gen_"))
            music = tmp_dir / "music.wav"
            _asyncio.run(MusicGenClient().generate(
                music_prompt, duration=max(5.0, total), output=music))
            mixed = Path(output_path).with_suffix(".mixed.mp4")
            cmd = [
                ffmpeg_exe(), "-y", "-i", str(rendered), "-i", str(music),
                "-filter_complex",
                "[1:a]volume=0.15[m];[0:a][m]amix=inputs=2:duration=first[a]",
                "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                "-shortest", str(mixed),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  **silent_spawn_kwargs())
            if proc.returncode == 0 and mixed.exists():
                os.replace(mixed, output_path)
                return str(output_path)
            logger.warning("Generated music mix failed: %s",
                           _ffmpeg_error(proc.stderr or ""))
        except Exception as e:
            logger.warning("Generated audio skipped: %s", e)
        return rendered
