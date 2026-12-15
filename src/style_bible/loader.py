import yaml
import re
import logging
from pathlib import Path
from functools import lru_cache
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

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


def _style_is_flat_art(style: Optional[Dict[str, Any]]) -> bool:
    """True when the bible's chosen medium IS vector/flat/illustration.

    Only meaningful for a real bible; a missing one is treated as not flat so
    the surreal house behaviour is unchanged.
    """
    if not isinstance(style, dict):
        return False
    return not is_surreal(style)


def visual_directives(style: Dict[str, Any]) -> Dict[str, str]:
    """Template variables describing the niche's visual style for LLM prompts.

    Keeps the script/visual/repair prompts in the niche's own medium instead
    of hardcoding surreal fine-art wording everywhere.
    """
    if _is_ink_wash(style):
        return {
            "style_name": "Ink and Watercolour",
            "medium": "hand-drawn ink illustration with watercolour wash",
            "figure_rule": (
                "One person is the subject and the face is wanted: close-up or "
                "medium shot, ink contour lines, watercolour skin washes, "
                "restrained expression, tears or a held look allowed. The "
                "person has natural Southern European features -- olive skin, "
                "strong dark brows, full lips, wavy dark brown hair -- drawn "
                "from life, never a stylised manga or anime face, never East "
                "Asian features. Never photorealistic, never a crowd. "
                "Simplified hair, one plain background, no readable text."
            ),
            "approach": (
                "Think a hand-inked page washed with warm pigment on textured "
                "paper, not a photograph and not clean vector art."
            ),
            "example": (
                "A hand-drawn ink and watercolour close-up of a young woman's "
                "face, wet hair against her cheek, one tear, warm sepia and "
                "burnt-orange palette, paper grain, deep shadow, 9:16 vertical"
            ),
        }
    if _is_retro_anime(style):
        return {
            "style_name": "Retro 1990s Anime Film",
            "medium": "hand-drawn 1990s Japanese animation film still",
            "figure_rule": "Figures are faceless by house rule: blank featureless faces, faces turned away or lost in shadow, never eyes, never readable expressions. Never photorealistic people, never glossy modern anime, never chibi or exaggerated eyes.",
            "approach": "Think a scanned cel frame from a lost 1990s film, not a photograph and not clean vector art.",
            "example": "A hand-drawn 1990s anime film still of two figures at a kitchen table in a dim room, faded blue-grey palette with one warm lamp pool, visible film grain, wide still composition, 9:16 vertical",
        }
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
        "figure_rule": "Simplified faceless cartoon figures and silhouettes only -- blank faces with no eyes or features; never photorealistic people, realistic skin, anime, detailed faces, or childish styles.",
        "approach": "Think clean 2D vector illustration with subtle 2.5D depth, bold contours, simple readable shapes.",
        "example": "Clean 2D vector illustration of a swirling blue-and-orange black hole accretion disk with glowing matter spiraling inward, a small simply-drawn astronaut silhouette for scale, soft cel shading, subtle volumetric glow, strong silhouette, uncluttered deep-space background, 9:16 vertical",
    }


def build_mining_brief(style: Dict[str, Any], niche: str) -> str:
    """A niche's own brief for what ideas to suggest.

    The default miner prompt is written to inform: it asks for a claim, a number,
    a contrast, and says outright "facts and knowledge only". That produces
    knowledge topics for every niche, and for a niche about a life that is the
    whole failure -- "today I'm going to explain how love works" is not
    relatable, it is a lecture.

    So a bible can supply `mining:` and replace the brief outright. What the
    script brief says and what the miner suggests have to agree, and this is
    the half that was still contradicting.
    """
    m = style.get("mining") or {}
    if not isinstance(m, dict):
        return ""
    bits = []
    for key in ("brief", "rules", "avoid"):
        for item in ([m[key]] if key == "brief" and m.get(key) else
                     m.get(key) or []):
            item = str(item).strip()
            if item:
                bits.append(item)
    if not bits:
        return ""
    return "\n".join(bits)


