from pydantic import BaseModel, ConfigDict, Field
from typing import Any, Dict, List, Optional
from enum import Enum
import logging
import re

logger = logging.getLogger(__name__)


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
    SPLIT_SLIDE = "split_slide"
    QUICK_ZOOM = "quick_zoom"
    UPWARD_PUSH = "upward_push"


class CaptionPosition(str, Enum):
    CENTER = "center"
    UPPER_THIRD = "upper_third"
    LOWER_THIRD = "lower_third"


# Appended when a small LLM returns a thin scene prompt, so the image model
# still receives a usable art-direction instruction instead of failing.
# Deliberately style-neutral: the niche style is applied downstream by the
# style bible, so this tail must not smuggle in any one medium.
PROMPT_QUALITY_TAIL = (
    ", detailed composition, dramatic lighting, high contrast, clear focal subject"
)

MIN_SCRIPT_SENTENCE = 8
MIN_USEFUL_PROMPT = 40
# A reel needs enough beats to hold attention: 8 scenes is the floor the
# pipeline enforces, and a short script is extended rather than shipped.
MIN_SCENES = 8
MAX_SCENES = 9
# The fact-line range the prompt asks for: 8 to 20 words.
#
# Deliberately NOT a validation gate. The ceiling was 30 and was tried at 18
# after a keyword-chain failure ("bare pink fingertip palm stone chill burn
# blisters"), on the theory that a 22-word line must be where stuffing happens.
# Measured against 1,952 existing narration lines, an 18-word ceiling rejects
# 972 of them -- half of every script ever written, most of it fine. Length does
# not separate a chain from a sentence, so the prompt carries the instruction
# ("one proposition per line") and this stays advisory.
#
# The floor stays at 12: a line shorter than that says nothing, and the script
# total still has to reach MIN_SCRIPT_WORDS.
MIN_LINE_WORDS = 12
MAX_LINE_WORDS = 20
# The prompt asks for 150 words in total; the floor exists only to catch a
# genuinely thin script, so it sits well below what the models actually
# produce. Measured on the same prompt, gpt-oss-120b returns 97-159 words and
# qwen3.8-27b 78-131, so a 110 floor rejected a 97-word script that had all
# eight scenes with a full line each. The real gates are the scene count and
# the per-line floor.
MIN_SCRIPT_WORDS = 80


def opening_is_skippable(line: str) -> bool:
    """True when a script opens the way viewers scroll past.

    The prompt asks for an unskippable first line; this is the check that the
    ask was met, so a weak opening shows up in the log instead of only in the
    retention number. It covers three things: a question, a throat-clear, and
    a claim with nothing concrete in it.
    """
    text = (line or "").strip()
    if not text:
        return True
    if "?" in text:
        return True
    if _SKIPPABLE_OPENER.match(text):
        return True
    return bool(_VAGUE_CLAIM.match(text))


_SKIPPABLE_OPENER = re.compile(
    r"^\s*(what if|did you know|have you ever|ever wondered|do you know|"
    r"imagine|let'?s talk|let that sink in|in this video|today (we|you)|"
    r"here('| i)s|meet the|think about|most of us|"
    r"the (history|story|world|secret|life) of)\b",
    re.I,
)

# A statement that could sit on any video: no number, no name, no cost, no
# contrast. "Octopuses are fascinating creatures" gives a viewer no reason to
# stay, however well written the rest of the line is.
_VAGUE_CLAIM = re.compile(
    r"^\s*[\w\s]{0,40}\b(are|is|seem)\s+"
    r"(fascinating|interesting|amazing|remarkable|strange|weird|incredible|"
    r"wonderful|beautiful|complex|mysterious)\b",
    re.I,
)


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def script_word_count(package) -> int:
    """Total spoken words in a production package."""
    return sum(word_count(getattr(s, "narration", "") or "") for s in package.scenes)


# Niches whose scripts are breath lines, not sentences: every narration must be
# broken with " / " into short breaths. A scene with no break, or a breath
# that runs long, is the "big big" shape the gold standard forbids.
MEMORY_NICHES = ("family", "love", "life")
# The prompt asks for 4 to 8 words per breath. The validator allows a little
# more on top so a 9-word breath does not cost a whole topic -- it only
# catches a runaway line that reads as a paragraph, or a fragment too short
# to be a thought ("on sand alone").
MIN_BREATH_WORDS = 4
MAX_BREATH_WORDS = 12


def split_breaths(narration: str) -> list:
    """Breath lines of a narration, split on standalone " / " marks.

    Only slashes with whitespace on both sides count, so "and/or" and "24/7"
    survive intact.
    """
    parts = re.split(r"\s+/\s+", (narration or "").strip())
    return [p.strip() for p in parts if p and p.strip()]


