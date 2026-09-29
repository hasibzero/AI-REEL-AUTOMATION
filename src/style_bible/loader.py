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


@lru_cache(maxsize=10)
def load_style_bible(niche: str) -> Dict[str, Any]:
    path = Path(__file__).parent.parent.parent / "style_bibles" / f"{niche}.yaml"
    if not path.exists():
        path = Path(__file__).parent.parent.parent / "style_bibles" / "science.yaml"
    with open(path) as f:
        niche_style = yaml.safe_load(f)
    
    # Merge with base surreal fine-art style
    merged = _merge_styles(SURREAL_FINE_ART_BASE, niche_style)
    return merged


def _merge_styles(base: Dict, niche: Dict) -> Dict:
    """Deep merge niche style over base surreal style"""
    import copy
    result = copy.deepcopy(base)
    
    # Merge visual_identity
    if "visual_identity" in niche:
        for key, value in niche["visual_identity"].items():
            if key in result["base_visual_identity"] and isinstance(value, list) and isinstance(result["base_visual_identity"][key], list):
                # For lists, prepend niche-specific items
                result["base_visual_identity"][key] = value + result["base_visual_identity"][key]
            else:
                result["base_visual_identity"][key] = value
    
    # Add niche-specific overrides at top level
    for key in ["character", "typography", "transitions", "audio", "platform_adjustments"]:
        if key in niche:
            result[key] = niche[key]
    
    # Ensure visual_identity exists at top level for compatibility
    result["visual_identity"] = result["base_visual_identity"]
    
    return result


def get_platform_config(style: Dict[str, Any], platform: str) -> Dict[str, Any]:
    return style.get("platform_adjustments", {}).get(platform, {})


def build_style_summary(style: Dict[str, Any]) -> str:
    v = style["visual_identity"]
    t = style["typography"]
    return f"""
Visual Identity (Surreal Conceptual Fine Art):
- Style: {style.get('style_category', 'surreal_conceptual_fine_art')}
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

    positive = _strip_text_requests(positive)
    negative = v.get('negative_prompt_additions', '')
    return positive.strip(), negative.strip()


# --- prompt composition -----------------------------------------------------

# Kept deliberately short. The scene's own words are written by the AI and the
# model's picture belongs to them; a long canned tail appended to every prompt
# is what made every scene look like the same poster.
DETAIL_TAIL = "highly detailed, fine-art editorial photograph"
SHORT_CONSTRAINTS = (
    "unpeopled scene, no human figure, no text, no lettering, no watermark"
)
DEFAULT_CAMERA = "macro close-up, shallow depth of field"
DEFAULT_LIGHTING = "single strong side light, deep shadows"

# Clauses like these add nothing and fight each other for the model's attention.
_BOILERPLATE = re.compile(
    r"\b(masterpiece|award[- ]winning|8k|4k|uhd|hd\b|highly detailed|ultra"
    r"[- ]?detailed|intricate details?|trending|viral|artstation|ai[- ]generated"
    r"|generated art|concept art|editorial illustration|digital art|3d render"
    r"|octane|unreal engine|professional|high[- ]quality|sharp focus|best"
    r"[- ]quality|highly realistic|hyperrealistic|photorealistic|true detail"
    r"|fine[- ]art photography|art photography|photography|photo\b|illustration"
    r"|painting|render|painting|8-bit|ultrawide|wide[- ]shot)\b",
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
    """Turn a scene's art direction into one plain sentence per aspect."""
    v = style.get("visual_identity", {})
    subject, lighting, camera, materials = [], None, None, []

    for clause in _clauses(scene_prompt):
        if _BOILERPLATE.search(clause) or _FILLER.search(clause):
            continue
        # "macro detail of glaze and stone grain" is a material note about the
        # picture, not a picture of anything.
        detail_note = _DETAIL_NOTE.match(clause)
        if detail_note:
            for word in re.findall(r"[a-z][a-z-]{3,}", detail_note.group(1).lower()):
                if word not in materials:
                    materials.append(word)
            continue
        weight = _subject_weight(clause)
        has_light = bool(_LIGHTING.search(clause))
        has_camera = bool(_CAMERA.search(clause))
        found_materials = []
        if _MATERIAL.search(clause):
            for word in re.findall(r"[a-z][a-z-]{3,}", clause.lower()):
                if _MATERIAL.fullmatch(word) and word not in materials:
                    materials.append(word)
                    found_materials.append(word)

        if has_camera:
            # "macro detail of glaze" is mostly a material note: keep the
            # canonical camera term and leave the wording in the subject.
            if camera is None:
                camera = "macro close-up" if weight < 4 else camera
            if weight >= 4:
                subject.append(clause)
                continue
            if camera is None:
                camera = clause
                continue
        if has_light and lighting is None and weight < 4:
            lighting = clause
            continue
        if found_materials and weight < 2:
            continue
        subject.append(clause)

    if not subject:
        # Nothing survived the filter: keep the raw prompt so a hand-written
        # one is never silently emptied out.
        return f"{scene_prompt.strip()}. {DETAIL_TAIL}. {SHORT_CONSTRAINTS}"

    # The subject is the clause carrying the most information, not the first
    # one: the 8B often opens with "deep negative space" and puts the object
    # three clauses later.
    subject.sort(key=_subject_weight, reverse=True)
    while len(subject) > 1 and _subject_weight(subject[-1]) <= 2:
        subject.pop()
    lead = subject[0]
    supporting = subject[1:2]
    if not camera:
        # The bible's camera list starts at "wide angle", which throws away the
        # material detail this style depends on. Only honour a camera the scene
        # actually asked for.
        camera = DEFAULT_CAMERA
    if not lighting:
        lighting = _bible_term(v.get("lighting"), DEFAULT_LIGHTING)
    if not materials:
        materials = [str(m) for m in v.get("materials", [])[:2]]

    sentence = f"{lead.rstrip('.')}."
    if supporting:
        sentence += " " + ", ".join(s.rstrip('.') for s in supporting) + "."
    sentence += f" {camera}, {lighting}"
    if materials:
        sentence += ", " + ", ".join(materials[:3]) + " material"
    sentence += f", {DETAIL_TAIL}, {SHORT_CONSTRAINTS}"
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