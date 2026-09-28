from pydantic import BaseModel, ConfigDict, Field
from typing import Any, Dict, List, Optional
from enum import Enum
import re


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


# Appended when a small LLM returns a thin scene prompt, so the image model
# still receives a usable art-direction instruction instead of failing.
PROMPT_QUALITY_TAIL = (
    ", sculptural surrealist fine-art composition, dramatic museum lighting, "
    "highly detailed physical textures, editorial gallery framing"
)

MIN_SCRIPT_SENTENCE = 8
MIN_USEFUL_PROMPT = 40
MIN_SCENES = 3
MAX_SCENES = 8

# Values a model emits instead of writing content. These must never reach the
# image stage: the style loader would happily decorate "..." into a plausible
# looking prompt and burn a 2-minute render on meaningless art.
PLACEHOLDER_VALUES = {
    "...", "..", ".", "-", "—", "n/a", "na", "none", "null", "todo", "tbd",
    "placeholder", "same as above", "same as previous", "as above", "etc",
    "example", "your prompt here", "[insert", "<prompt>", "xxx",
}


def is_placeholder(value: Any) -> bool:
    """True when the field carries no real content."""
    if not isinstance(value, str):
        return True
    text = value.strip().lower().strip("\"'").strip()
    if not text:
        return True
    if text in PLACEHOLDER_VALUES:
        return True
    if set(text) <= set(".… \t\n-'\"") :
        return True
    return False

SCENE_KEY_ALIASES = {
    "prompt": "visual_prompt",
    "visual": "visual_prompt",
    "image_prompt": "visual_prompt",
    "image": "visual_prompt",
    "description": "visual_prompt",
    "text": "narration",
    "voiceover": "narration",
    "voice_over": "narration",
    "line": "narration",
    "spoken": "narration",
    "seconds": "duration_seconds",
    "duration": "duration_seconds",
    "length": "duration_seconds",
    "caption": "caption_position",
    "style_prompt": "manual_style_prompt",
    "manual_prompt": "manual_style_prompt",
    "style": "manual_style_prompt",
    "negative": "negative_prompt",
    "kind": "type",
    "scene_type": "type",
    "no": "scene_number",
    "number": "scene_number",
    "index": "scene_number",
    "transition_type": "transition",
}


class Scene(BaseModel):
    # Small local models (and the free Ollama fallback once Gemini's daily
    # quota is spent) routinely omit fields or return short text. Validation
    # must normalise rather than reject, otherwise the whole script job dies.
    model_config = ConfigDict(extra="ignore")

    scene_number: int = Field(default=1, ge=1, le=10)
    type: SceneType = SceneType.FACT
    visual_prompt: str = Field(default="", max_length=900)
    manual_style_prompt: Optional[str] = None  # Optional user override for specific artistic direction
    negative_prompt: str = ""
    narration: str = Field(default="", max_length=300)
    duration_seconds: float = Field(default=4.0, ge=2.0, le=8.0)
    transition: TransitionType = TransitionType.CROSSFADE
    caption_position: CaptionPosition = CaptionPosition.CENTER
    # Set by normalize_package() when the LLM returned nothing usable.
    needs_visual: bool = False
    needs_narration: bool = False

    def is_thin(self) -> bool:
        return len(self.visual_prompt.strip()) < MIN_USEFUL_PROMPT


class ProductionPackage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    research: dict = Field(default_factory=dict)
    script: dict = Field(default_factory=dict)
    scenes: List[Scene] = Field(min_length=1, max_length=MAX_SCENES)
    metadata: dict = Field(default_factory=dict)


def _text(value: Any, fallback: str = "") -> str:
    if isinstance(value, str):
        return value.strip()
    if value is None:
        return fallback
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(_text(v) for v in value if _text(v))
    if isinstance(value, dict):
        for key in ("text", "value", "prompt", "description", "content"):
            if key in value:
                return _text(value[key], fallback)
    return fallback


def _enum_value(enum_cls, value: Any, fallback):
    raw = _text(value).lower().replace(" ", "_").replace("-", "_")
    for member in enum_cls:
        if raw == member.value:
            return member
    aliases = {
        "hook_opening": "hook",
        "intro": "hook",
        "opening": "hook",
        "zoom": "zoom_in",
        "zoomin": "zoom_in",
        "zoomout": "zoom_out",
        "slide": "slide_left",
        "white": "fade_white",
        "flash": "fade_white",
        "middle": "center",
        "centre": "center",
        "top": "upper_third",
        "upper": "upper_third",
        "bottom": "lower_third",
        "lower": "lower_third",
    }
    mapped = aliases.get(raw)
    if mapped:
        for member in enum_cls:
            if member.value == mapped:
                return member
    return fallback