def repeated_words(scenes, topic_text: str = "", max_scenes: int = 3,
                     niche: str = "") -> list:
    """Content words worn out by repetition: [(word, scene_count)].

    A word the topic itself is about ("octopus" in an octopus reel) may
    appear everywhere; anything else showing up in more than `max_scenes`
    scenes reads as a tic -- "today" in five scenes irritates rather than
    lands. Memory niches (family/love/life) write short breath lines where a
    motif word in three scenes ("gray" morning, sweater, light) is texture,
    not a tic, so their bar is one higher. Counts presence per scene, not raw
    frequency, so one emphatic line cannot trip it. Sorted most-repeated
    first.
    """
    if (niche or "").lower() in MEMORY_NICHES:
        max_scenes = max(max_scenes, 4)
    own = content_words(topic_text)
    hits: dict = {}
    for s in scenes:
        narration = getattr(s, "narration", "") or ""
        for w in content_words(narration) - own:
            hits.setdefault(w, set()).add(
                getattr(s, "scene_number", 0))
    return sorted(((w, len(ns)) for w, ns in hits.items() if len(ns) > max_scenes),
                  key=lambda t: -t[1])


# Words that are adjectives (or nouns) despite ending in -ly, so the adverb
# gate below must not flag them: "family" is a subject, "daily meditation"
# is a habit, not padding.
NOT_ADVERBS = {"family", "lovely", "lonely", "lively", "ugly", "daily", "early"}

# Intensifiers that cheapen a line without saying anything: "very tired"
# means less than "tired". The plain word always wins.
INTENSIFIERS = {"very", "really", "just", "quite", "rather"}

# A scene may carry up to two stray adverbs; three or more is padding, not voice.
ADVERBS_PER_SCENE = 2


def adverbs(narration: str) -> list:
    """Adverb padding in a narration, in order of appearance.

    Words ending in -ly ("slowly", "softly", "quietly") plus bare
    intensifiers ("very", "really"). "I"/"a"-style short tokens and the
    NOT_ADVERBS exceptions never count.
    """
    found = []
    for w in re.findall(r"[a-z']+", (narration or "").lower()):
        w = w.strip("'")
        if len(w) <= 2:
            continue
        if w in INTENSIFIERS:
            found.append(w)
        elif len(w) > 4 and w.endswith("ly") and w not in NOT_ADVERBS:
            found.append(w)
    return found


def breath_problems(narration: str) -> list:
    """Why a memory-niche narration is not breath lines, if it is not.

    Returns problem strings (empty when fine): no break at all, or a breath
    over MAX_BREATH_WORDS words. The "/" marks themselves are not counted.
    """
    breaths = split_breaths(narration)
    if len(breaths) < 2:
        # A single breath can still pass if it reads as one complete short
        # line rather than a paragraph.
        only = word_count(breaths[0]) if breaths else 0
        if only > MAX_BREATH_WORDS:
            return [f"{only}-word line with no breath break"]
        if only < MIN_BREATH_WORDS:
            return [f"{only}-word fragment, not a breath"]
        return []
    problems = []
    for b in breaths:
        n = word_count(b)
        if n > MAX_BREATH_WORDS:
            problems.append(f"{n}-word breath without a break")
        elif n < MIN_BREATH_WORDS:
            problems.append(f"{n}-word fragment, not a breath")
    return problems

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
    # The scene as the LLM composed it: a list of shapes with positions,
    # colours and motion. Read by the `remotion_pure` engine, which draws
    # exactly this composition instead of using one of its own diagrams.
    # Optional because older scripts (and models that ignore the request)
    # have no spec, and the renderer falls back to its own treatment then.
    visual_spec: Optional[dict] = None
    manual_style_prompt: Optional[str] = None  # Optional user override for specific artistic direction
    negative_prompt: str = ""
    narration: str = Field(default="", max_length=400)
    duration_seconds: float = Field(default=4.0, ge=2.0, le=8.0)
    transition: TransitionType = TransitionType.CROSSFADE
    caption_position: CaptionPosition = CaptionPosition.CENTER
    # Deprecated compatibility field. Visual prompts are validated for relevance,
    # not against model-generated word lists.
    forbidden_visual_words: List[str] = Field(default_factory=list)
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
        "quickzoom": "quick_zoom",
        "quick_zoom": "quick_zoom",
        "slide": "slide_left",
        "splitslide": "split_slide",
        "split_slide": "split_slide",
        "split": "split_slide",
        "upwardpush": "upward_push",
        "upward_push": "upward_push",
        "pushup": "upward_push",
        "push_up": "upward_push",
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


