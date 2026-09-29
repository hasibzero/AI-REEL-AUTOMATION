import yaml
import re
from pathlib import Path
from functools import lru_cache
from typing import Dict, Any, Optional

from src.llm.models import content_words

from src.llm.models import distinctive_words


# Base surreal conceptual fine-art style (applied to all niches)
SURREAL_FINE_ART_BASE = {
    "style_category": "surreal_conceptual_fine_art",
    "description": "High-end surreal conceptual / fine-art visual storytelling. Sculptural compositions in stone, metal, ceramic, plaster. Mixed-media collage: sculpture + photography + illustration. Symbolic/metaphorical imagery. Dreamlike but physically believable. Editorial/gallery-quality. Highly detailed textures (cracks, stone grain, paper, metal, vegetation). Sophisticated composition and negative space. Muted elegant palettes with selective accent colors. Cinematic dramatic lighting. Complex objects/environments merged into single coherent artwork. Not generic AI art. No photorealistic people as main subject.",
    "base_visual_identity": {
        "palette": {
            "primary": ["#1A1A2E", "#16213E", "#0F3460"],
            "accent": ["#E94560", "#F5F5F5", "#FFD700"],
            "background": "#0D0D1A"
        },
        "materials": [
            "stone", "metal", "ceramic", "plaster", "marble", "bronze", "oxidized copper",
            "weathered concrete", "handmade paper", "dried vegetation", "wax", "charcoal"
        ],
        "lighting": "cinematic, dramatic, chiaroscuro, volumetric, rim light, god rays, candlelight, bioluminescent accents",
        "composition": "sophisticated negative space, golden ratio, rule of thirds, asymmetrical balance, layered depth, sculptural forms emerging from darkness",
        "camera": "medium format, tilt-shift perspective, macro detail, overhead flat-lay, dramatic low angle, forced perspective",
        "texture_keywords": "cracks, stone grain, patina, oxidation, weathering, paper fibers, metal brushing, ceramic glaze, plaster roughness, organic decay, fossilization",
        "style_modifiers": "gallery-quality, museum-piece, editorial illustration, fine art photography, sculptural installation, mixed media assemblage, symbolic surrealism, metaphysical art",
        "negative_prompt_additions": "photorealistic human, portrait, face, skin, generic ai art, smooth plastic, cartoon, illustration, flat, low detail, blurry, watermark, text, title, logo, username, ugly, deformed, noise, artifacts, oversaturated, neon, cyberpunk, anime, 3d render look, octane render, unreal engine"
    }
}


@lru_cache(maxsize=20)
def _load_cached(niche: str, mtime_ns: int) -> Dict[str, Any]:
    path = Path(__file__).parent.parent.parent / "style_bibles" / f"{niche}.yaml"
    if not path.exists():
        path = Path(__file__).parent.parent.parent / "style_bibles" / "science.yaml"
    with open(path) as f:
        niche_style = yaml.safe_load(f)

    # Merge with base surreal fine-art style
    merged = _merge_styles(SURREAL_FINE_ART_BASE, niche_style)
    return merged


def load_style_bible(niche: str) -> Dict[str, Any]:
    """Load a niche bible, invalidating the cache when the YAML changes.

    The web editor (and hand edits) write the YAML directly; without the
    mtime in the cache key the running API/worker would keep serving the
    version from process start forever.
    """
    base = Path(__file__).parent.parent.parent / "style_bibles"
    path = base / f"{niche}.yaml"
    if not path.exists():
        path = base / "science.yaml"
    try:
        mtime_ns = path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    return _load_cached(niche, mtime_ns)