def build_writing_brief(style: Dict[str, Any]) -> str:
    """A niche's own instructions for how its script should read.

    The master prompt is one document for every niche, and it is written for
    niches that inform: state a fact, show why it matters, hand it over. That is
    the wrong voice for a niche about things that happened to the writer, where
    the script should read as somebody telling you what happened to them rather
    than a presenter reading a fact card.

    A bible supplies a `writing:` block for those. It is appended to the system
    prompt, so it overrides the general voice without rewriting the shared rules
    -- a niche asks for its own tone and keeps everything else.
    """
    w = style.get("writing") or {}
    if not isinstance(w, dict):
        return ""
    bits = []
    voice = (w.get("voice") or "").strip()
    if voice:
        bits.append(voice)
    research = (w.get("overrides_research") or "").strip()
    if research:
        bits.append("RESEARCH BLOCK: " + research)
    for key, label in (("rules", "Rules"), ("avoid", "Never")):
        for item in w.get(key) or []:
            item = str(item).strip()
            if item:
                bits.append(f"- {item}")
    if not bits:
        return ""
    head = (f"THIS NICHE ({style.get('niche', '?')}) HAS ITS OWN VOICE, "
            f"which overrides the general tone above:")
    return head + "\n" + "\n".join(bits) + "\n"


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
    apply_style: bool = True,
) -> tuple[str, str]:
    """Build ComfyUI positive and negative prompts.

    `apply_style=False` sends the AI's own art direction to ComfyUI as it was
    written, which is the default in the pipeline. The AI is asked for the
    object, its material and surface, one light, one camera and the framing --
    a complete description -- and the style bible was then adding its own
    camera, light and materials on top of all of it, so the model was handed
    two of each and averaged them. What the topic page shows as "written by
    AI" is what gets generated, which is the point: the prompt you can read is
    the prompt that runs.

    With `apply_style=True` the bible's tail is appended as before, for the
    niches that want a house medium forced onto every scene.

    `scene_text` (the spoken line) is deliberately NOT pasted into the image
    prompt. Prose in a prompt makes the model try to render the words, and
    the link between line and picture is already enforced upstream by
    `visual_is_unrelated()` plus the rewrite pass.


    The negative prompt is kept for models/versions that honour it, but Qwen-Image
    adheres to it very weakly -- a test asking for "no portrait" under a negative
    of "photorealistic human, portrait, face" still produced a photorealistic
    face. Constraints that must hold are therefore stated in the POSITIVE prompt
    (POSITIVE_CONSTRAINTS) rather than only negated.

    A bible may also insist for itself. `prompt.apply_style: true` in a bible
    overrides the caller's False, because for some niches the medium IS the
    product: the family niche's whole identity is a scanned 1990s animation
    frame, and with the style left out the model was handed the subject alone
    and duly returned a photograph of it -- the right scene, in the wrong
    medium, every time. Sending the AI's own text alone is right where a house
    style would only add a second opinion, and wrong where the medium is the
    point. Per bible, so both are true at once.
    """
    v = style["visual_identity"]
    allow_faces = _faces_allowed(style)
    if (style.get("prompt") or {}).get("apply_style"):
        apply_style = True

    if manual_override:
        positive = _compose(manual_override, style, apply_style=apply_style,
                            style_first=bool((style.get("look") or {}).get("style_first")))
    else:
        positive = _compose(scene_prompt, style, apply_style=apply_style,
                            style_first=bool((style.get("look") or {}).get("style_first")))

    # The house medium has to be in the prompt whether or not the model wrote
    # it. With apply_style=False the scene text is sent exactly as the AI
    # wrote it, which is deliberate -- but the medium is not another opinion
    # on the subject the way the camera and materials are. Leaving it out means
    # whatever the AI happened to say it is: a niche whose bible says "nothing
    # photorealistic" gets a photorealistic picture whenever a model leaves the
    # word out, which for the weakest model measured 60% of prompts.
    #
    # Only the medium phrase is added, never the tail, so this cannot recreate
    # the "two cameras, averaged" problem the tail caused. A bible opts out with
    # prompt.enforce_medium: false.
    if not apply_style and (style.get("prompt") or {}).get("enforce_medium") is not False:
        medium = _medium_header(style)
        if medium and not _names_medium(scene_prompt, medium):
            logger.info("scene prompt did not name the medium; prepending %r",
                        medium)
            positive = f"{medium} of {positive}"

    # A niche bible may ship a metaphor system (finance does). It is a
    # fallback for a scene that gave us nothing to draw, never an override: it
    # used to be appended to every prompt, so a line about a coin sinking
    # reached the model alongside "visual metaphor: silhouette standing above
    # financial stairs". Two competing subjects is what produced pictures that
    # matched neither the script nor the prompt.
    if _needs_metaphor(scene_prompt):
        metaphor = metaphor_for(scene_text or scene_prompt, style)
        if metaphor and metaphor.lower() not in positive.lower():
            logger.info("scene gave no subject of its own; using the bible's "
                        "metaphor instead")
            positive = f"{positive}, visual metaphor: {metaphor}"

    positive = _strip_text_requests(positive)
    negative = _with_no_text(v.get('negative_prompt_additions', ''))
    if not allow_faces:
        negative = _with_no_faces(negative)
    return positive.strip(), negative.strip()


# Text in a picture is almost always wrong: the caption says it, and a stray
# word burnt into the image is a mistake the model made on its own. Qwen-Image
# will render signage, a book cover, numerals on a dial or a watermark without
# being asked, and the usual "text" on its own does not stop it -- the terms
# have to be the things it would actually draw.
#
# The positive side is stripped too (_strip_text_requests), so nothing is
# asking for lettering. This is the backstop for when it adds one anyway.
_NO_TEXT_TERMS = [
    "text", "letters", "lettering", "words", "typography", "font",
    "signage", "signs", "caption", "captions", "subtitle", "subtitles",
    "label", "labels", "numbered", "numerals", "digits",
    "handwriting", "printed", "engraved text", "watermark", "logo",
]


def _with_no_text(negative: str) -> str:
    """Add the text bans a model needs, without duplicating what is there.

    Applied centrally rather than per bible: four of the six listed only "text",
    and the terms that actually work are the specific ones -- a model drawing a
    shop front is not deterred by being told not to draw text, it is deterred by
    being told not to draw signage, lettering, labels or numerals.
    """
    have = {t.strip().lower() for t in (negative or "").split(",") if t.strip()}
    added = [t for t in _NO_TEXT_TERMS if t not in have]
    if not added:
        return negative or ""
    joined = ", ".join(added)
    return f"{negative.rstrip().rstrip(',')}, {joined}" if negative.strip() else joined


# Faces, same treatment as text: the specific things the model would draw.
# A faceless figure is the house rule everywhere -- surreal bans people
# outright, cartoon and retro allow simplified figures but never a face -- so
# the bans are central rather than per bible.
_NO_FACE_TERMS = [
    "face", "faces", "facial features", "eyes", "portrait", "close-up of a face",
    "headshot", "detailed face", "realistic skin",
]


def _with_no_faces(negative: str) -> str:
    """Add the face bans a model needs, without duplicating what is there."""
    have = {t.strip().lower() for t in (negative or "").split(",") if t.strip()}
    added = [t for t in _NO_FACE_TERMS if t not in have]
    if not added:
        return negative or ""
    joined = ", ".join(added)
    return f"{negative.rstrip().rstrip(',')}, {joined}" if negative.strip() else joined


def _needs_metaphor(scene_prompt: str) -> bool:
    """True only when the scene text has no drawable subject of its own."""
    words = content_words(scene_prompt or "")
    # A real scene names two or three concrete things; anything shorter is a
    # title or a fragment and the metaphor system is the better answer.
    return len(words) < 3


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
# The faceless/no-text bans live in the tails as well as the constraints
# because the tail is exempt from the word budget: constraints can be dropped
# to keep a long scene followable, and a dropped ban is no ban.
DETAIL_TAIL = ("highly detailed, fine-art editorial photograph, unpeopled, "
               "no faces, no text")