# Connector words that slip past the stopword list but name no subject. They
# are long enough to rank first in "longest words first", which put "through"
# at the head of a line about octopus hearts.
_CONNECTOR_WORDS = {
    "through", "between", "without", "against", "around", "among", "across",
    "behind", "beyond", "during", "before", "after", "instead", "whether",
    "always", "never", "everything", "anything", "somebody", "nobody",
}


def distinctive_words(text: Any, count: int = 3) -> list:
    """Longest content words first: a cheap proxy for the most specific nouns.

    In "two branchial hearts pump blood to the gills", `branchial` carries
    the subject while `blood` could belong to any script.
    """
    if not isinstance(text, str):
        return []
    return sorted(content_words(text) - _CONNECTOR_WORDS,
                  key=len, reverse=True)[:count]


# Framing presets the grounded prompt rotates through so two scenes grounded
# from their own lines do not come out with identical prompts (which the
# duplicate-scene gate would flag).
_GROUNDED_DETAILS = [
    "dramatic side lighting, shallow depth of field",
    "warm golden rim light, soft shadows",
    "cool even light, high contrast, crisp highlights",
    "overhead studio light, rich colour grading",
    "backlit with volumetric haze",
    "close-up, textured surfaces, muted palette",
]


def grounded_visual_prompt(narration: str, scene_number: int = 1) -> str:
    """A visual prompt built out of the line's own subject words.

    The repair of last resort for a scene whose picture keeps failing the
    relevance gate. The subject words come from the narration, so the result
    shares vocabulary with the line by construction -- the gate cannot call
    it unrelated. Framing language the line never used makes up most of the
    prompt, which also keeps it safely under the echo threshold.

    Two distinctive words, not three: a line whose entire content vocabulary
    is two or three words would otherwise come back as an echo of itself.
    """
    picks = distinctive_words(narration, 2)
    detail = _GROUNDED_DETAILS[max(0, scene_number - 1) % len(_GROUNDED_DETAILS)]
    if picks:
        subject = " and ".join(picks)
        return (f"A detailed cinematic illustration of {subject}, "
                f"{detail}, vertical composition")
    # Nothing specific in the line to draw; keep it an honest scene-setter.
    return (f"A cinematic still-life composition, {detail}, "
            "richly detailed, vertical composition")


def visual_is_unrelated(narration: str, visual_prompt: str, min_shared: int = 1) -> bool:
    """True when the image prompt ignores what the line actually talks about.

    This gate used to throw away good art. A line about acidification and its
    picture of a dissolving seashell share no exact word ("shell" against
    "seashell"), so a line-per-line check called it off-topic, the prompt got
    rewritten, and the rewrite came back generic -- which is the drift this was
    meant to prevent.

    So it now only fires on the failure it can actually see: a thin prompt with
    no connection to the line. A rich, specific prompt is left alone, because
    surreal art legitimately reaches for an object one step from the wording
    (a shell for erosion, a vault for a sediment archive).
    """
    spoken = content_words(narration)
    pictured = content_words(visual_prompt)
    if len(spoken) < 2:
        return False
    if len(pictured & spoken) >= min_shared:
        return False
    # A thin prompt is a motif, not a description of this line.
    if len(pictured) < 12:
        return True
    # Nothing shared at all, and nothing concrete either: the prompt is about
    # something the line never mentioned.
    return len(pictured) < 18 and not (pictured & set(distinctive_words(narration)))


ECHO_THRESHOLD = 0.9
MAX_ECHO_SCENES = 4


def visual_is_echo(narration: str, visual_prompt: str) -> bool:
    """True when the image prompt is the spoken line repeated back.

    Asked to fill both fields at once, a small model puts the narration into
    visual_prompt unchanged. That passes a relevance test -- it is about the
    line -- but it is a sentence, not a picture description, and prose in a
    prompt makes Qwen-Image attempt to render the words as text.
    """
    spoken = content_words(narration)
    drawn = content_words(visual_prompt)
    if len(spoken) < 3 or not drawn:
        return False
    return len(spoken & drawn) / len(spoken) >= ECHO_THRESHOLD


def count_echo_scenes(scenes: List) -> int:
    """Count scenes where visual_prompt echoes narration."""
    return sum(1 for s in scenes if s.visual_prompt and visual_is_echo(s.narration, s.visual_prompt))