def _merge_styles(base: Dict, niche: Dict) -> Dict:
    """Merge a niche bible over the base surreal fine-art style.

    The niche always inherits the base's materials, lighting and surface
    language. A niche file used to be able to declare its own
    `style_category` and replace the identity wholesale, which is how the
    "clean 2D vector illustration, smooth gradients, soft cel shading"
    aesthetic ended up in every prompt: Qwen-Image averaged that in with the
    fine-art base and produced flat vector art, which is the look this
    pipeline is meant to avoid. A niche can now add to the identity, not
    swap it out.
    """
    import copy
    result = copy.deepcopy(base)

    identity = niche.get("base_visual_identity") or niche.get("visual_identity") or {}
    for key, value in identity.items():
        if key in result["base_visual_identity"] and isinstance(value, list) and isinstance(
            result["base_visual_identity"][key], list
        ):
            # For lists, prepend niche-specific items
            result["base_visual_identity"][key] = value + result["base_visual_identity"][key]
        else:
            result["base_visual_identity"][key] = value

    # Niche-level keys, including its own style_category, still apply.
    for key, value in niche.items():
        if key in ("base_visual_identity", "visual_identity"):
            continue
        result[key] = value

    for key in ["character", "typography", "transitions", "audio", "platform_adjustments"]:
        if key in niche:
            result[key] = niche[key]

    result["visual_identity"] = result["base_visual_identity"]
    return result


def get_platform_config(style: Dict[str, Any], platform: str) -> Dict[str, Any]:
    return style.get("platform_adjustments", {}).get(platform, {})


def is_surreal(style: Dict[str, Any]) -> bool:
    return style.get("style_category", "surreal_conceptual_fine_art") == "surreal_conceptual_fine_art"


def visual_directives(style: Dict[str, Any]) -> Dict[str, str]:
    """Template variables describing the niche's visual style for LLM prompts.

    Keeps the script/visual/repair prompts in the niche's own medium instead
    of hardcoding surreal fine-art wording everywhere.
    """
    if is_surreal(style):
        return {
            "style_name": "Surreal Conceptual Fine Art",
            "medium": "object-based surreal fine-art scene",
            "figure_rule": "No people, faces, bodies or human figures, even as statues. Use objects, animals, architecture, landscape and abstract forms instead.",
            "approach": "Think sculptural installation, not illustration.",
            "example": "A fractured marble sculpture of a human heart, veins turning into golden rivers flowing into cracked porcelain vessels, dramatic chiaroscuro lighting, volumetric dust motes, macro detail of stone grain and gold leaf veins, emerging from dark void, museum-quality sculptural installation, 9:16 vertical",
        }
    return {
        "style_name": "Cinematic Educational Vector Cartoon",
        "medium": "cinematic educational vector cartoon scene",
        "figure_rule": "Simplified cartoon figures and silhouettes with minimal facial detail are allowed; never photorealistic people, realistic skin, anime, or childish styles.",
        "approach": "Think clean 2D vector illustration with subtle 2.5D depth, bold contours, simple readable shapes.",
        "example": "Clean 2D vector illustration of a swirling blue-and-orange black hole accretion disk with glowing matter spiraling inward, a small simply-drawn astronaut silhouette for scale, soft cel shading, subtle volumetric glow, strong silhouette, uncluttered deep-space background, 9:16 vertical",
    }


def build_style_summary(style: Dict[str, Any]) -> str:
    v = style["visual_identity"]
    t = style["typography"]
    category = style.get("style_category", "surreal_conceptual_fine_art")
    header = category.replace("_", " ").title()
    description = style.get("description", "")
    head = f"""
Visual Identity ({header}):
- Style: {category}"""
    if description:
        head += f"\n- Look: {description[:400]}"
    return head + f"""
- Palette: Primary {v['palette']['primary']}, Accent {v['palette']['accent']}, BG {v['palette']['background']}
- Materials: {', '.join(v['materials'][:8])}...
- Lighting: {v['lighting']}
- Composition: {v['composition']}
- Camera: {v['camera']}
- Textures: {v.get('texture_keywords', '')}
- Modifiers: {v.get('style_modifiers', '')}

Typography:
- Primary Font: {t['fonts']['primary']}
- Colors: Primary {t['colors']['primary']}, Accent {t['colors']['accent']}
- Stroke: {t['stroke']['width']}px {t['stroke']['color']}
- Animation: {t['animation']}
- Placement Options: {', '.join(t['placement_options'])}

Transitions: Default {style['transitions']['default']}, Per-type: {style['transitions']['scene_types']}
"""


