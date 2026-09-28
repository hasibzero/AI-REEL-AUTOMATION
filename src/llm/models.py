from pydantic import BaseModel, Field
from typing import List, Literal, Optional
from enum import Enum


class SceneType(str, Enum):
    HOOK = "hook"
    FACT = "fact"
    STORY = "story"
    QUOTE = "quote"
    CTA = "cta"


class TransitionType(str, Enum):
    CROSSFADE = "crossfade"
    ZOOM_IN = "zoom_in"
    ZOOM_OUT = "zoom_out"
    SLIDE_LEFT = "slide_left"
    SLIDE_RIGHT = "slide_right"
    FADE_WHITE = "fade_white"


class CaptionPosition(str, Enum):
    CENTER = "center"
    UPPER_THIRD = "upper_third"
    LOWER_THIRD = "lower_third"


class Scene(BaseModel):
    scene_number: int = Field(ge=1, le=10)
    type: SceneType
    visual_prompt: str = Field(min_length=50, max_length=500)
    manual_style_prompt: Optional[str] = None  # Optional user override for specific artistic direction
    negative_prompt: str
    narration: str = Field(min_length=10, max_length=300)
    duration_seconds: float = Field(ge=2.0, le=8.0)
    transition: TransitionType
    caption_position: CaptionPosition


class ProductionPackage(BaseModel):
    research: dict
    script: dict
    scenes: List[Scene] = Field(min_length=5, max_length=8)
    metadata: dict