# Faces and text are banned in the POSITIVE prompt, not just the negative:
# Qwen-Image runs at cfg 1, where the negative has almost no effect, so a ban
# that lives only in the negative is no ban at all.
SHORT_CONSTRAINTS = (
    "unpeopled scene, no human figure, no human faces, no facial features, "
    "no text, no lettering, no watermark"
)
# Wording matters more than the negative prompt here, and it was found by
# rendering: Qwen-Image runs at cfg 1 in this pipeline, which leaves the
# negative conditioning with almost no influence (two renders, same seed, one
# with the negative and one without, came back visually identical). So the
# style has to be carried by the positive prompt.
#
# "smooth gradients" was the previous wording and it is what produced glossy
# 3D product shots: the model read it as a rendered surface. "flat bold
# colours, black outlines" produces flat fills and thick contours, which is
# the style these bibles ask for.
CARTOON_DETAIL_TAIL = (
    "flat 2D vector illustration, bold flat colours, thick black outlines, "
    "faceless figures with no eyes, no readable text, no letters"
)
CARTOON_CONSTRAINTS = (
    "simplified faceless cartoon figures only, no human faces, "
    "no facial features, no eyes, no photorealistic people, "
    "no realistic skin, no readable text, no letters, no watermark"
)
DEFAULT_CAMERA = "macro close-up, shallow depth of field"
DEFAULT_LIGHTING = "single strong side light, deep shadows"
# Vector bibles ship photographic lighting ("soft cinematic, subtle
# volumetric glow, controlled highlights"), which reads to the model as a
# photograph and came back as a glossy 3D render even with the style stated.
# For flat art the light has to be described as drawn light, not photographed
# light, and the scene keeps whatever specific lighting the AI asked for.
CARTOON_CAMERA = "wide educational composition"
CARTOON_LIGHTING = "flat even lighting"

# Surface finish is a photographic concept. "soft matte surfaces", "brushed
# metal" and "clean vector surfaces" describe how light behaves on a physical
# object, which is why a flat vector bible still came back as a glossy 3D
# render: the model was told about surfaces it cannot draw in flat colour.
# Flat art has fills, not finishes, so these are not passed through.
_PHYSICAL_SURFACE = re.compile(
    r"\b(mat(te)?|brushed|polished|glossy|shiny|rough|smooth|soft|hard|"
    r"wet|dry|granular|textured|metallic|surface|surfaces|finish|"
    r"glass|ceramic|marble|bronze|copper|concrete|plaster|wax|charcoal|"
    r"leather|acrylic|fabric|stone|metal|wood)\b",
    re.I,
)


# Retro animation: a scanned 1990s cel frame. See _style_tails.
#
# Kept short deliberately. The whole prompt is capped, so every word of style
# is a word the scene does not get: the first version of this ran to 88 words
# of style against a 45-word budget and the scene was cut to "A father leaning
# beside his young son at an old". These 33 leave the scene the same room the
# cartoon tail leaves it.
# The medium is in capitals, and that is not a stylistic flourish: it is the
# difference between a photograph and a 1990s animation frame. Measured on the
# same scene, same seed, same model -- lower case gave a soft photographic
# illustration of a father and a child; capitals gave cel-shaded animation with
# a muted palette and print grain. The subject words ("father", "son", "piano")
# pull hard towards a photograph and the tokenizer weighs the shouted ones
# differently. Worth knowing it is a workaround rather than a documented
# feature: it may not survive a model upgrade.
# The wording is the reference graph's own positive prompt, kept as it was found
# to work, because it was: the medium in capitals, and the photographic
# qualities named and refused in capitals alongside it. Stating what the frame
# is NOT next to what it is does more here than a longer description of what
# it is -- "NO PHOTOGRAPH" beside the subject stopped a picture of a father and
# a child rendering as a photograph every time it was tried alone.
#
# Measured with the graph rebuilt to match that reference (AuraFlow shift 3,
# lumina2 CLIP, SD3 latent, 10 steps, res_multistep): with this wording the
# frames come back cel-shaded; with a description of the style alone they come
# back as photographs of the right scene.
RETRO_ANIME_DETAIL_TAIL = (
    # Opened by naming the medium and the era in the first clause, the way the
    # reference does, because a frame's identity is set before its subject is
    # described.
    "A vertical cinematic frame from a lost 1990s Japanese animated film, "
    # drawn as raw hand-drawn 1990s Japanese animation: a retro anime film "
    "still, old cel-animation aesthetic, traditional ink-and-cel artwork, rough "
    "black ink contours, imperfect hand-drawn outlines, slightly scratchy "
    "linework, realistic understated character design, natural human anatomy, "
    "every figure faceless with a blank featureless face, faces turned away "
    "or lost in shadow, never eyes, never readable expressions, authentic old "
    "animation drawing. "
    # Cel shading, named as edges and blocks rather than as a style.
    "Hard-edged traditional cel shading with large irregular blocks of shadow. "
    "Shadows deep navy, charcoal, blue-green and almost black. Highlights "
    "muted cream, dusty beige and burnt orange. Very limited palette, "
    "deliberately restricted colours, no modern glossy anime rendering. "
    # Colour.
    "Faded desaturated blue-grey atmosphere, dirty teal, dark navy, muted "
    "olive green, faded denim blue, warm brown, burnt orange, dusty cream and "
    "small areas of muted skin tone. Low saturation overall, slight warm/cool "
    "separation, blacks deep and heavy, no clean bright whites. "
    # Texture, which is most of what sells a scanned print.
    "Extremely visible coarse analog film grain over the entire image: dense "
    "monochromatic grain, irregular film noise, coarse luminance grain, tiny "
    "black and white speckles, scanned-film texture, old photographic "
    "emulsion, subtle dust, tiny scratches. A strong vintage printed-image "
    "texture like a scanned 1990s frame or a poor VHS transfer: slightly "
    "rough pixels, imperfect colour registration, subtle chromatic noise, "
    "faint halftone, uneven ink density, aged print texture. The grain stays "
    "clearly visible in sky, clothing, skin, walls and shadows; do not smooth "
    "it away. "
    # Light and character.
    "Dim natural ambient light, overcast cool daylight entering the room, "
    "subdued illumination, deep graphic shadows, limited dynamic range, "
    "slightly underexposed, warm reflected light around the figures and "
    "furniture, no dramatic modern cinematic lighting, no HDR. "
    "Slightly low-resolution, soft but heavily textured, imperfect analog "
    "image, muted contrast, dark shadow masses, rough edges, authentic "
    "scanned animation frame, emotionally quiet, intimate, melancholic, "
    "deeply nostalgic. "
    # The prohibitions, in capitals and beside the description rather than in a
    # separate negative: at cfg 1 the negative prompt has almost no effect --
    # measured, the same seed with and without it comes back visually
    # identical -- so what must not appear has to be stated in the positive.
    "NO photorealism, NO 3D, NO CGI, NO modern clean anime, NO glossy anime, "
    "NO readable text, NO letters, NO signage, NO watermark, "
    "NO soft airbrush painting, NO watercolor, NO pastel colours, NO vibrant "
    "colours, NO neon, NO HDR, NO hyper-detailed skin, NO smooth digital "
    "gradients, NO plastic surfaces, NO perfect clean linework, NO "
    "ultra-sharp digital rendering, NO cinematic Hollywood realism, NO "
    "Ghibli-like softness, NO cute anime aesthetic, NO exaggerated anime "
    "eyes, NO chibi, NO contemporary digital anime rendering. "
    "The result must look like an old animated film frame scanned from "
    "physical film, not a modern AI illustration."
)
RETRO_ANIME_CONSTRAINTS = (
    "faceless figures with blank featureless faces, faces turned away or in "
    "shadow, no human faces, no facial features, no eyes, no readable text, "
    "no letters, no signage, no watermark, "
    "no photorealism, no 3d, no modern glossy anime, no hdr"
)
RETRO_ANIME_CAMERA = "wide medium shot, still composition"
RETRO_ANIME_LIGHTING = "dim ambient daylight, deep shadows"