def build_comfy_prompt(
    scene_prompt: str,
    style: Dict[str, Any],
    manual_override: Optional[str] = None,
    scene_text: Optional[str] = None,
) -> tuple[str, str]:
    """Build ComfyUI positive and negative prompts.

    The style bible is filtered down to one subject, one camera and one light.
    The previous version concatenated the whole bible -- 12 materials, four
    camera terms, a dozen "gallery-quality/museum-piece" style tokens -- on top
    of the scene prompt, and Qwen-Image averages that into undifferentiated
    mush. Stacking contradictory directions is what produces generic AI slop,
    so anything that is not part of the subject is dropped and the shot is
    described once, plainly.

    `scene_text` (the spoken line) is deliberately NOT pasted into the image
    prompt. Prose in a prompt makes the model try to render the words, and the
    link between line and picture is already enforced upstream by
    `visual_is_unrelated()` plus the rewrite pass.

    The negative prompt is kept for models/versions that honour it, but Qwen-Image
    adheres to it very weakly -- a test asking for "no portrait" under a negative
    of "photorealistic human, portrait, face" still produced a photorealistic
    face. Constraints that must hold are therefore stated in the POSITIVE prompt
    (POSITIVE_CONSTRAINTS) rather than only negated.
    """
    v = style["visual_identity"]

    if manual_override:
        positive = _compose(manual_override, style)
    else:
        positive = _compose(scene_prompt, style)

    # A niche bible may ship a metaphor system (finance does): when the
    # spoken line is about debt, the picture gets a debt metaphor instead of
    # whatever generic motif the LLM reached for.
    metaphor = metaphor_for(scene_text or scene_prompt, style)
    if metaphor and metaphor.lower() not in positive.lower():
        positive = f"{positive}, visual metaphor: {metaphor}"

    positive = _strip_text_requests(positive)
    negative = v.get('negative_prompt_additions', '')
    return positive.strip(), negative.strip()


def metaphor_for(scene_text: Any, style: Dict[str, Any]) -> str:
    """Best-matching visual metaphor from the bible's metaphor_system.

    Scores each entry by shared stemmed content words with the spoken line
    and returns the top one, requiring at least two shared words so short
    lines don't match everything. Empty string when the bible defines no
    metaphor system or nothing matches.
    """
    system = style.get("metaphor_system")
    if not isinstance(system, dict) or not isinstance(scene_text, str):
        return ""
    spoken = content_words(scene_text)
    if len(spoken) < 2:
        return ""
    best, best_score = "", 0
    for key, items in system.items():
        key_words = content_words(str(key).replace("_", " "))
        key_hit = bool(spoken & key_words)
        candidates = [key] if isinstance(items, str) else list(items or [])
        for item in candidates:
            if not isinstance(item, str) or not item.strip():
                continue
            overlap = len(spoken & (content_words(item) | key_words))
            # Naming the concept ("debt", "compound interest") outweighs
            # incidental shared words elsewhere.
            score = overlap + (3 if key_hit else 0)
            if score > best_score:
                best, best_score = item.strip(), score
    return best if best_score >= 2 else ""


# --- prompt composition -----------------------------------------------------

# Kept deliberately short. The scene's own words are written by the AI and the
# model's picture belongs to them; a long canned tail appended to every prompt
# is what made every scene look like the same poster.
DETAIL_TAIL = "highly detailed, fine-art editorial photograph"
SHORT_CONSTRAINTS = (
    "unpeopled scene, no human figure, no text, no lettering, no watermark"
)
CARTOON_DETAIL_TAIL = "clean vector illustration, smooth gradients, soft cel shading"
CARTOON_CONSTRAINTS = (
    "no photorealistic people, no realistic skin, no readable text, "
    "no letters, no watermark"
)
DEFAULT_CAMERA = "macro close-up, shallow depth of field"
DEFAULT_LIGHTING = "single strong side light, deep shadows"