# Words that carry a thought forward. A line with none of these opens a new
# thought rather than continuing the previous one.
_REFERENTS = {
    "it", "its", "that", "those", "them", "they", "their", "which", "so",
    "this", "these", "and", "but", "then", "yet", "still", "even", "because",
    "while", "where", "when", "once", "both", "each", "such",
}


def _scene_narration(scene) -> str:
    """A scene's spoken line, from either a model Scene or a repository Scene.

    The two spell the field differently (`narration` against `narration_text`),
    and a helper that reads only one is a crash when handed the other.
    """
    if scene is None:
        return ""
    if isinstance(scene, dict):
        return (scene.get("narration")
                or scene.get("narration_text") or "")
    return (getattr(scene, "narration", None)
            or getattr(scene, "narration_text", None) or "")


def fragmented_scenes(scenes: List) -> List[int]:
    """Scene numbers whose line reads as a separate fact, not a continuous one.

    A script is eight lines cut from one speech. The way to tell the difference
    is not vocabulary -- it is whether each line leans on the one before it.
    A line that names its subject in full and opens a brand-new thought could
    sit anywhere in the reel, which is exactly what makes a script read as a
    list of trivia with a beat between each.

    Scene 1 is never flagged: it is the line that introduces the subject, so a
    full name and a fresh thought are what it is for.
    """
    if not scenes:
        return []
    out: List[int] = []
    for i, s in enumerate(scenes):
        if i == 0:
            continue
        narration = (_scene_narration(s) or "").lower()
        if not narration:
            continue
        words = re.findall(r"[a-z']+", narration)
        if len(words) < 4:
            continue
        # A line that leans on the one before it says so: "it", "that",
        # "which", "so", "those". Sharing a subject word is NOT evidence of
        # connection -- repeating the subject in full on every line is exactly
        # the fragmentation this detects, so counting shared nouns as
        # connection makes the check blind to its own target.
        if not any(w in _REFERENTS for w in words):
            out.append(getattr(s, "scene_number", None) or (i + 1))
    return out


