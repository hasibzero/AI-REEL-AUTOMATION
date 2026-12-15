"""Never make the same reel twice.

Nothing checked. Every path that creates a topic -- the form, mined ideas,
adopting a suggestion, the daily schedule -- went straight to an insert, and
idea mining asks the model for more until it fills the batch, so it will
happily return something already in the queue.

Usage: venv\Scripts\python.exe -u tests\test_no_duplicate_topics.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web_ui/backend"))

from src.db.repository import (  # noqa: E402
    NEAR_DUPLICATE, TopicRepository, _same_topic, _topic_key,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def fresh():
    return TopicRepository(str(Path(tempfile.mkdtemp()) / "t.db"))


# --- the comparison is on words, not on the string
check("case and punctuation do not matter",
      _topic_key("Why does the ocean hold so much oxygen?")
      == _topic_key("why does the ocean hold so much oxygen"))
check("filler words do not matter",
      _topic_key("The bee can see ultraviolet light")
      == _topic_key("A bee can see ultraviolet light"))
check("different sentences keep different keys",
      _topic_key("bees see ultraviolet light")
      != _topic_key("octopuses have three hearts"))
check("an empty topic has no key", _topic_key("") == "")

# --- and it holds on every creation path
repo = fresh()
first = repo.create_topic("science", "Why do octopuses have three hearts?",
                          ["instagram_reels"])
again = repo.create_topic("science", "why do octopuses have three hearts",
                          ["tiktok"])
check("a resubmitted idea returns the same topic", first == again, f"{first[:8]}")

repo = fresh()
a = repo.create_topic("science", "A bee can see ultraviolet light", ["tiktok"])
repo.update_topic_status(a, "done")
b = repo.create_topic("science", "A bee can see ultraviolet light!", ["tiktok"])
check("a finished reel is not made again", a == b)

repo = fresh()
c = repo.create_topic("science", "A bee can see ultraviolet light", ["tiktok"])
repo.update_topic_status(c, "deleted")
d = repo.create_topic("science", "A bee can see ultraviolet light", ["tiktok"])
check("a deleted one can be made again", c != d,
      "deleting should free the words up")

repo = fresh()
e = repo.create_topic("science", "A bee can see ultraviolet light", ["tiktok"])
f = repo.create_topic("love", "A bee can see ultraviolet light", ["tiktok"])
check("the same words in another niche is still a duplicate", e == f)

repo = fresh()
g = repo.create_topic("science", "A bee can see ultraviolet light", ["tiktok"])
h = repo.create_topic("science", "A bee can see ultraviolet light and also bees",
                      ["tiktok"])
check("a longer topic sharing the same subject is not duplicated", g == h)

# --- the lookup the creation paths use to tell made from already-there
repo = fresh()
i = repo.create_topic("science", "Why do octopuses have three hearts?", ["tiktok"])
check("find_existing_topic finds it",
      repo.find_existing_topic("science", "why do octopuses have three hearts") == i)
check("find_existing_topic returns None for a new idea",
      repo.find_existing_topic("science", "How do otters float") is None)
check("find_existing_topic catches a different niche",
      repo.find_existing_topic("love", "Why do octopuses have three hearts?") == i)

# --- paraphrase, which a model searching the web will produce: the same fact
# asked for twice with different wording.
# The threshold is calibrated against the live queue: one pair there sits at 0.91
# shared words and nothing else is above 0.51, so 0.70 is in an empty band.
# Anything lower starts refusing real topics, and a blocked idea is worse than a
# repeated one: one costs nothing, the other silently loses a reel.
check("a paraphrase is the same topic",
      _same_topic("One gram of DNA stores enough information to build an "
                  "entire human being",
                  "One gram of DNA stores enough information to build an "
                  "entire human being exactly"))
check("two different topics are not a paraphrase",
      not _same_topic("What happens when you freeze a flame",
                      "What happens when you freeze a tornado in a bottle"))
check("a short topic is never judged on two shared words",
      not _same_topic("a bee", "a beetle"),
      "too little text to judge overlap by")
check("the threshold sits between the observed pair and the closest real pair",
      NEAR_DUPLICATE > 0.51 and NEAR_DUPLICATE < 0.91,
      f"{NEAR_DUPLICATE} between 0.51 and 0.91")

# Suggestions are filtered before they are inserted, not only when they are
# queued, so duplicates never appear in the Ideas list.
repo = fresh()
report = repo.add_suggestions("science", [
    "Octopuses have three hearts, and two stop when they swim",
    "Octopuses have three hearts, and two stop when they swim",
    "Bees can see ultraviolet light",
])
check("duplicate ideas are rejected before listing",
      report["added"] == 2 and len(report["duplicates"]) == 1,
      str(report))

# --- and a new topic really is pending, so the queue paths can tell
repo = fresh()
j = repo.create_topic("science", "A completely fresh idea about river deltas", ["tiktok"])
check("a genuinely new topic starts pending",
      repo.get_topic(j).status == "pending")

# --- the mining and schedule paths must not re-queue work already done
api = (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("the mined batch skips a topic that is not pending",
      api.count('status not in ("pending",)') >= 2,
      f"{api.count(chr(34).join(['status not in (', 'pending,', ')', '']))} site(s)")
check("the batch reports how many were skipped", "duplicates_skipped" in api)
check("normal topic creation blocks an existing reel",
      "This topic already has a queued or completed reel" in api)
check("one-call generation blocks a duplicate hook",
      "This generated topic already has a queued or completed reel" in api)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL DUPLICATE-TOPIC CHECKS PASSED")