def _style_tails(style: Dict[str, Any]) -> tuple:
    """Detail tail, constraints and fallback camera/light for the style.

    A niche with its own style_category (e.g. science's educational vector
    cartoon) must not inherit the surreal house defaults: "unpeopled" would
    forbid the simplified figures the cartoon style explicitly allows, and
    "fine-art editorial photograph" would pull every render toward photos.
    A niche bible may also override via its own `positive_constraints` key.
    """
    v = style.get("visual_identity", {})
    custom = style.get("positive_constraints")
    if not is_surreal(style):
        return (
            CARTOON_DETAIL_TAIL,
            custom or CARTOON_CONSTRAINTS,
            _bible_term(v.get("camera"), "wide educational composition"),
            _bible_term(v.get("lighting"), "soft cinematic lighting"),
        )
    return (
        DETAIL_TAIL,
        custom or SHORT_CONSTRAINTS,
        DEFAULT_CAMERA,
        _bible_term(v.get("lighting"), DEFAULT_LIGHTING),
    )

# Clauses like these add nothing and fight each other for the model's attention.
_BOILERPLATE = re.compile(
    r"\b(masterpiece|award[- ]winning|8k|4k|uhd|hd\b|highly detailed|ultra"
    r"[- ]?detailed|intricate details?|trending|viral|artstation|ai[- ]generated"
    r"|generated art|concept art|editorial illustration|digital art|3d render"
    r"|octane|unreal engine|professional|high[- ]quality|sharp focus|best"
    r"[- ]quality|highly realistic|hyperrealistic|photorealistic|true detail"
    r"|fine[- ]art photography|art photography|photography|photo\b|illustration"
    r"|painting|render|painting|8-bit|ultrawide|wide[- ]shot|flat\b|flat design"
    r"|2\.5d|smooth gradients?|cel[- ]shad\w*|chibi|icon\b|clip[- ]art)\b",
    re.I,
)
# Cartoon variant: medium words ("illustration", "cartoon", "vector",
# "concept art", "digital art") name the style itself, so they survive.
# Everything else is stripped exactly like the surreal variant.
_BOILERPLATE_CARTOON = re.compile(
    r"\b(masterpiece|award[- ]winning|8k|4k|uhd|hd\b|highly detailed|ultra"
    r"[- ]?detailed|intricate details?|trending|viral|artstation|ai[- ]generated"
    r"|generated art|editorial illustration|3d render"
    r"|octane|unreal engine|professional|high[- ]quality|sharp focus|best"
    r"[- ]quality|highly realistic|hyperrealistic|photorealistic|true detail"
    r"|fine[- ]art photography|art photography|photography|photo\b"
    r"|8-bit|ultrawide|wide[- ]shot)\b",
    re.I,
)
# Composition/background filler: true of every shot, so they crowd out the
# subject without adding anything.
_FILLER = re.compile(
    r"\b(negative space|empty space|9:16|16:9|1:1|4:5|vertical|horizontal|"
    r"background|foreground|upright|centered|centred|symmetrical|balanced "
    r"composition|rule of thirds|leading lines|depth of field|shallow|portrait "
    r"orientation|landscape orientation|in the distance|dark backdrop|void)\b",
    re.I,
)
_LIGHTING = re.compile(
    r"\b(light|lighting|lighted|lit|glow|glowing|glows|luminous|illuminated|"
    r"chiaroscuro|spotlight|backlit|rim light|rim-lit|volumetric|sunlight|"
    r"candlelit|lantern|shadows|shadow|glow-in-the-dark|halo of light)\b",
    re.I,
)
_CAMERA = re.compile(
    r"\b(macro|close-?up|wide angle|aerial|drone|overhead|top-down|low angle|"
    r"eye level|bird'?s[- ]eye|lens|bokeh|depth of field|telephoto|fisheye|"
    r"still life|product shot|portrait orientation|vertical)\b",
    re.I,
)
_MATERIAL = re.compile(
    r"\b(marble|bronze|stone|glass|ceramic|porcelain|plaster|copper|brass|"
    r"iron|steel|gold|silver|obsidian|jade|wood|bone|ivory|clay|terracotta|"
    r"crystal|quartz|coral|shell|carbon|paper|canvas|concrete|granite|slate|"
    r"patina|oxidation|weathering|glaze|brushing|metallic|rust|verdigris|"
    r"micro[- ]?crack|cracks|fissures|lacquer|enamel|fabric|silk|velvet)\b",
    re.I,
)