def _split_sentences(text: str) -> List[str]:
    """Split narration into sentences, keeping the terminator."""
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _norm_sentence(sentence: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", sentence.lower()).strip()


_UNKNOWN_AUTHORS = {
    "unknown", "anonymous", "anon", "anon.", "unattributed", "unkown",
    "someone", "no one", "nobody", "author unknown",
}

_QUOTE_TAIL = re.compile(
    r"""^(?P<quote>['"“”].+?['"“”.!?…]+)\s*[-–—]\s*(?P<author>.+?)\.?$"""
)


def naturalize_quote(narration: str) -> str:
    """Rewrite a trailing `"..." - Name` attribution into spoken language.

    The TTS voice reads the dash literally ("quote dash William..."), which
    sounds broken. Known authors become "As X said, ..."; unknown ones lose
    the tag entirely instead of announcing "Unknown".
    """
    if not isinstance(narration, str):
        return narration
    match = _QUOTE_TAIL.match(narration.strip())
    if not match:
        return narration
    quote = match.group("quote").strip()
    author = match.group("author").strip().rstrip(".")
    if not quote or not author:
        return narration
    if author.lower().strip("\"'") in _UNKNOWN_AUTHORS:
        return quote
    return f"As {author} said, {quote}"


def dedupe_sentences(narration: str, threshold: float = 0.8) -> str:
    """Drop sentences that repeat an earlier one in the same field.

    Small models sometimes emit "X. X." or a near-copy with one word swapped.
    The voice would speak the line twice, which reads as a production mistake.
    """
    sentences = _split_sentences(narration)
    if len(sentences) < 2:
        return narration.strip()
    kept: List[str] = []
    kept_norms: List[str] = []
    kept_words: List[set] = []
    for sentence in sentences:
        norm = _norm_sentence(sentence)
        if not norm:
            continue
        words = content_words(sentence)
        duplicate = norm in kept_norms
        if not duplicate and words:
            for earlier in kept_words:
                smaller, larger = (words, earlier) if len(words) <= len(earlier) else (earlier, words)
                # Short sentences share little vocabulary by construction, so
                # a single shared content word already means a restatement.
                bar = threshold if len(smaller) >= 3 else 0.5
                if smaller and len(smaller & larger) / len(smaller) >= bar:
                    duplicate = True
                    break
        if not duplicate:
            kept.append(sentence)
            kept_norms.append(norm)
            kept_words.append(words)
    return " ".join(kept) if kept else sentences[0]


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
        # Never substitute the narration here. Doing so made an empty prompt
        # look filled while it was the spoken line in a picture prompt, and
        # prose in a prompt makes Qwen-Image try to render the words. An empty
        # field now stays empty so validation reports it and the topic fails
        # with the reason, instead of the art silently coming out wrong.
        if is_placeholder(prompt) or not prompt:
            prompt = ""
        elif len(prompt) < MIN_USEFUL_PROMPT:
            prompt = f"{prompt}{PROMPT_QUALITY_TAIL}"
        scene["visual_prompt"] = prompt[:900]

        narration = _text(scene.get("narration"), "")
        if is_placeholder(narration):
            narration = ""
        narration = naturalize_quote(narration)
        narration = dedupe_sentences(narration)
        # MIN_SCRIPT_SENTENCE is the hard floor (a line this short carries no
        # information and gets rewritten); MIN_LINE_WORDS is the target the
        # prompt asks for.
        if 0 < word_count(narration) < MIN_SCRIPT_SENTENCE:
            scene["needs_narration"] = True
        scene["narration"] = narration.strip()[:400]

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

    return out


def _strip_foreign_narration(scenes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove any clause of a picture prompt that is another scene's line.

    Asked for the narration and the picture prompt of every scene in one
    response, the model sometimes trails the next scene's spoken sentence at the
    end of the current scene's prompt. Nothing caught it: the echo check
    compares a prompt against its own line, and a borrowed sentence looks like
    new content. The model then draws whatever that sentence describes, which is
    how a deep-sea scene ended up as a portrait.
    """
    spoken = []
    for scene in scenes:
        words = [w for w in re.findall(r"[a-z][a-z'-]{2,}",
                                       str(scene.get("narration", "")).lower())]
        for start in range(len(words) - 4):
            spoken.append((set(words[start:start + 5]),
                           scene.get("scene_number")))
    if not spoken:
        return scenes

    for scene in scenes:
        prompt = str(scene.get("visual_prompt", "") or "")
        if not prompt:
            continue
        kept = []
        dropped = []
        for clause in re.split(r"(?<=[,.])\s+", prompt):
            words = set(re.findall(r"[a-z][a-z'-]{2,}", clause.lower()))
            if len(words) < 4:
                kept.append(clause)
                continue
            owner = None
            for window, number in spoken:
                if number == scene.get("scene_number"):
                    continue
                if len(window & words) / max(1, len(window)) >= 0.8:
                    owner = number
                    break
            if owner is None:
                kept.append(clause)
            else:
                dropped.append((owner, clause))
        if dropped:
            scene["visual_prompt"] = ", ".join(
                c.strip(" ,.") for c in kept if c.strip(" ,.")
            ).strip(" ,.")
            logger.warning(
                "Scene %s prompt carried another scene's line (from scene %s); "
                "dropped: %s", scene.get("scene_number"),
                dropped[0][0], dropped[0][1][:60])
    return scenes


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

    scenes = _strip_foreign_narration(
        _renumber([s for s in raw_scenes if isinstance(s, dict)]))

    payload = {
        "research": data.get("research") if isinstance(data.get("research"), dict) else {},
        "script": data.get("script") if isinstance(data.get("script"), dict) else {},
        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
        "scenes": scenes,
    }
    package = ProductionPackage.model_validate(payload)
    for s in package.scenes:
        # A model that skips the field fails the whole package otherwise, and
        # a model that skips it once skips it on every retry. The words are
        # derivable from the narration it did write, so derive them -- raw
        # words, not stems, since the echo check matches substrings.
        if not getattr(s, "forbidden_visual_words", None):
            raw = [w.strip("'-") for w in
                   re.findall(r"[a-z][a-z'-]{2,}", (s.narration or "").lower())]
            raw = [w for w in raw if w not in STOPWORDS and len(w) > 3]
            s.forbidden_visual_words = sorted(set(raw), key=len,
                                              reverse=True)[:4]
    return package


def scene_gap(package) -> int:
    """How many more scenes the script needs to reach the minimum length."""
    return max(0, MIN_SCENES - len(package.scenes))


def merge_scenes(package, new_scenes) -> None:
    """Append scenes, dropping any that repeat an existing line, and renumber."""
    if not new_scenes:
        return
    kept = [s.model_dump() for s in package.scenes]
    seen = [content_words(s.narration) for s in package.scenes if s.narration]

    for scene in new_scenes:
        raw = scene.model_dump() if hasattr(scene, "model_dump") else dict(scene)
        words = content_words(_text(raw.get("narration"), ""))
        if words and any(
            len(words & earlier) / len(words | earlier) >= 0.7
            for earlier in seen if earlier
        ):
            continue
        if words:
            seen.append(words)
        kept.append(raw)

    package.scenes = normalize_package({"scenes": kept}).scenes
