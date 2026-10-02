"""Does a topic ever get more than one live script job?

Retrying used to insert a script job unconditionally, so a failing topic
accumulated ten of them -- thirty LLM calls for one topic, which is what
exhausted the rate limit and made the queue look like it was scripting
everything at once.

Usage: venv\Scripts\python.exe -u tests\test_script_job_dedup.py
"""
import os
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web_ui/backend"))

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# The API reads DB_PATH at call time, so pointing it at a scratch database is
# enough to exercise the real function rather than a copy of it.
tmp = Path(tempfile.mkdtemp()) / "queue.db"
os.environ["DB_PATH"] = str(tmp)

from app import main as api  # noqa: E402

topic = str(uuid.uuid4())

# First call queues one.
api.enqueue_script_job(topic, "science", "a topic", ["instagram_reels"])


def script_jobs():
    conn = sqlite3.connect(str(tmp))
    conn.row_factory = sqlite3.Row
    rows = list(conn.execute(
        "SELECT id, status, attempts FROM job_queue WHERE topic_id=? AND job_type='script'",
        (topic,)))
    conn.close()
    return rows


check("the first enqueue creates one job", len(script_jobs()) == 1,
      f"{len(script_jobs())}")

# Nine more, the way a retry loop does it.
for _ in range(9):
    api.enqueue_script_job(topic, "science", "a topic", ["instagram_reels"])

jobs = script_jobs()
check("nine more retries still leave one job", len(jobs) == 1, f"{len(jobs)}")

# An active job must count as live too, or a retry during generation would
# queue a second script run over finished work.
conn = sqlite3.connect(str(tmp))
conn.execute("UPDATE job_queue SET status='active' WHERE topic_id=?", (topic,))
conn.commit()
conn.close()
api.enqueue_script_job(topic, "science", "a topic", ["instagram_reels"])
check("an active job counts as live", len(script_jobs()) == 1, f"{len(script_jobs())}")

# A cancelled job is revived rather than duplicated: cancelling then retrying
# should leave one job, not two.
conn = sqlite3.connect(str(tmp))
conn.execute("UPDATE job_queue SET status='cancelled', cancel_requested=1 WHERE topic_id=?", (topic,))
conn.commit()
conn.close()
api.enqueue_script_job(topic, "science", "a topic", ["instagram_reels"])
jobs = script_jobs()
check("a cancelled job is revived, not duplicated", len(jobs) == 1, f"{len(jobs)}")
check("the revived job is waiting again",
      jobs and jobs[0]["status"] == "waiting", jobs[0]["status"] if jobs else "none")
check("the revived job has attempts reset", jobs and jobs[0]["attempts"] == 0)

# A second topic is unaffected: the guard is per topic, not global.
other = str(uuid.uuid4())
api.enqueue_script_job(other, "science", "another topic", ["instagram_reels"])
conn = sqlite3.connect(str(tmp))
total = conn.execute("SELECT COUNT(*) FROM job_queue WHERE job_type='script'").fetchone()[0]
conn.close()
check("a different topic is queued normally", total == 2, f"{total} jobs for 2 topics")

# The database itself: no topic anywhere with stacked live script jobs.
conn = sqlite3.connect(str(tmp))
conn.row_factory = sqlite3.Row
stacked = list(conn.execute(
    "SELECT topic_id, COUNT(*) n FROM job_queue WHERE job_type='script' "
    "AND status IN ('waiting','active') GROUP BY topic_id HAVING n > 1"))
conn.close()
check("no topic has more than one live script job", not stacked, stacked[:1])

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL SCRIPT-JOB DEDUP CHECKS PASSED")