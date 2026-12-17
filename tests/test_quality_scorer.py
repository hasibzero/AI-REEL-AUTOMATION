"""Quality scorer: heuristic scores, bounds and factory."""
import sys
from types import SimpleNamespace

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.analysis.quality_scorer import QualityScorer, create_quality_scorer
from src.utils.config import settings

scorer = create_quality_scorer(model_dir="H:/AI REEL/models/__missing_quality__")
check("factory returns QualityScorer", isinstance(scorer, QualityScorer))

h_strong = scorer.score_hook("What if the ocean was actually a giant engine?")
h_weak = scorer.score_hook("In this video today we are going to talk about things.")
check("strong hook scores above 0.5", h_strong > 0.5, str(h_strong))
check("weak hook scores below 0.5", h_weak < 0.5, str(h_weak))
check("hook score in range", 0.0 <= h_strong <= 1.0)

narr = ["What if the ocean was a giant engine?",
        "However, the current moves heat across the planet.",
        "Next, that heat drives the weather we see."]
r = scorer.score_retention(narr)
c = scorer.score_clarity(narr)
check("retention in range", 0.0 <= r <= 1.0, str(r))
check("clarity in range", 0.0 <= c <= 1.0, str(c))

empty = SimpleNamespace(scenes=[])
out = scorer.score_script(empty)
check("empty package scores zero", out["hook_strength"] == 0.0 and "no_scenes" in out["issues"])

check("quality gate is off by default", settings.quality_gate_enabled is False)
check("quality_min_hook default is 0.3", settings.quality_min_hook == 0.3)

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