# Ink and watercolour: the love niche's frame, matched to the reference
# frames -- a hand-inked drawing washed with warm pigment on textured paper.
#
# It needs its own category because every other branch of this module assumes
# a faceless figure: `_with_no_faces` appends face bans, and the cartoon
# boilerplate strips "faces", "eyes" and "portraits" out of the scene prompt.
# Here the close-up face IS the frame, so both would delete the subject.
#
# The tail is the test batch's own description, with the density dialled back
# to the setting that was approved ("a little less details" than the first
# batch, more than the clean flat one): restrained hatching, simplified hair
# and background, but full watercolour depth and paper grain.
INK_WASH_DETAIL_TAIL = (
    # This is the wording of the approved reference frame, kept almost
    # verbatim: the first batch that matched it was rendered from exactly
    # these words (hand-drawn ink + loose wash, rich but restrained detail,
    # scratchy penwork, warm sepia, grainy paper, heavy shadow). Rewording it
    # towards "semi-realistic" or "flat print" moved Qwen-Image away from the
    # approved look both times, so the wording stays put.
    "hand-drawn ink illustration with loose watercolour wash, rich but "
    "restrained detail, expressive scratchy penwork, simplified hair with "
    "fewer strands, quiet background, warm burnt-orange and sepia palette, "
    "grainy textured paper, flat matte watercolour skin with fine ink hatching, "
    "matte lips, deep shadow, heavy shadow, cinematic vertical composition. "
    # The face has to be European: the model's default for this medium kept
    # coming back as an East Asian manga face, which is not the reference.
    "The person is Southern European -- olive skin, strong dark brows, full "
    "lips, dark wavy hair -- drawn from life, never East Asian features. "
    # The reference background is plain aged paper, not a scene. Earlier
    # versions left white margins and watercolour splashes around the figure.
    "The background is one even warm tan aged paper tone filling the whole "
    "frame edge to edge -- no scenery, no white margins, no torn edges. "
    # Stated in the positive because this pipeline renders at cfg 1, where the
    # negative branch is skipped; what must not appear has to be refused here.
    "NO photorealistic rendering, NO 3D, NO CGI, NO digital airbrushing, "
    "NO glossy skin, NO neon, NO HDR, NO plastic surfaces, NO readable text, "
    "NO letters, NO watermark, NO signature."
)


INK_WASH_CONSTRAINTS = (
    "hand-drawn ink and watercolour only, faces allowed, no clean vector lines, "
    "no readable text, no letters, no signage, no watermark, no signature, "
    "no photorealism, no 3d, no cgi, no glossy digital finish, no digital airbrushing, no neon, no hdr"
)
INK_WASH_CAMERA = "intimate close-up or medium shot, subject centred"
INK_WASH_LIGHTING = "warm low-key light from a single source, deep shadow"


def _is_retro_anime(style: Dict[str, Any]) -> bool:
    return str(style.get("style_category") or "") == "retro_anime_film"


def _is_ink_wash(style: Dict[str, Any]) -> bool:
    return str(style.get("style_category") or "") == "ink_watercolour"