def _clauses(text: str) -> list:
    parts = re.split(r"[.;,]| - | \+ ", text or "")
    return [p.strip(" ,.-") for p in parts if p and p.strip(" ,.-")]


def _subject_weight(clause: str) -> int:
    """How much a clause actually says, ignoring filler words."""
    return len(content_words(clause))


_DETAIL_NOTE = re.compile(
    r"^(?:macro|close[- ]?up|tight)\s+(?:detail|view|shot)\s+of\s+(.+)$", re.I
)

# Clauses that explain the image instead of describing it. "representing the
# beauty and mystery of time" is an instruction, not a subject, and leading
# with it left the actual object out of the rendered picture.
_ABSTRACT_LEAD = re.compile(
    r"^(representing|symbolizing|symbolising|showing|illustrating|evoking|"
    r"expressing|conveying|depicting|portraying|suggesting|signifying|"
    r"highlighting|communicating)\b",
    re.I,
)


def _bible_term(value, default: str) -> str:
    """First usable phrase from a style-bible field, else the default.

    The bible's camera/lighting strings are long comma lists ("macro,
    cinematic, aerial..."). Taking the head gives useless fragments like
    "macro", so a term has to say something to be used.
    """
    for part in str(value or "").split(","):
        part = part.strip()
        if _subject_weight(part) >= 2:
            return part
    return default


