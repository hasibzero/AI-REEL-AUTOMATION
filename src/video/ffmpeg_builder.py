from dataclasses import dataclass
from typing import List, Optional
from pathlib import Path
import subprocess
import json
import logging

logger = logging.getLogger(__name__)


@dataclass
class SceneInput:
    image_path: str
    audio_path: str
    caption_text: str
    duration: float
    transition: str
    caption_position: str
    word_timestamps: List[dict]


@dataclass
class RenderConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    font_path: str = "/fonts/SpaceGrotesk-Bold.ttf"
    font_size: int = 72
    font_color: str = "white"
    stroke_width: int = 3
    stroke_color: str = "black@0.8"
    shadow_offset: tuple = (2, 2)
    shadow_color: str = "black@0.5"


class FFmpegBuilder:
    def __init__(self, style_bible: dict, platform: str, config: RenderConfig = None):
        self.style = style_bible
        self.platform = platform
        self.config = config or RenderConfig()
        self._apply_style_bible()
        self.safe_zone = style_bible["platform_adjustments"][platform]["safe_zone"]

    def _apply_style_bible(self):
        typo = self.style["typography"]
        self.config.font_path = f"/fonts/{typo['fonts']['primary']}-Bold.ttf"
        self.config.font_size = typo.get("font_size", 72)
        self.config.font_color = typo["colors"]["primary"]
        self.config.stroke_width = typo["stroke"]["width"]
        self.config.stroke_color = typo["stroke"]["color"]

    def build_filter_complex(self, scenes: List[SceneInput], 
                              music_path: Optional[str] = None,
                              sfx_paths: List[str] = None) -> str:
        filters = []
        audio_inputs = []
        
        for i, scene in enumerate(scenes):
            v_in = f"[{i}:v]"
            a_in = f"[{i}:a]"
            
            # Scale with Ken Burns effect (slow zoom)
            zoom_factor = 1.0 + (i * 0.02)
            filters.append(
                f"{v_in}scale={self.config.width}:{self.config.height}:force_original_aspect_ratio=increase,"
                f"crop={self.config.width}:{self.config.height},"
                f"zoompan=z='min(zoom+0.0005,{zoom_factor})':d={int(scene.duration*30)}:s={self.config.width}x{self.config.height}[v{i}_scaled]"
            )
            
            # Word-by-word captions
            caption_filter = self._build_caption_filter(scene, i)
            filters.append(f"[v{i}_scaled]{caption_filter}[v{i}_captioned]")
            
            audio_inputs.append(a_in)
        
        # Transitions
        video_chain = self._build_transitions(scenes)
        filters.append(video_chain)
        
        # Audio mixing
        audio_mix = self._build_audio_mix(audio_inputs, music_path, sfx_paths, len(scenes))
        filters.append(audio_mix)
        
        return ";".join(filters)

    def _build_caption_filter(self, scene: SceneInput, scene_idx: int) -> str:
        if not scene.word_timestamps:
            return ""
        
        pos = scene.caption_position
        y_pos = self._calc_y_position(pos)
        
        # Base drawtext (hidden initially)
        base = (
            f"drawtext=fontfile={self.config.font_path}:"
            f"fontsize={self.config.font_size}:"
            f"fontcolor={self.config.font_color}:"
            f"borderw={self.config.stroke_width}:"
            f"bordercolor={self.config.stroke_color}:"
            f"shadowx={self.config.shadow_offset[0]}:"
            f"shadowy={self.config.shadow_offset[1]}:"
            f"shadowcolor={self.config.shadow_color}:"
            f"x=(w-text_w)/2:y={y_pos}:"
            f"enable='between(t,{scene.word_timestamps[0]['start']},{scene.word_timestamps[-1]['end']})'"
        )
        
        # Per-word sendcmd to update text
        sendcmds = []
        for w in scene.word_timestamps:
            escaped = w['word'].replace("'", "\\'").replace(":", "\\:").replace("%", "\\%")
            sendcmds.append(
                f"{w['start']} drawtext@{scene_idx} text '{escaped}';"
                f"{w['end']} drawtext@{scene_idx} text ''"
            )
        
        sendcmd_str = "sendcmd=c=" + " ".join(sendcmds)
        return f"{base}[v{scene_idx}_base];[v{scene_idx}_base]{sendcmd_str}"

    def _calc_y_position(self, position: str) -> int:
        sz = self.safe_zone
        h = self.config.height
        if position == "upper_third":
            return sz["top"]
        elif position == "lower_third":
            return h - sz["bottom"]
        return h // 2

    def _build_transitions(self, scenes: List[SceneInput]) -> str:
        if len(scenes) == 1:
            return "[v0_captioned]copy[vout]"
        
        parts = []
        for i in range(len(scenes) - 1):
            trans = scenes[i].transition
            dur = 0.5
            if trans == "crossfade":
                parts.append(f"[v{i}_captioned][v{i+1}_captioned]xfade=transition=fade:duration={dur}:offset={sum(s.duration for s in scenes[:i+1]) - dur}[v{i}_xf]")
            elif trans == "zoom_in":
                parts.append(f"[v{i}_captioned][v{i+1}_captioned]xfade=transition=zoomin:duration={dur}:offset={sum(s.duration for s in scenes[:i+1]) - dur}[v{i}_xf]")
            elif trans == "slide_left":
                parts.append(f"[v{i}_captioned][v{i+1}_captioned]xfade=transition=slideleft:duration={dur}:offset={sum(s.duration for s in scenes[:i+1]) - dur}[v{i}_xf]")
            elif trans == "zoom_out":
                parts.append(f"[v{i}_captioned][v{i+1}_captioned]xfade=transition=zoomout:duration={dur}:offset={sum(s.duration for s in scenes[:i+1]) - dur}[v{i}_xf]")
            elif trans == "fade_white":
                parts.append(f"[v{i}_captioned][v{i+1}_captioned]xfade=transition=fadecolor:duration={dur}:color=white:offset={sum(s.duration for s in scenes[:i+1]) - dur}[v{i}_xf]")
            else:
                parts.append(f"[v{i}_captioned][v{i+1}_captioned]xfade=transition=fade:duration={dur}:offset={sum(s.duration for s in scenes[:i+1]) - dur}[v{i}_xf]")
        
        chain = parts[0]
        for i in range(1, len(parts)):
            chain = chain + ";" + parts[i]
        return chain + f";[v{len(scenes)-2}_xf]copy[vout]"

    def _build_audio_mix(self, voice_inputs: List[str], music_path: str, 
                         sfx_paths: List[str], scene_count: int) -> str:
        style_audio = self.style["audio"]
        music_vol = style_audio["volume"]["music"]
        sfx_vol = style_audio["volume"]["sfx"]
        
        # Voice tracks
        voice_mix = "amix=" + "+".join(voice_inputs) + f"[voice_mixed]"
        
        # Music (looped)
        music_input = f"[{scene_count}:a]" if music_path else "anullsrc"
        music_mix = f"{music_input}volume={music_vol}dB,aloop=loop=-1:size=2e+09[music_mixed]"
        
        # SFX
        sfx_filters = []
        for i, sfx in enumerate(sfx_paths or []):
            sfx_filters.append(f"[{scene_count+1+i}:a]volume={sfx_vol}dB[sfx{i}]")
        
        final_mix = "[voice_mixed][music_mixed]amix=inputs=2:duration=first[amixed]"
        if sfx_filters:
            final_mix += ";" + ";".join(sfx_filters) + ";" + "[amixed]" + "".join(f"[sfx{i}]" for i in range(len(sfx_filters))) + f"amix=inputs={2+len(sfx_filters)}[aout]"
        else:
            final_mix += "[aout]"
        
        return final_mix

    def render(self, scenes: List[SceneInput], output_path: str,
               music_path: str = None, sfx_paths: List[str] = None) -> str:
        filter_complex = self.build_filter_complex(scenes, music_path, sfx_paths)
        
        # Build input args
        inputs = []
        for scene in scenes:
            inputs.extend(["-loop", "1", "-t", str(scene.duration), "-i", scene.image_path, "-i", scene.audio_path])
        if music_path:
            inputs.extend(["-stream_loop", "-1", "-i", music_path])
        for sfx in sfx_paths or []:
            inputs.extend(["-i", sfx])
        
        cmd = [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            "-r", "30", output_path
        ]
        
        logger.info(f"Running FFmpeg: {' '.join(cmd[:10])}...")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            logger.error(f"FFmpeg failed: {result.stderr}")
            raise RuntimeError(f"FFmpeg failed: {result.stderr}")
        return output_path