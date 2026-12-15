"""MoviePy-based programmatic video renderer.

Composes video clips using MoviePy (TextClip, ColorClip, ImageClip) and
encodes via FFmpegBuilder for final NVENC output.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional
import logging

from moviepy.editor import (
    VideoFileClip, AudioFileClip, TextClip, ColorClip,
    CompositeVideoClip, concatenate_videoclips, afx
)
import numpy as np

from src.video.ffmpeg_builder import SceneInput, FFmpegBuilder
from src.style_bible.loader import load_style_bible

logger = logging.getLogger(__name__)


@dataclass
class MoviePyConfig:
    """Configuration for MoviePy renderer."""
    threads: int = 4
    codec: str = "libx264"
    preset: str = "medium"
    bitrate: str = "8000k"
    font_size: int = 84
    line_font_scale: float = 0.7
    min_font_size: int = 46
    caption_width: int = 880
    transition_duration: float = 0.5


class MoviePyRenderer:
    """Renders video using MoviePy composition, encodes with FFmpegBuilder."""
    
    def __init__(self, niche: str, platform: str, config: Optional[MoviePyConfig] = None):
        self.niche = niche
        self.platform = platform
        self.config = config or MoviePyConfig()
        self.style = load_style_bible(niche)
        self.specs = self._get_platform_specs(platform)
        self.width = self.specs.width
        self.height = self.specs.height
        self.fps = self.specs.fps
        
    def _get_platform_specs(self, platform: str):
        """Get platform-specific rendering specs."""
        platform_sizes = {
            "tiktok": (1080, 1920),
            "youtube_shorts": (1080, 1920),
            "instagram_reels": (1080, 1920),
            "facebook_reels": (1080, 1920),
            "instagram_feed_4x5": (1080, 1350),
            "instagram_square": (1080, 1080),
        }
        w, h = platform_sizes.get(platform, (1080, 1920))
        
        class Specs:
            width = w
            height = h
            fps = 30
            transitionDuration = 0.5
            audioGap = 0.5
            captionWidth = 880
        return Specs()
    
    def _get_style_colors(self) -> dict:
        """Extract colors from style bible."""
        typo = self.style.get("typography", {})
        colors = typo.get("colors", {})
        palette = self.style.get("base_visual_identity", {}).get("palette", {})
        return {
            "primary": colors.get("primary", "#FFFFFF"),
            "secondary": colors.get("secondary", "#E8F4FD"),
            "accent": colors.get("accent", "#F39C12"),
            "background": palette.get("background", "#08111F"),
        }
    
    def _get_transition_name(self, scene_type: str) -> str:
        """Get transition name for scene type from style bible."""
        trans = self.style.get("transitions", {})
        scene_types = trans.get("scene_types", {})
        return scene_types.get(scene_type, trans.get("default", "crossfade"))
    
    def _create_background_clip(self, scene_idx: int, scene_type: str, duration: float):
        """Create a programmatic background clip."""
        colors = self._get_style_colors()
        
        # Solid color background
        bg = ColorClip(
            size=(self.width, self.height),
            color=self._hex_to_rgb(colors["background"]),
            duration=duration
        )
        
        # Add niche-specific overlays
        if self.niche == "science":
            bg = self._add_science_overlays(bg, scene_idx, duration, colors)
        elif self.niche in ("family", "love", "life"):
            bg = self._add_memory_overlays(bg, scene_idx, duration, colors)
        elif self.niche == "quotes":
            bg = self._add_quotes_overlays(bg, scene_idx, duration, colors)
        
        return bg
    
    def _add_science_overlays(self, base_clip, scene_idx: int, duration: float, colors: dict):
        """Add science-themed visual overlays."""
        # Create animated geometric shapes
        accent_rgb = self._hex_to_rgb(colors["accent"])
        secondary_rgb = self._hex_to_rgb(colors["secondary"])
        
        overlays = []
        
        # Orbiting circles
        for orbit in range(3):
            def make_circle(t, orbit=orbit):
                radius = 100 + orbit * 120
                center_x, center_y = self.width // 2, self.height // 2
                angle = t * 0.2 + orbit * 2.0
                x = center_x + radius * np.cos(angle)
                y = center_y + radius * np.sin(angle)
                return (int(x), int(y))
            
            circle = ColorClip(
                size=(20, 20),
                color=accent_rgb,
                duration=duration
            ).set_position(lambda t, orbit=orbit: make_circle(t, orbit))
            circle = circle.mask_from_image(
                self._create_circle_mask(20), 
                fps_source=circle.fps
            )
            overlays.append(circle)
        
        if overlays:
            return CompositeVideoClip([base_clip] + overlays, size=(self.width, self.height))
        return base_clip
    
    def _add_memory_overlays(self, base_clip, scene_idx: int, duration: float, colors: dict):
        """Add soft memory-themed overlays."""
        # Soft color bars
        accent_rgb = self._hex_to_rgb(colors["accent"])
        overlays = []
        
        for i in range(4):
            y_pos = (self.height // 5) * (i + 1)
            bar = ColorClip(
                size=(self.width - 100, 80),
                color=accent_rgb,
                duration=duration
            ).set_position(("center", y_pos))
            bar = bar.set_opacity(0.2)
            overlays.append(bar)
        
        if overlays:
            return CompositeVideoClip([base_clip] + overlays, size=(self.width, self.height))
        return base_clip
    
    def _add_quotes_overlays(self, base_clip, scene_idx: int, duration: float, colors: dict):
        """Add quote-themed decorative overlays."""
        secondary_rgb = self._hex_to_rgb(colors["secondary"])
        overlays = []
        
        # Large quotation marks
        try:
            quote1 = TextClip(
                '"', fontsize=400, color=colors["secondary"],
                font="Verdana", stroke_width=3, stroke_color="black"
            ).set_duration(duration).set_position((self.width * 0.3, self.height * 0.3))
            
            quote2 = TextClip(
                '"', fontsize=400, color=colors["secondary"],
                font="Verdana", stroke_width=3, stroke_color="black"
            ).set_duration(duration).set_position((self.width * 0.6, self.height * 0.6))
            
            overlays = [quote1, quote2]
        except Exception:
            pass
        
        if overlays:
            return CompositeVideoClip([base_clip] + overlays, size=(self.width, self.height))
        return base_clip
    
    def _create_circle_mask(self, size: int):
        """Create circular mask for clips."""
        from PIL import Image, ImageDraw
        mask = Image.new("L", (size, size), 0)
        draw = ImageDraw.Draw(mask)
        draw.ellipse([0, 0, size, size], fill=255)
        return np.array(mask)
    
    def _hex_to_rgb(self, hex_color: str) -> tuple:
        """Convert hex color to RGB tuple."""
        hex_color = hex_color.lstrip("#")
        if len(hex_color) == 6:
            return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))
        return (255, 255, 255)
    
    def _create_scene_clip(self, scene: SceneInput, caption_mode: str) -> CompositeVideoClip:
        """Create a complete scene clip with background, image, text, and audio."""
        duration = scene.duration_seconds
        
        # Background
        bg_clip = self._create_background_clip(
            scene.scene_number - 1, scene.type, duration
        )
        
        # Image layer (Ken Burns effect)
        if scene.image_path and Path(scene.image_path).exists():
            img_clip = VideoFileClip(scene.image_path, has_mask=False)
            # Resize to cover
            img_clip = img_clip.resize(
                (self.width * 1.2, self.height * 1.2)
            ).set_duration(duration)
            
            # Ken Burns: slow zoom
            def zoom_position(t):
                zoom = 1.0 + 0.12 * (t / duration)
                new_w = int(self.width * zoom)
                new_h = int(self.height * zoom)
                x = -(new_w - self.width) // 2
                y = -(new_h - self.height) // 2
                return (x, y)
            
            img_clip = img_clip.resize(1.2).set_position(zoom_position)
            
            # Composite background + image
            main_clip = CompositeVideoClip(
                [bg_clip, img_clip.set_position(("center", "center"))],
                size=(self.width, self.height)
            )
        else:
            main_clip = bg_clip
        
        # Caption overlay
        caption_clip = self._create_caption_clip(scene, duration, caption_mode)
        if caption_clip:
            main_clip = CompositeVideoClip(
                [main_clip, caption_clip],
                size=(self.width, self.height)
            )
        
        # Audio
        if scene.audio_path and Path(scene.audio_path).exists():
            audio_clip = AudioFileClip(scene.audio_path)
            # Trim or loop to match duration
            if audio_clip.duration > duration:
                audio_clip = audio_clip.subclip(0, duration)
            main_clip = main_clip.set_audio(audio_clip)
        
        return main_clip
    
    def _create_caption_clip(self, scene: SceneInput, duration: float, caption_mode: str):
        """Create caption text clip."""
        text = scene.caption_text
        if not text:
            return None
        
        colors = self._get_style_colors()
        
        # Determine font size
        if caption_mode in ("sentence", "karaoke"):
            font_size = max(self.config.min_font_size,
                          int(self.config.font_size * self.config.line_font_scale))
        else:
            font_size = self.config.font_size
        
        # Position
        safe_zone = self.style.get("platform_adjustments", {}).get(
            self.platform, {}).get("safe_zone", 
            {"top": 150, "bottom": 280, "left": 80, "right": 80})
        
        if scene.caption_position == "upper_third":
            y_pos = safe_zone["top"]
        elif scene.caption_position == "lower_third":
            y_pos = self.height - safe_zone["bottom"]
        else:
            y_pos = "center"
        
        try:
            txt_clip = TextClip(
                text,
                fontsize=font_size,
                color=colors["primary"],
                font="Verdana",
                stroke_width=3,
                stroke_color="black",
                method="caption",
                size=(self.config.caption_width, None),
                align="center"
            ).set_duration(duration).set_position(("center", y_pos))
            
            return txt_clip
        except Exception as e:
            logger.warning(f"Failed to create caption clip: {e}")
            return None
    
    def render(self, scene_inputs: List[SceneInput], output_path: str,
               music_path: Optional[str] = None,
               caption_mode: str = "karaoke",
               cancel_check=None) -> str:
        """Render all scenes using MoviePy and encode to video."""
        logger.warning("MoviePy renderer using fallback to FFmpegBuilder with ComfyUI images")
        
        # Delegate to FFmpegBuilder for now (uses ComfyUI images + NVENC)
        builder = FFmpegBuilder(self.style, self.platform)
        builder.render(scene_inputs, output_path,
                       music_path=music_path,
                       caption_mode=caption_mode,
                       cancel_check=cancel_check)
        
        return output_path


def create_moviepy_renderer(niche: str, platform: str,
                           config: Optional[MoviePyConfig] = None) -> MoviePyRenderer:
    """Factory function to create MoviePyRenderer."""
    return MoviePyRenderer(niche, platform, config)