def _faces_allowed(style: Dict[str, Any]) -> bool:
    """True where a face is the subject rather than a mistake.

    The house rule is a faceless figure, so the bans are the default. A bible
    opts in with `prompt.allow_faces: true`; the ink-and-watercolour medium
    implies it, because close-up faces are what that medium is for.
    """
    if _is_ink_wash(style):
        return True
    return bool((style.get("prompt") or {}).get("allow_faces"))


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

    # Ink and watercolour before retro: its faces are the subject, so it must
    # not inherit the retro tail's "faceless" and "NO watercolor" clauses.
    if _is_ink_wash(style):
        return (
            INK_WASH_DETAIL_TAIL,
            custom or INK_WASH_CONSTRAINTS,
            INK_WASH_CAMERA,
            _bible_term(v.get("lighting"), INK_WASH_LIGHTING),
        )

    # Retro animation: a scanned 1990s cel frame. Its own category, because
    # neither default fits. The surreal default sent "macro close-up, shallow
    # depth of field" to a scene of a father and child at a piano -- a
    # wide, still, fully-figured composition, and depth of field that the
    # negative prompt bans outright.
    if _is_retro_anime(style):
        return (
            RETRO_ANIME_DETAIL_TAIL,
            custom or RETRO_ANIME_CONSTRAINTS,
            RETRO_ANIME_CAMERA,
            _bible_term(v.get("lighting"), RETRO_ANIME_LIGHTING),
        )

    if not is_surreal(style):
        return (
            CARTOON_DETAIL_TAIL,
            custom or CARTOON_CONSTRAINTS,
            CARTOON_CAMERA,
            CARTOON_LIGHTING,
        )
    return (
        DETAIL_TAIL,
        custom or SHORT_CONSTRAINTS,
        DEFAULT_CAMERA,
        _bible_term(v.get("lighting"), DEFAULT_LIGHTING),
    )


# --- contradiction repair ---------------------------------------------------
#
# The style tail used to be appended unconditionally, so a prompt could ask for
# "macro close-up of polished wood and silver" and then, two clauses later, for
# "clean vector illustration, bold contours, cel shading, simplified". A
# diffusion model weights the later tokens, so the house style won and the
# scene's own art direction was lost. The same happened with text: a scene
# asking for a labelled button was followed by "no readable text, no letters".
#
# These two rules reconcile the prompt without changing the style bible: the
# style stays whatever the niche says, it just stops arguing with the scene.

_TACTILE_WORDS = re.compile(
    r"\b(macro|close[- ]?up|photograph\w*|photographic|sculptural|museum|gallery|"
    r"marble|bronze|wood|stone|glass|metal|clay|porcelain|ceramic|copper|steel|"
    r"brass|bone|leather|linen|wool|fabric|texture\w*|material\w*|grain|patina|"
    r"chiaroscuro|raking light|matte|glossy|polished|weathered|aged|cracked|"
    r"fine[- ]art|still life|depth of field|bokeh)\b",
    re.I,
)
_FLAT_WORDS = re.compile(
    r"\b(vector|flat|cartoon|cel[- ]shad\w*|2\.?5d|2d|illustration|illustrated|"
    r"infographic|diagram|chart|clip[- ]art|icon|simplif\w*|digital|"
    r"bold contours?|clean contours?|smooth gradients?|polished cartoon)\b",
    re.I,
)
_TEXT_REQUEST = re.compile(
    r"(?:['\"â€˜â€™â€œâ€][^'\"â€˜â€™â€œâ€]{1,40}['\"â€˜â€™â€œâ€]"
    r"|\b(button|screen|monitor|display|tablet|phone|sign|signage|label|"
    r"banner|headline|title card|price tag|ticker)\b)",
    re.I,
)
_NO_TEXT = re.compile(
    r"\b(no readable text|no text|no letters?|no numbers?|no signage|"
    r"no typography|no watermark)\b,?\s*",
    re.I,
)


def _drop_chunks(text: str, pattern: re.Pattern) -> str:
    """Remove every comma-separated chunk that matches, then tidy separators.

    The tails are lists of instructions ("smooth gradients, soft cel shading,
    bold contours"), so dropping a matched *word* left wreckage like
    "clean  , soft". Dropping the whole chunk removes the instruction.
    """
    if not text:
        return text
    kept = [c.strip() for c in text.split(",")
            if c.strip() and not pattern.search(c)]
    return ", ".join(kept).strip(" ,")


def _reconcile_scene_with_style(scene_text: str, tail: str,
                                constraints: str, style=None) -> tuple:
    """Drop the half of a prompt the other half is arguing with.

    Returns the tail and constraints adjusted for this scene. The style itself
    is untouched: when a scene is explicitly flat, the flat terms stay.
    """
    tactile = bool(_TACTILE_WORDS.search(scene_text))
    flat = bool(_FLAT_WORDS.search(scene_text))
    if tactile and not flat and not _style_is_flat_art(style):
        # The scene is asking for a real, tactile object. Keep the style's
        # palette and subject matter, drop the medium that would flatten it.
        # Both strings carry instructions: the detail tail in one bible, the
        # style's own positive_constraints in another, so both are filtered.
        #
        # Never do this to a bible whose identity IS flat art. The word
        # "material" in a scene text matched _TACTILE_WORDS, so a science
        # scene about electrode material had the vector/illustration/cel-shading
        # clauses removed from its own style tail -- leaving the tail empty and
        # the render with no style at all. The scene was not asking for a
        # photograph; it was naming what it depicts.
        stripped_tail = _drop_chunks(tail, _FLAT_WORDS)
        stripped_cons = _drop_chunks(constraints, _FLAT_WORDS)
        if (stripped_tail, stripped_cons) != (tail.strip(" ,"), constraints.strip(" ,")):
            logger.info(
                "scene is tactile (%s); dropped the flat-art clauses from the style",
                _TACTILE_WORDS.search(scene_text).group(0).lower())
        tail, constraints = stripped_tail, stripped_cons

    if _TEXT_REQUEST.search(scene_text):
        # A scene that asks for a labelled button cannot also be told there is
        # no text. Keep the request; the scene is the more specific intent.
        # The bans live in the constraints and in the tail (the tail is exempt
        # from the word budget, so a dropped constraint is not the only copy),
        # so both sides are cleaned -- otherwise the prompt still argues with
        # itself, just one clause further along.
        cleaned_tail = _drop_chunks(tail, _NO_TEXT)
        cleaned = _drop_chunks(constraints, _NO_TEXT)
        if (cleaned_tail, cleaned) != (tail.strip(" ,"), constraints.strip(" ,")):
            logger.info("scene asks for text; dropped the no-text clauses")
        tail, constraints = cleaned_tail, cleaned
    return tail, constraints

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
# Face and wildlife terms are stripped too: the house rule is faceless
# subjects and no photorealistic animals, and at cfg 1 the negative prompt
# barely registers, so a scene naming them is repaired here instead.
_BOILERPLATE_CARTOON = re.compile(
    r"\b(masterpiece|award[- ]winning|8k|4k|uhd|hd\b|highly detailed|ultra"
    r"[- ]?detailed|intricate details?|trending|viral|artstation|ai[- ]generated"
    r"|generated art|editorial illustration|3d render"
    r"|octane|unreal engine|professional|high[- ]quality|sharp focus|best"
    r"[- ]quality|highly realistic|hyperrealistic|photorealistic|true detail"
    r"|fine[- ]art photography|art photography|photography|photo\b"
    r"|8-bit|ultrawide|wide[- ]shot"
    r"|faces?|facial features|eyes|portraits?|headshots?|detailed faces?"
    r"|realistic skin|real skin|wildlife)\b",
    re.I,
    )

