"""The voice catalog: what voices exist, how they are labelled, and defaults.

This is the single place voice identity is decided. The list used to be a
`models/voices.json` that mapped ten ids to themselves, plus a second copy of
the same names hardcoded as `VOICE_OPTIONS` in the frontend. So a voice could
exist without ever appearing in the picker, and a picker label could drift from
the voice that actually played. Both read this now.

The installed voice pack holds 54 voices, not 10, across nine languages, and
the old ten were all American and British English. Everything here is derived
from the id, which the pack names systematically:

    af_nicole   ->  a  American English, f female,  nicole
    bm_george   ->  b  British English,  m male,    george
    zf_xiaoxiao ->  z  Chinese,         f female,  xiaoxiao

so a voice this file has never heard of still gets a real name, gender and
language rather than being hidden. `character` is left empty unless this
project actually measured something about the voice, because an invented
description is worse than none on a page whose whole job is letting someone
hear the difference.
"""
from dataclasses import dataclass, asdict, field
from typing import Dict, List, Optional

# Returned for a niche that is not listed. Kept as af_bella because that is
# what `_voice_for_niche` has always fallen back to.
DEFAULT_VOICE = "af_bella"

# First letter of the id -> the language it reads in.
LANGUAGES: Dict[str, str] = {
    "a": "American English",
    "b": "British English",
    "e": "Spanish",
    "f": "French",
    "h": "Hebrew",
    "i": "Italian",
    "j": "Japanese",
    "p": "Portuguese",
    "z": "Chinese",
}


# Filled in from the loaded voice pack on first use, so the catalog can offer
# every installed voice rather than the ten someone remembered to write down.
PACK_IDS: List[str] = []


@dataclass(frozen=True)
class Voice:
    id: str
    label: str
    gender: str          # female | male | unspecified
    language: str        # American English, Japanese, ...
    character: str = ""
    # Fundamental frequency in Hz, but only where it has been measured in this
    # project. Pitch range is what a listener hears as expression, so it is
    # worth recording; a number nobody took is not.
    pitch_hz: Optional[int] = None
    tags: List[str] = field(default_factory=list)

    @property
    def is_british(self) -> bool:
        return self.language.lower().startswith("british")

    def to_dict(self) -> dict:
        out = asdict(self)
        out["is_british"] = self.is_british
        return out


# Measured on real narration from each niche, pitch range being what a listener
# hears as expression. These are the only two changes that measured better:
#
#   love              af_heart  92Hz -> af_nicole  212Hz   (+130%)
#   personal_finance  am_adam  104Hz -> am_fenrir  117Hz   (+13%)
#
# Everything else is left alone. af_jessica was tried for science on the
# strength of one test sentence and came out 136Hz against af_bella's 138Hz --
# no gain -- so that guess was reverted rather than kept on the strength of the
# first measurement.
#
# af_nicole is the trade to be aware of: by far the most expressive voice here
# and also the slowest, reading the same line in 6.8s where af_heart took 4.7s.
# Caption timing follows the audio (Whisper re-aligns), so a longer read costs
# runtime, not sync.
#
# Any of these can be overridden per topic from the topic page.
NICHE_DEFAULT_VOICE: Dict[str, str] = {
    "love": "af_nicole",              # was af_heart
    "personal_finance": "am_fenrir",  # was am_adam
    "science": "af_bella",
    "health": "am_michael",
    "quotes": "af_nicole",
    "legal_drama": "bm_george",
    # Family, love and ordinary life. The calm one: measured as the most
    # expressive voice in the pack, and a quiet read suits a reel about
    # something that happened to someone rather than a fact to be told.
    "family": "af_nicole",
}

# Notes worth showing on a page where the point is to hear the difference.
# Only what was actually measured or is a plain fact about the id.
CHARACTER_NOTES: Dict[str, str] = {
    "af_bella": "The house default: an even, neutral American read.",
    "af_heart": "The lowest American female here, and noticeably warmer.",
    "af_nicole": "The most expressive, and the slowest -- 6.8s for a line "
                 "Heart reads in 4.7s. Costs runtime, not caption sync.",
    "am_adam": "Low American male. Moved off him for finance, which measured "
               "Fenrir +13% pitch.",
    "am_fenrir": "American male, higher and more driven than Adam. The "
                 "finance default on the strength of that measurement.",
    "am_michael": "Steady American male; the usual explainer read.",
    "bm_george": "Measured and formal, which is why legal drama takes him.",
    "am_santa": "Not for a finance reel.",
}

PITCH_HZ: Dict[str, int] = {
    "af_heart": 92,
    "af_nicole": 212,
    "af_bella": 138,
    "am_adam": 104,
    "am_fenrir": 117,
}

# Read by every voice, so the samples are comparable: the same three lines in
# the same order for all of them, chosen to show range rather than to flatter a
# voice. A short line, a question, and a long one with a clause in it.
SAMPLE_SENTENCES: List[str] = [
    "Some people wait their whole life for the right words.",
    "Did you know that a black hole never actually swallows anything?",
    "Here are three things nobody tells you about getting older, "
    "starting with the one that surprised me most.",
]


def voice_ids() -> List[str]:
    """Ids of every voice the pack reported, or the niche defaults if none yet."""
    if PACK_IDS:
        return list(PACK_IDS)
    out, seen = [], set()
    for vid in NICHE_DEFAULT_VOICE.values():
        if vid not in seen:
            seen.add(vid)
            out.append(vid)
    return out


def register_pack_ids(ids: Optional[List[str]]) -> None:
    """Record the ids the voice pack reports, keeping the catalog in step."""
    global PACK_IDS
    if not ids:
        return
    seen, out = set(), []
    for vid in ids:
        if vid and vid not in seen:
            seen.add(vid)
            out.append(vid)
    PACK_IDS = out


def _parse(voice_id: str) -> tuple:
    """(language, gender, pretty name) from an id like 'bm_george'."""
    raw = (voice_id or "").strip()
    head, _, tail = raw.partition("_")
    name = (tail or head).replace("-", " ").strip()
    label = name.title() if name else raw
    lang = LANGUAGES.get(head[:1].lower(), "Unknown")
    gender = ("female" if head[1:2].lower() == "f"
              else "male" if head[1:2].lower() == "m" else "unspecified")
    return lang, gender, label


def describe(voice_id: str) -> Voice:
    """A Voice for any id, whether or not it has a note written for it."""
    lang, gender, label = _parse(voice_id)
    return Voice(
        id=voice_id,
        label=label,
        gender=gender,
        language=lang,
        character=CHARACTER_NOTES.get(voice_id, ""),
        pitch_hz=PITCH_HZ.get(voice_id),
    )


def get_voice(voice_id: str) -> Optional[Voice]:
    return describe(voice_id) if voice_id else None


def niche_default_voice(niche: str) -> str:
    return NICHE_DEFAULT_VOICE.get(niche, DEFAULT_VOICE)


def catalog(extra_ids: Optional[List[str]] = None) -> List[dict]:
    """Every voice as a plain dict, pack ids first, then any extras.

    `extra_ids` is what the loaded voice pack reports, so the picker offers
    every voice that can actually be synthesized with. A voice you can use from
    the API but not choose in the UI is worse than an undocumented one.
    """
    ids: List[str] = []
    seen = set()
    for vid in (extra_ids or PACK_IDS or []):
        if vid and vid not in seen:
            seen.add(vid)
            ids.append(vid)
    for vid in NICHE_DEFAULT_VOICE.values():
        if vid not in seen:
            seen.add(vid)
            ids.append(vid)
    return [describe(vid).to_dict() for vid in ids]