def _number(value: Any, fallback: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if number != number:  # NaN
        return fallback
    return max(low, min(high, number))


def _coerce_int(value: Any):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


# Words that carry no subject, so they must not count as a match between a
# line of narration and the picture drawn for it.
STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "you", "your", "our", "are", "was",
    "were", "have", "has", "had", "but", "not", "can", "will", "would", "could",
    "its", "it's", "they", "their", "them", "then", "than", "when", "what", "which",
    "who", "whom", "how", "why", "where", "while", "into", "from", "about", "over",
    "under", "more", "most", "some", "such", "only", "also", "very", "just", "like",
    "time", "times", "make", "makes", "made", "get", "gets", "got", "one", "two",
    "every", "each", "much", "many", "most", "may", "might", "must", "shall", "does",
    "did", "doing", "been", "being", "here", "there", "them", "out", "off", "up",
    "down", "all", "any", "both", "own", "same", "too", "very", "s", "t", "don",
    "because", "actually", "literally", "something", "anything", "nothing", "ever",
}


def _stem(word: str) -> str:
    """Crude suffix stripping so 'brains' and 'brain' count as the same subject."""
    for suffix in ("ings", "ing", "ies", "ied", "es", "ed", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            base = word[: -len(suffix)]
            if suffix in ("ies", "ied"):
                base += "y"
            return base
    return word


def content_words(text: Any) -> set:
    """Subject-bearing words of a line of narration or a visual prompt."""
    if not isinstance(text, str):
        return set()
    words = re.findall(r"[a-z][a-z'-]{2,}", text.lower())
    return {
        stem for w in words
        if w not in STOPWORDS and len(w) > 3
        for stem in (_stem(w.strip("'-")),)
    }


def visual_is_unrelated(narration: str, visual_prompt: str, min_shared: int = 1) -> bool:
    """True when the image prompt shares no subject with the line it illustrates.

    Free local models happily return a generic motif ("a ceramic sphere
    suspended in mid-air") for a line about neural pathways. Such a scene is
    not wrong enough to fail validation, but it is not illustrating the script,
    so it is worth one rewrite.
    """
    spoken = content_words(narration)
    if len(spoken) < 2:
        return False
    return len(spoken & content_words(visual_prompt)) < min_shared


def _renumber(raw_scenes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for index, raw_scene in enumerate(raw_scenes[:MAX_SCENES], start=1):
        scene: Dict[str, Any] = {}
        for key, value in raw_scene.items():
            canonical = SCENE_KEY_ALIASES.get(str(key).strip().lower(), str(key).strip())
            # First writer wins so an explicit key is not overwritten by an alias.
            scene.setdefault(canonical, value)
        scene["scene_number"] = index

        prompt = _text(scene.get("visual_prompt"), "")
        if is_placeholder(prompt):
            prompt = ""
        if not prompt:
            prompt = _text(scene.get("narration"), "")
        if is_placeholder(prompt) or not prompt:
            # Deliberately left empty: the worker regenerates these with a
            # focused request instead of padding a placeholder into art.
            prompt = ""
        elif len(prompt) < MIN_USEFUL_PROMPT:
            prompt = f"{prompt}{PROMPT_QUALITY_TAIL}"
        scene["visual_prompt"] = prompt[:900]

        narration = _text(scene.get("narration"), "")
        if is_placeholder(narration):
            narration = ""
        if 0 < len(narration) < MIN_SCRIPT_SENTENCE:
            narration = f"{narration.rstrip()} surreal objects carry the idea."
            narration = narration.strip()[:300]
        scene["narration"] = narration

        manual = _text(scene.get("manual_style_prompt"), "")
        scene["manual_style_prompt"] = manual or None
        scene["negative_prompt"] = _text(scene.get("negative_prompt"), "")
        scene["needs_visual"] = not prompt
        scene["needs_narration"] = not narration
        scene["type"] = _enum_value(SceneType, scene.get("type"), SceneType.FACT)
        scene["transition"] = _enum_value(
            TransitionType, scene.get("transition"), TransitionType.CROSSFADE
        )
        scene["caption_position"] = _enum_value(
            CaptionPosition, scene.get("caption_position"), CaptionPosition.CENTER
        )
        scene["duration_seconds"] = _number(scene.get("duration_seconds"), 4.0, 2.0, 8.0)
        out.append(scene)

    # A two-scene script still needs a few beats to be a reel; pad with
    # variation on the last scene instead of failing the whole job.
    index = len(out)
    while out and index < MIN_SCENES:
        source = dict(out[-1])
        index += 1
        source["scene_number"] = index
        source["type"] = SceneType.CTA if index >= MIN_SCENES else SceneType.FACT
        out.append(source)

    return out


def normalize_package(data: Any) -> ProductionPackage:
    """Coerce raw LLM JSON into a valid ProductionPackage."""
    if not isinstance(data, dict):
        raise ValueError("LLM output is not a JSON object")

    raw_scenes = data.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        # Some models nest the array one level down, e.g. {"script": {"scenes": []}}.
        for key in ("script", "metadata", "data", "result"):
            nested = data.get(key)
            if isinstance(nested, dict) and isinstance(nested.get("scenes"), list):
                raw_scenes = nested["scenes"]
                break
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ValueError("LLM output contains no scenes array")

    scenes = _renumber([s for s in raw_scenes if isinstance(s, dict)])

    payload = {
        "research": data.get("research") if isinstance(data.get("research"), dict) else {},
        "script": data.get("script") if isinstance(data.get("script"), dict) else {},
        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
        "scenes": scenes,
    }
    return ProductionPackage.model_validate(payload)