# Ink and watercolour: filler only. Both other variants strip something this
# niche needs -- the cartoon one deletes "faces", "eyes" and "portraits", the
# surreal one deletes its own medium ("illustration", "painting") out of the
# scene text. Here the face is the subject and the medium is the product, so
# only the "8k / masterpiece" noise comes out.
_BOILERPLATE_INK = re.compile(
    r"\b(masterpiece|award[- ]winning|8k|4k|uhd|hd\b|highly detailed|ultra"
    r"[- ]?detailed|intricate details?|trending|viral|artstation|ai[- ]generated"
    r"|generated art|3d render|octane|unreal engine|professional"
    r"|high[- ]quality|sharp focus|best[- ]quality|highly realistic"
    r"|hyperrealistic|photorealistic|true detail|8-bit|ultrawide)\b",
    re.I,
    )


def _boilerplate_for(style: Dict[str, Any]) -> re.Pattern:
    if _is_ink_wash(style):
        return _BOILERPLATE_INK
    return _BOILERPLATE_CARTOON if not is_surreal(style) else _BOILERPLATE


# Cinematic was tried here and reverted: the test generations came back
# photorealistic (a diver helmet indistinguishable from a photograph),
# which is exactly what the faceless/no-photo rule forbids. Science stays
# cartoon; the face/wildlife repair above is what that episode kept.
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


# The house medium, as a phrase to put in front of a prompt.
#
# `visual_identity.style_category` is the machine form
# ("cinematic_educational_vector_cartoon"); underscored and humanised it is
# exactly the phrase that opens the prompts which already come out in-medium.
# `prompt.medium` overrides it for a bible that wants different words.
_MEDIUM_SOURCE_KEYS = ("style_category", "art_style", "visual_style")

# Words that prove the medium is a medium and not a subject: the same style
# words, so a prompt already saying "vector illustration" is left alone rather
# than getting a second medium slapped in front of it.
def _medium_header(style: Dict[str, Any]) -> str:
    override = (style.get("prompt") or {}).get("medium")
    if isinstance(override, str) and override.strip():
        return override.strip()
    # `style_category` sits at the bible's top level, not inside
    # `visual_identity` -- the latter holds the palette, materials and camera,
    # which are exactly the tail that caused the averaging problem. Only the
    # medium is read from here.
    for key in _MEDIUM_SOURCE_KEYS:
        val = style.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().replace("_", " ").replace("-", " ").strip()
    return ""


def _names_medium(scene_prompt: str, medium: str) -> bool:
    """True when the prompt already says what medium it is in.

    Judged on the medium's own distinctive words, so "cinematic educational
    vector cartoon of a heart" counts and "a heart in a dark room" does not.
    Short stopwords like "of" and "a" are ignored, otherwise almost any
    sentence would pass.
    """
    if not scene_prompt or not medium:
        return False
    stop = {"of", "the", "and", "a", "an", "with", "in", "on", "for"}
    words = {w for w in re.findall(r"[a-z]+", medium.lower()) if w not in stop}
    if not words:
        return False
    prompt_words = {w for w in re.findall(r"[a-z]+", scene_prompt.lower())}
    return bool(words & prompt_words)


