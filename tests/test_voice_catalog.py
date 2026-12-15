"""The voice catalog and the endpoints built on it.

The picker used to be a hardcoded list of ten names in the frontend while the
installed voice pack holds 54, so most voices could be used from the API and not
chosen from the UI. These checks pin the two things that caused: that the
catalog reports what is really installed, and that a voice nobody documented is
still described rather than hidden.
"""
import sys
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")
sys.path.insert(0, "H:/AI REEL/web_ui/backend")

from src.tts import voices as V

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# --- ids are parsed the way the pack names them: af_ / bm_ / zf_ ...
v = V.describe("af_nicole")
check("language from the id", v.language == "American English", v.language)
check("gender from the id", v.gender == "female", v.gender)
check("label from the name", v.label == "Nicole", v.label)
check("british flag", V.describe("bm_george").is_british is True)
check("british flag off for american", V.describe("af_bella").is_british is False)

# Every language prefix the pack actually uses has to resolve to a real name,
# or the picker shows "Unknown" for a whole language.
for prefix, expected in V.LANGUAGES.items():
    got = V.describe(f"{prefix}m_someone").language
    check(f"prefix {prefix} -> {expected}", got == expected, got)

# An undocumented voice is described, not dropped.
undocumented = V.describe("af_sky")
check("undocumented voice still has a label", bool(undocumented.label), undocumented.label)
check("undocumented voice has no invented character note",
      undocumented.character == "", repr(undocumented.character))

# --- the catalog reports the pack, not a remembered list
V.register_pack_ids(["af_bella", "am_adam", "bf_emma", "bm_lewis"])
check("register_pack_ids records the pack", len(V.voice_ids()) == 4, V.voice_ids())
V.register_pack_ids(["af_bella", "af_bella", "am_adam"])
check("register_pack_ids dedupes", len(V.voice_ids()) == 2, V.voice_ids())

cat = V.catalog(["af_bella", "zm_yunxi", "af_sky"])
ids = [c["id"] for c in cat]
check("catalog includes an id it has no note for", "af_sky" in ids, ids)
check("catalog keeps every extra id", "zm_yunxi" in ids, ids)
check("catalog rows carry the fields the UI reads",
      all({"id", "label", "gender", "language", "character", "pitch_hz",
           "tags", "is_british"} == set(c) for c in cat))
check("catalog is serialisable as json",
      __import__("json").dumps(cat) is not None)

# The defaults are the ones the pipeline already used, and every one of them has
# to be a voice that exists -- a default naming an absent voice silently falls
# back at synthesis time.
check("finance default is fenrir as measured", V.NICHE_DEFAULT_VOICE["personal_finance"] == "am_fenrir")
check("unknown niche falls back", V.niche_default_voice("nope") == V.DEFAULT_VOICE)
# Family, love and life share the calm read, each with its own people. The
# voice is af_nicole's own read shifted down into male range, so it keeps her
# phrasing instead of imitating it with a native male voice.
check("family carries the calm voice", V.niche_default_voice("family") == "nicole_male")
check("life carries the calm voice", V.niche_default_voice("life") == "nicole_male")
check("love carries the calm voice", V.niche_default_voice("love") == "nicole_male")
check("the synthetic voice reads with its base voice",
      V.base_voice("nicole_male") == "af_nicole")
check("a pack voice is its own base",
      V.base_voice("af_bella") == "af_bella")
check("the synthetic voice is described as male",
      V.describe("nicole_male").gender == "male")
check("there are sample sentences to audition", len(V.SAMPLE_SENTENCES) >= 1,
      len(V.SAMPLE_SENTENCES))

# --- the endpoints
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as c:
    r = c.get("/api/voices")
    check("GET /api/voices is 200", r.status_code == 200, r.status_code)
    body = r.json()
    for key in ("voices", "samples", "niche_defaults", "installed", "model_present"):
        check(f"response has {key}", key in body)
    check("response lists voices", len(body["voices"]) > 0, len(body["voices"]))
    offered = {v["id"] for v in body["voices"]}
    check("every niche default is offered",
          all(d in offered for d in body["niche_defaults"].values()),
          "defaults not in the installed pack: "
          f"{[d for d in body['niche_defaults'].values() if d not in offered]}")

    # A sample index outside the catalog is a client error, not a 500.
    bad = c.get("/api/voices/af_bella/sample", params={"sample": 999})
    check("out-of-range sample is 400", bad.status_code == 400, bad.status_code)
    missing = c.get("/api/voices/zz_nobody/sample")
    check("absent voice is 404", missing.status_code == 404, missing.status_code)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL VOICE CATALOG CHECKS PASSED")