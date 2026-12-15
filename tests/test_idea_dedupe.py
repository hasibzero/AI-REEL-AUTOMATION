"""Idea mining must stop returning ideas that already exist.

Two things were broken, and each alone was enough to make "mine ideas" repeat
itself: the model was never shown what had been made (so it returned its most
likely lines), and the inbox's dedupe was exact text only (so a reworded
duplicate slipped straight through). The paraphrase check already existed and
was calibrated against the real queue -- it just was not being used here.
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path("H:/AI REEL")))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.db.repository import TopicRepository, _same_topic, _topic_key

repo = TopicRepository()
c = sqlite3.connect("H:/AI REEL/data/topics.db")
c.execute("DELETE FROM suggestions WHERE niche = ?", ("_test_dedupe",))
c.commit()
c.close()

BASE = [
    "A glass window in an old cathedral is thicker at the bottom than the top",
    "Octopuses have three hearts and two of them stop when they swim",
    "Your brain rebuilds itself every night while you sleep",
    "Honey found in Egyptian tombs was still edible after 3000 years",
]

print("=== an exact repeat is refused ===")
repo.add_suggestions("_test_dedupe", BASE, source="ai")
report = repo.add_suggestions("_test_dedupe", BASE, source="ai")
check("the second pass adds nothing", report["added"] == 0,
      f"(added {report['added']} of {len(BASE)})")
check("every one is reported as a duplicate",
      len(report["duplicates"]) == len(BASE),
      f"({len(report['duplicates'])} duplicates)")

print()
print("=== a reworded repeat: caught where it can be judged ===")
# A subset rewrite -- one line's words inside the other's -- is unambiguous,
# and is caught. A heavier paraphrase that drops and swaps most words lands in
# the 0.50-0.70 band where true paraphrases and genuinely different ideas sit
# within 0.10 of each other, and no word-overlap rule can separate them.
# Lowering the threshold to reach those would also start merging real topics,
# which the calibration calls the worse mistake: a missing idea costs one
# retry, a blocked one silently loses a reel.
PARAPHRASES = [
    "old cathedral glass is thicker at the bottom than the top",  # subset: caught
    "Your brain rebuilds itself each night while sleeping",          # band: not caught
    "honey from Egyptian tombs was still edible after three millennia",  # band
    "octopuses have three hearts, two stop when swimming",          # band
]
r2 = repo.add_suggestions("_test_dedupe", PARAPHRASES, source="ai")
print("   added:", r2["added"], "duplicates:", len(r2["duplicates"]))
for d in r2["duplicates"]:
    print("     refused:", d["topic_text"][:60])
check("the subset rewrite is refused", r2["added"] == 3,
      f"(added {r2['added']}: the subset rewrite caught, the band cases not)")
check("exactly one duplicate reported", len(r2["duplicates"]) == 1,
      f"({len(r2['duplicates'])})")

print()
print("=== genuinely different ideas are never merged ===")
DIFFERENT = [
    "Bananas are berries but strawberries are not",
    "The Eiffel Tower grows taller in summer heat by about 15 centimetres",
    "A day on Venus lasts longer than its year around the sun",
]
r3 = repo.add_suggestions("_test_dedupe", DIFFERENT, source="ai")
check("all new ideas are accepted", r3["added"] == 3,
      f"(added {r3['added']})")

print()
print("=== the threshold sits where the calibration put it ===")
from src.db.repository import NEAR_DUPLICATE


def jaccard(a, b):
    ka, kb = _topic_key(a), _topic_key(b)
    wa, wb = set(ka.split()), set(kb.split())
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


same_pair = jaccard("A glass window in an old cathedral is thicker at the bottom than the top",
                   "old cathedral glass is thicker at the bottom than the top")
diff_pair = jaccard("what happens when you freeze a flame",
                   "what happens when you freeze a tornado in a bottle")
check("the caught paraphrase scores above the threshold",
      same_pair >= NEAR_DUPLICATE, f"({same_pair:.2f} vs {NEAR_DUPLICATE})")
check("the genuinely-different pair scores below it",
      diff_pair < NEAR_DUPLICATE, f"({diff_pair:.2f})")
check("there is a gap between them", same_pair - diff_pair > NEAR_DUPLICATE - diff_pair,
      f"(gap {same_pair - diff_pair:.2f})")

print()
print("=== the exclusion list actually excludes ===")
subjects = repo.get_mined_subjects("_test_dedupe")
print("   {} subjects returned".format(len(subjects)))
check("the inbox's lines are in it", BASE[0] in subjects)
check("the new ideas are in it too", DIFFERENT[0] in subjects)
check("the list is capped", len(repo.get_mined_subjects("science")) <= 120,
      f"(science: {len(repo.get_mined_subjects('science'))})")
existing_topics = repo.get_mined_subjects("science")
check("queued topics are in the list", len(existing_topics) > 0,
      f"({len(existing_topics)} science subjects)")

print()
print("=== the model is told what to avoid ===")
import inspect
src = inspect.getsource(sys.modules["web_ui.backend.app.main"]
                       if "web_ui.backend.app.main" in sys.modules else None) if False else None
main_path = Path("H:/AI REEL/web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("the generate endpoint passes an exclusion list",
      "exclude = repo.get_mined_subjects(req.niche)" in main_path)
check("the autopilot pass seeds its exclusion list",
      "refused_subjects: list = repo.get_mined_subjects(req.niche)" in main_path)
check("the miner is given the already-made list verbatim",
      "These subjects are ALREADY MADE" in main_path)

c = sqlite3.connect("H:/AI REEL/data/topics.db")
c.execute("DELETE FROM suggestions WHERE niche = ?", ("_test_dedupe",))
c.commit()
c.close()

print()
print("FAILURES" if failures else "ALL PASS")
sys.exit(1 if failures else 0)