def _compose(scene_prompt: str, style: Dict[str, Any],
             apply_style: bool = True,
             style_first: bool = False) -> str:
    """Clean the scene's art direction without rewriting it.

    The AI writes the picture; this only removes the noise around it. It must
    not paraphrase: an earlier version split the text on commas, which cut
    "A massive, glowing nebula" in half and promoted the trailing clause, so
    the object the AI had actually chosen never reached the model. Sentences
    are now kept whole, the camera and light are read from them without being
    removed, and the abstract "representing X" tails are demoted rather than
    deleted.

    With `apply_style=False` the cleaning still runs -- the boilerplate strip
    ("8k", "masterpiece") is worth having -- but nothing from the style bible
    is added and nothing is reordered or trimmed for length. What the AI wrote
    is what the model gets.
    """
    v = style.get("visual_identity", {})
    detail_tail, constraints, default_camera, default_lighting = _style_tails(style)
    boilerplate = _boilerplate_for(style)

    if not apply_style:
        # Hand the model the AI's own art direction. Only the "8k / masterpiece"
        # filler comes out, because those are pure noise; the subject, its
        # material, the light, the camera and the framing all stay in the order
        # the AI wrote them.
        text = boilerplate.sub(" ", scene_prompt or "")
        text = re.sub(r"\s{2,}", " ", text).strip(" ,-")
        text = re.sub(r"[.;,]+$", "", text)
        return text or (scene_prompt or "").strip()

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
        # Every clause was filtered as meaningless -- usually a scene that
        # names its medium more than its subject ("a vector illustration of
        # a coin"). The old code returned the raw scene plus the full tail
        # and constraints here: unbudgeted and unreconciled, so a short
        # confused scene produced a 70-word prompt arguing with its own
        # style. Salvage the wording minus the medium fight and let the
        # normal path below budget and reconcile it like any other scene.
        # A hand-written line the filters ate keeps its raw wording over
        # nothing at all.
        salvaged = boilerplate.sub(" ", scene_prompt or "")
        salvaged = re.sub(
            r"\b(clean|modern|polished|premium|simple|vector|cartoon|"
            r"sketch|style|artwork|rendered)\b", " ", salvaged, flags=re.I)
        salvaged = re.sub(r"\s{2,}", " ", salvaged).strip(" ,-")
        salvaged = re.sub(
            r"^(?:an?|the)\s+(?=(?:of|in|with|on|for)\b)",
            "", salvaged, flags=re.I)
        salvaged = re.sub(r"[.;,]+$", "", salvaged)
        # A salvaged fragment list ("of a coin, colors") still costs a clause
        # per comma. Keep the head when it already names the subject and the
        # tail adds almost nothing.
        head, sep, _ = salvaged.partition(",")
        if (sep and head.strip()
                and len(content_words(head)) >= 1
                and len(content_words(salvaged)) - len(content_words(head)) <= 2):
            salvaged = re.sub(r"[.;,]+$", "", head.strip())
        kept = [salvaged or (scene_prompt or "").strip()]

    # Lead with something you can photograph. "representing the distortion of
    # time" is a caption, not a subject: the model has nothing to draw. The
    # earliest sentence that names a concrete object wins, and the abstract
    # ones follow as supporting description.
    concrete = [s for s in kept if not _ABSTRACT_LEAD.match(s)]
    abstract = [s for s in kept if _ABSTRACT_LEAD.match(s)]
    ordered = (concrete or kept) + abstract
    lead = ordered[0]
    # Keep as much of the scene as the clause budget allows, rather than a
    # fixed two sentences. The AI's scene text is the part that decides what
    # the picture shows, and cutting it to two sentences silently deleted
    # "a large red Invest button" from a tablet scene -- the model was told
    # about a tablet and drew one.
    supporting = ordered[1:]
    if not camera:
        # The bible's camera list starts at "wide angle", which throws away the
        # material detail this style depends on. Only honour a camera the scene
        # actually asked for.
        camera = default_camera
    if not lighting:
        # Use the default the style already resolved to, not a fresh read of
        # the bible. A vector bible's lighting list is photographic ("soft
        # cinematic, subtle volumetric glow"), and reading it here put those
        # words back after the flat-art defaults had already excluded them.
        lighting = default_lighting
    if not materials:
        materials = [str(m) for m in v.get("materials", [])[:2]]
    if not is_surreal(style):
        # Drop surface finishes before they reach a flat-art prompt.
        materials = [m for m in materials if not _PHYSICAL_SURFACE.search(m)]

    sentence = f"{lead.rstrip('.')}."
    if supporting:
        sentence += " " + ", ".join(s.rstrip('.') for s in supporting) + "."
    # Reconcile before assembling: the style tail and the constraints have to
    # stop contradicting this scene, not fight it.
    detail_tail, constraints = _reconcile_scene_with_style(
        scene_prompt or "", detail_tail, constraints, style)
    # Only add a camera/light if the AI's own text does not already say it,
    # otherwise every prompt repeats it twice.
    tail = []
    if camera and camera.lower() not in sentence.lower():
        tail.append(camera)
    if lighting and lighting.lower() not in sentence.lower():
        tail.append(lighting)
    if tail:
        sentence += " " + ", ".join(tail)

    return _fit_budget(sentence, materials, detail_tail, constraints,
                       style_first=style_first,
                       word_budget=int((style.get("prompt") or {})
                                       .get("word_budget") or 0),
                       scene_clause_budget=int((style.get("prompt") or {})
                                               .get("scene_clause_budget") or 0))


# A diffusion model follows the first part of a prompt and treats the rest as
# background. This pipeline used to hand it 47-99 words across 13-26
# comma-separated fragments -- the scene's own detail, then a camera, a light,
# a material list, the house style and the constraints -- and the picture came
# out an average of all of them, which reads as a generic image unrelated to
# the line. The budget below keeps the sentence the AI wrote and drops the rest.
PROMPT_WORD_BUDGET = 45
# The budget limits how many separate INSTRUCTIONS the model is given, not how
# many commas appear. A comma inside the style tail or inside one constraint is
# that block's own phrasing, not a new instruction competing with the scene;
# counting them made every prompt exceed the limit, and because the tail is
# exempt the scene's subject got truncated to its first clause instead -- a
# tablet scene arrived as "a sleek matte black tablet" with the red Invest
# button dropped entirely.
PROMPT_CLAUSE_BUDGET = 7
PROMPT_SCENE_CLAUSE_BUDGET = 4


