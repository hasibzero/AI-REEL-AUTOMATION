import yaml
import re
from pathlib import Path
from functools import lru_cache
from typing import Dict, Any, Optional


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
    scene_text: Optional[str] = None
) -> tuple[str, str]:
    """Build ComfyUI positive and negative prompts.
    If manual_override provided, use it as the base and only append style modifiers.

    `scene_text` is the line being spoken over this image. The model reads the
    whole prompt, so stating the sentence's subject up front is what keeps the
    artwork on script: without it the prompt is pure art direction and the
    picture drifts to whatever motif the style bible happens to favour.

    The negative prompt is kept for models/versions that honour it, but Qwen-Image
    adheres to it very weakly -- a test asking for "no portrait" under a negative
    of "photorealistic human, portrait, face" still produced a photorealistic
    face. Constraints that must hold are therefore stated in the POSITIVE prompt
    (POSITIVE_CONSTRAINTS) rather than only negated.
    """
    v = style["visual_identity"]

    if manual_override:
        # User provided manual prompt - use it but add style quality modifiers
        positive = f"{manual_override}, {v.get('style_modifiers', '')}, {v.get('lighting', '')}, {v.get('composition', '')}"
    else:
        # Auto-generated from scene prompt + style
        positive_parts = [
            scene_prompt,
            v.get('style_modifiers', ''),
            v.get('lighting', ''),
            v.get('composition', ''),
            v.get('camera', ''),
            ", ".join(v['materials'][:6]),
            v.get('texture_keywords', ''),
        ]
        positive = ", ".join([p for p in positive_parts if p])

    if scene_text:
        positive = f"Depicting this idea: {scene_text.strip()}. {positive}"

    # Sanitise the scene's own wording only; the constraints must survive intact.
    positive = _strip_text_requests(positive)
    positive = f"{positive}, {POSITIVE_CONSTRAINTS}"
    negative = v.get('negative_prompt_additions', '')
    return positive.strip(), negative.strip()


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