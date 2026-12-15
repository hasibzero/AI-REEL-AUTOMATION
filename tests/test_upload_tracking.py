"""Ticking a reel as posted, and the two things that must not happen.

The pipeline renders a file; posting it is done by a person in the platform's
own app. So this tick is the only record that a reel actually went out, which
makes two failures unacceptable: a tick that looks saved but is not, and a
topic marked posted that has no video to post.

Usage: venv\Scripts\python.exe -u tests\test_upload_tracking.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


db = Path(tempfile.mkdtemp()) / "t.db"
from src.db.repository import TopicRepository  # noqa: E402

repo = TopicRepository(str(db))


class _Topic:
    pass


tid = repo.create_topic(niche="science", topic_text="A test reel about octopuses",
                        platforms=["instagram_reels"]) if hasattr(
    repo, "create_topic") else None
if not tid:
    # The repository's create path differs by version; fall back to raw insert
    # so this test checks the tracking behaviour and not the factory.
    import sqlite3
    import uuid
    tid = str(uuid.uuid4())
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO topics (id, niche, topic_text, platforms, status) "
            "VALUES (?,?,?,?,?)",
            (tid, "science", "A test reel about octopuses",
             '["instagram_reels"]', "done"))

# --- the column exists and defaults to unticked
topic = repo.get_topic(tid)
check("uploaded_at defaults to None", topic.uploaded_at is None,
      repr(topic.uploaded_at))
check("an untouched topic is not in the uploaded set",
      tid not in repo.uploaded_topic_ids())

# --- ticking stores the time
check("set_uploaded returns True", repo.set_uploaded(tid, True) is True)
after = repo.get_topic(tid)
check("ticking stores uploaded_at", bool(after.uploaded_at), after.uploaded_at)
check("ticked topic is in the uploaded set", tid in repo.uploaded_topic_ids())

# --- unticking clears it completely
repo.set_uploaded(tid, False)
cleared = repo.get_topic(tid)
check("unticking clears uploaded_at", cleared.uploaded_at is None,
      repr(cleared.uploaded_at))
check("unticked topic leaves the uploaded set",
      tid not in repo.uploaded_topic_ids())

# --- a tick on a row that does not exist reports failure rather than
#     pretending to have saved
check("ticking an unknown topic returns False",
      repo.set_uploaded("no-such-topic", True) is False)
check("unticking an unknown topic returns False",
      repo.set_uploaded("no-such-topic", False) is False)

# --- a second tick does not lose the date, and the field survives a restart
repo.set_uploaded(tid, True)
first = repo.get_topic(tid).uploaded_at
reopened = TopicRepository(str(db))
check("a new repository instance sees the tick",
      reopened.get_topic(tid).uploaded_at == first,
      repr(reopened.get_topic(tid).uploaded_at))
check("uploaded_topic_ids survives a restart",
      tid in reopened.uploaded_topic_ids())

# --- unticking must not leave a timestamp behind: a topic showing as uploaded
#     with no date reads as a bug
reopened.set_uploaded(tid, False)
check("untick leaves no timestamp",
      reopened.get_topic(tid).uploaded_at is None)

# --- the API refuses to tick a reel with no finished video
api = (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("API exposes the tick endpoint",
      '/api/videos/{topic_id}/uploaded' in api)
check("API refuses a reel with no finished video",
      "This reel has no finished video yet" in api)
check("API 404s an unknown topic", 'status_code=404' in api)

# --- the frontend sends the tick and shows it
api_ts = (ROOT / "web_ui/frontend/src/lib/api.ts").read_text(encoding="utf-8")
check("frontend can mark a video uploaded", "markUploaded" in api_ts)
downloads = (ROOT / "web_ui/frontend/src/pages/Downloads.tsx").read_text(encoding="utf-8")
check("Downloads has the tick control", "Mark posted" in downloads)
check("Downloads filters by posted state", "'To upload'" in downloads
      and "'Posted'" in downloads)
check("Downloads shows the upload progress", "posted" in downloads)
check("Downloads reloads the server truth on failure", "load()" in downloads)

# --- the Topics page carries the same tick, beside the other selectors
topics = (ROOT / "web_ui/frontend/src/pages/Topics.tsx").read_text(encoding="utf-8")
check("Topics has the upload selector", "uploadFilter" in topics
      and "Not uploaded" in topics)
check("Topics selector sits with the niche/sort selectors",
      "uploadFilter" in topics and topics.index("setNiche(e.target.value)") <
      topics.index("value={uploadFilter}"))
check("Topics has a tick control", "tickUpload" in topics
      and "as uploaded" in topics)
check("Topics tick goes through the same API",
      "videosApi.markUploaded" in topics)
check("Topics only offers the tick on a finished reel",
      "POSTABLE = new Set(['done'])" in topics and "isUploadable(t) &&" in topics)
# The tick is the leftmost column: it answers "what is still to post", which is
# what this page is read for. It used to sit in the actions cell at the far
# right, beside Retry and Delete, where it was the hardest control to find.
# Order is asserted on the real cell markup, and both operands are checked for
# presence first -- an index() on a missing string raises, and a short-circuit
# inside a compound condition would otherwise make the check vacuous.
for marker, label in (("sr-only", "the tick header"),
                      ("isUploadable(t) && (", "the tick cell"),
                      ("aria-label={`Select ${t.id}`}", "the bulk-select cell")):
    check(f"{label} is present", marker in topics, marker)
check("the tick cell comes before the bulk-select cell",
      "isUploadable(t) && (" in topics
      and "aria-label={`Select ${t.id}`}" in topics
      and topics.index("isUploadable(t) && (")
      < topics.index("aria-label={`Select ${t.id}`}"))
# One tick per view, not one on the page: the phone card and the desktop table
# are separate renderings of the same row and each needs its own. The point
# being asserted is that the tick is never a third control in the actions cell
# beside Retry and Delete.
check("the tick appears once per view, not in the actions cell",
      topics.count("tickUpload(t, !t.uploaded_at)") == 2,
      f"{topics.count('tickUpload(t, !t.uploaded_at)')} occurrences "
      f"(mobile card + desktop table)")
actions = topics.split("justify-end", 1)[-1] if "justify-end" in topics else ""
check("the actions cell has no tick",
      "tickUpload" not in actions,
      "actions cell is Open / Retry / Delete only")
check("Topics reloads the server truth after a tick",
      topics.count("refetch()") >= 2)
check("Topics shows the posted date", "posted {" in topics)
# A reel still rendering has nothing to post, so "not uploaded" must not
# sweep up everything that has not been ticked.
check("the pending filter is not a status filter",
      "isUploadable" in topics and "POSTABLE.has(t.status)" in topics)

types_ts = (ROOT / "web_ui/frontend/src/types.ts").read_text(encoding="utf-8")
check("the Topic type carries uploaded_at", "uploaded_at: string | null" in types_ts)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL UPLOAD-TRACKING CHECKS PASSED")