def _fit_budget(sentence: str, materials: List[str], tail: str,
                constraints: str,
                style_first: bool = False,
                word_budget: int = 0,
                scene_clause_budget: int = 0) -> str:
    budget = word_budget or PROMPT_WORD_BUDGET
    scene_limit = scene_clause_budget or PROMPT_SCENE_CLAUSE_BUDGET
    """Add the style detail only while the prompt stays followable.

    The scene's own wording is never rewritten: it arrives as well-formed
    prose and the model needs it verbatim. Anything the pipeline would append
    is dropped instead, in order of how little it costs the picture -- the
    constraints, then the material list -- because by then the scene has
    already said what it is made of and how it is lit.

    The style tail is exempt from the budget. It is not decoration: without it
    the model has no medium at all and returns a photorealistic render of the
    subject, which is exactly the failure the tail exists to prevent. If the
    budget is going to be exceeded, the camera, light and materials give way
    first, and a scene whose own sentence is already too long still keeps the
    style at the cost of those.
    """
    parts = [sentence]
    appended: List[str] = []
    def _assemble(scene_text: str) -> str:
        """Put the sentence, the style and the extras together.

        One place decides the arrangement, because three exits used to
        decide it separately and disagree: the tail ended up in the prompt
        twice and the scene dropped out entirely. The tail goes at one end --
        the head when the bible asks the medium to lead, the foot otherwise
        -- and exactly once.
        """
        scene_text = (scene_text or "").strip(" ,.")
        rest = [p for p in appended if p and p != tail]
        if style_first:
            ordered = ([tail] if tail else []) + ([scene_text] if scene_text else []) + rest
        else:
            ordered = ([scene_text] if scene_text else []) + rest + ([tail] if tail else [])
        return ", ".join(p for p in ordered if p)

    # Where the house style goes in the sentence, and why it is not one answer.
    #
    # Measured on the family niche, same scene, same model: with the tail
    # appended the picture came back a soft photographic illustration of a
    # father and a child; with the medium stated first it came back cel-shaded
    # 1990s animation. A subject like that pulls hard towards a photograph, and
    # at the end of a prompt it wins.
    #
    # The cartoon tail wants the opposite and keeps getting it: appended after
    # the material list it stopped "clean vector surfaces" from turning every
    # science render into a 3D product shot. So it is per-bible, decided by
    # look.style_first, and both arrangements are deliberate.
    #
    # parts starts as the scene, so reversing the loop order is not enough to
    # move the tail in front of it -- the tail has to be put at the head after
    # it has been assembled.
    order = [_shorten_constraints(constraints),
             ", ".join(materials[:2]) + " material" if materials else "",
             tail]
    if not style_first:
        order.reverse()
    for extra in order:
        if not extra:
            continue
        # A tail that lost most of its clauses during reconciliation is a
        # fragment ("clean vector style"), and a fragment is worse than
        # nothing: it reads as a style instruction to the model.
        if extra in (tail, constraints) and extra.count(",") == 0 and len(extra) < 24:
            logger.info("dropped the style tail: nothing usable survived")
            continue
        if extra is tail:
            # Always added, even when it tips the prompt over the budget.
            parts.append(extra)
            appended.append(extra)
            continue
        # parts[0] is the scene, which the scene-over-budget test below reads;
        # when the style leads, the tail is moved to the head after assembly, so
        # test the scene against `sentence` instead of parts[0].
        head = sentence if style_first else parts[0]
        if _scene_over_budget(head, scene_limit) or len((", ".join(parts + [extra])).split()) > budget:
            logger.info("dropped %r to keep the prompt followable",
                        extra[:48])
            continue
        parts.append(extra)

    text = _assemble(sentence)
    if _scene_over_budget(sentence, scene_limit):
        # The scene's own wording is too fragmented. Shorten the scene, then
        # put back what was appended. Rebuilding from `sentence` alone silently
        # discarded the style tail, so a dense scene rendered with no style at
        # all -- the bug this budget was meant to trade against. Judge the
        # scene on its own clause count: the tail is a fixed block, and
        # counting its commas truncated any 3-clause scene to its first clause.
        clauses = re.split(r"(?<=[,.])\s+", sentence)
        kept = clauses[:1]
        for clause in clauses[1:]:
            if _scene_over_budget(", ".join(kept + [clause]), scene_limit):
                break
            kept.append(clause)
        # The scene sentence already ends in a period; joining with ", " would
        # leave "material., comma" behind.
        scene_text = " ".join(kept).rstrip(" ,.")
        text = _assemble(scene_text)
        logger.warning("scene prompt itself is too fragmented, cut to %d words "
                       "(style kept)", len(scene_text.split()))

    if len(text.split()) > budget:
        # The scene's wording alone is longer than the budget. Trim it to fit
        # with the style tail still attached, because the tail is the part
        # that decides the medium and the scene is still the part that decides
        # the subject: neither can be dropped, so the surplus words go first.
        budget_for_scene = budget - len(" ".join(appended).split())
        words = text.split()
        scene_words = len(sentence.split())
        keep_scene = max(8, min(scene_words, budget_for_scene))
        # Trim the SCENE, not the assembled text. Slicing the assembled text
        # counted the tail's words into the allowance and then re-added the
        # tail after, which put the medium in the prompt twice and cut the
        # scene twice as short. _assemble then puts them back in order.
        trimmed = " ".join(sentence.split()[:keep_scene]).rstrip(" ,.")
        text = _assemble(trimmed)
        logger.warning("scene wording trimmed from %d to %d words (style kept)",
                       scene_words, keep_scene)
    return text


def _over_budget(text: str, word_budget: int = 0) -> bool:
    """True when a prompt is too long, or too fragmented, to follow.

    `word_budget` is a parameter rather than a free name: it was left
    referencing `_fit_budget`'s parameter when this was split out, which made
    it a NameError waiting for the first call. Nothing calls it today --
    `_scene_over_budget` covers the live path -- so it is kept correct rather
    than left as a trap.
    """
    return (len(text.split()) > (word_budget or PROMPT_WORD_BUDGET)
            or text.count(",") + 1 > PROMPT_CLAUSE_BUDGET)


def _scene_over_budget(text: str, limit: int = 0) -> bool:
    """True when the scene's OWN wording is too dense to follow.

    Checked against a smaller clause limit than the whole prompt, because the
    scene is the part that must stay readable: the tail is a fixed block the
    model already knows how to weigh, while a scene fragmented into eight
    comma-separated clauses is one where it averages them and draws something
    belonging to none of them.
    """
    return text.count(",") + 1 > (limit or PROMPT_SCENE_CLAUSE_BUDGET)


# A bible's positive_constraints run to 20+ words and eight clauses. Added
# whole, they made every prompt blow the clause budget, and because they were
# tried first they were the ones that survived -- so a prompt could carry eight
# constraints and none of the camera or material detail that describes the
# picture. These are the prohibitions that still earn their place; the rest
# ("uncluttered mobile-first composition", "simplified but recognizable") restate
# the style the tail already carries.
_CONSTRAINT_KEEP = re.compile(
    r"\b(no (?:photorealistic|realistic|readable)|no text|no letters|"
    r"no numbers|no signage|no watermark|uncluttered)\b",
    re.I,
)


def _shorten_constraints(constraints: str, limit: int = 2) -> str:
    """Keep the prohibitions that change the picture, drop the restatements."""
    clauses = [c.strip() for c in (constraints or "").split(",") if c.strip()]
    kept = [c for c in clauses if _CONSTRAINT_KEEP.search(c)]
    if not kept:
        return ""
    return ", ".join(kept[:limit])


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