def _compose(scene_prompt: str, style: Dict[str, Any]) -> str:
    """Clean the scene's art direction without rewriting it.

    The AI writes the picture; this only removes the noise around it. It must
    not paraphrase: an earlier version split the text on commas, which cut
    "A massive, glowing nebula" in half and promoted the trailing clause, so
    the object the AI had actually chosen never reached the model. Sentences
    are now kept whole, the camera and light are read from them without being
    removed, and the abstract "representing X" tails are demoted rather than
    deleted.
    """
    v = style.get("visual_identity", {})
    detail_tail, constraints, default_camera, default_lighting = _style_tails(style)
    boilerplate = _BOILERPLATE_CARTOON if not is_surreal(style) else _BOILERPLATE
    kept, lighting, camera, materials = [], None, None, []

    # Sentences, not commas: the AI's subject can contain both.
    for sentence in re.split(r"[.;]", scene_prompt or ""):
        sentence = sentence.strip(" ,-")
        if not sentence:
            continue
        if boilerplate.search(sentence):
            # Strip the filler words, not the whole clause: "A clean vector
            # illustration of a blue planet" still names a planet, and throwing
            # it away left the prompt with nothing to draw.
            parts = []
            for part in (p.strip() for p in sentence.split(",")):
                cleaned = boilerplate.sub(" ", part)
                cleaned = re.sub(
                    r"\b(clean|modern|polished|premium|simple|vector|cartoon|"
                    r"sketch|style|artwork|rendered)\b", " ", cleaned, flags=re.I)
                cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -/")
                # "A clean vector illustration of a planet" -> "of a planet":
                # the article is left dangling once its noun is stripped.
                cleaned = re.sub(r"^(?:an?|the)\s+(?=(?:of|in|with|on|for)\b)",
                                 "", cleaned, flags=re.I)
                if cleaned and len(content_words(cleaned)) >= 2:
                    parts.append(cleaned)
            sentence = ", ".join(parts)
            if not sentence:
                continue
        # "macro detail of glaze and stone grain" is a material note, and
        # "macro detail of texture and structure" is filler: neither is a
        # subject, so harvest real material words and drop the rest.
        note = _DETAIL_NOTE.match(sentence)
        if note:
            materials += [
                w for w in re.findall(r"[a-z][a-z-]{3,}", note.group(1).lower())
                if _MATERIAL.fullmatch(w) and w not in materials
            ]
            continue
        if _FILLER.search(sentence) and _subject_weight(sentence) < 3:
            continue

        for part in (p.strip() for p in sentence.split(",")):
            if not part or _ABSTRACT_LEAD.match(part):
                continue
            if lighting is None and _LIGHTING.search(part) and _subject_weight(part) < 4:
                lighting = part
            elif camera is None and _CAMERA.search(part) and _subject_weight(part) < 4:
                camera = part
        for word in re.findall(r"[a-z][a-z-]{3,}", sentence.lower()):
            if _MATERIAL.fullmatch(word) and word not in materials:
                materials.append(word)
        kept.append(sentence)

    if not kept:
        # Nothing survived the filter: keep the raw prompt so a hand-written
        # one is never silently emptied out.
        return f"{scene_prompt.strip()}. {detail_tail}. {constraints}"

    # Lead with something you can photograph. "representing the distortion of
    # time" is a caption, not a subject: the model has nothing to draw. The
    # earliest sentence that names a concrete object wins, and the abstract
    # ones follow as supporting description.
    concrete = [s for s in kept if not _ABSTRACT_LEAD.match(s)]
    abstract = [s for s in kept if _ABSTRACT_LEAD.match(s)]
    ordered = (concrete or kept) + abstract
    lead = ordered[0]
    supporting = ordered[1:3]
    if not camera:
        # The bible's camera list starts at "wide angle", which throws away the
        # material detail this style depends on. Only honour a camera the scene
        # actually asked for.
        camera = default_camera
    if not lighting:
        lighting = _bible_term(v.get("lighting"), default_lighting)
    if not materials:
        materials = [str(m) for m in v.get("materials", [])[:2]]

    sentence = f"{lead.rstrip('.')}."
    if supporting:
        sentence += " " + ", ".join(s.rstrip('.') for s in supporting) + "."
    # Only add a camera/light if the AI's own text does not already say it,
    # otherwise every prompt repeats it twice.
    tail = []
    if camera and camera.lower() not in sentence.lower():
        tail.append(camera)
    if lighting and lighting.lower() not in sentence.lower():
        tail.append(lighting)
    if tail:
        sentence += " " + ", ".join(tail)
    if materials:
        sentence += ", " + ", ".join(materials[:3]) + " material"
    sentence += f", {detail_tail}, {constraints}"
    return sentence


# Small models keep slipping "labelled"/"inscribed" into prompts even when told
# not to, and Qwen-Image happily renders garbled lettering. Dropping the request
# is safer than relying on the constraint to lose the argument. A preceding
# "no" means the wording is already a prohibition, so it is left alone.
_TEXT_REQUESTS = re.compile(
    r",?\s*\b(?<!no )(?<!without )(la?belled|la?beled|inscribed|engraved|"
    r"etched with words|with text|with lettering|with words|"
    r"readable (text|words|letters)|captioned|titled|signage|typography|printed)\b",
    re.IGNORECASE,
)


def _strip_text_requests(prompt: str) -> str:
    cleaned = _TEXT_REQUESTS.sub("", prompt)
    return re.sub(r",\s*,", ",", cleaned).strip(" ,")


# Stated affirmatively because Qwen-Image largely ignores the negative prompt.
# These encode the house style: sculptural fine art, never a photographic person.
POSITIVE_CONSTRAINTS = (
    "sculptural forms only, no people, no faces, no human figures, no human bodies, "
    "no readable text, no letters, no numbers, no signage, "
    "object-based surrealism, handcrafted analogue materials, "
    "editorial fine-art photography, museum installation"
)