"""Progress plumbing: worker writes, repository reads, API shape.

Uses a throwaway database so no real topic or job is touched.

Usage: venv\Scripts\python.exe -u tests\test_job_progress.py
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.db.repository import TopicRepository
from src.db.sqlite_util import connect

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


tmp = Path(tempfile.mkdtemp()) / "progress.db"
repo = TopicRepository(str(tmp))
topic_id = repo.create_topic("science", "progress probe", ["tiktok"])

with connect(str(tmp)) as conn:
    conn.execute(
        "INSERT INTO job_queue (id, job_type, topic_id, payload, status, attempts) "
        "VALUES ('job-1', 'script', ?, '{}', 'active', 1)",
        (topic_id,),
    )
    conn.execute("UPDATE job_queue SET started_at = ? WHERE id = 'job-1'", (time.time() - 12,))

# 1. the columns exist and default sanely
cols = {r[1] for r in connect(str(tmp)).execute("PRAGMA table_info(job_queue)")}
for col in ("progress_done", "progress_total", "progress_step", "progress_note", "progress_at"):
    check(f"column {col} exists", col in cols)

# 2. the worker can publish, the repository can read it back
repo.set_job_progress("job-1", 2, 4, "writing image prompts", "6 scenes, one prompt each")
jobs = repo.get_topic_jobs(topic_id)
row = next(j for j in jobs if j["id"] == "job-1")
check("progress written", row["progress_done"] == 2 and row["progress_total"] == 4)
check("step written", row["progress_step"] == "writing image prompts")
check("note written", row["progress_note"] == "6 scenes, one prompt each")
check("pct computed", row["progress_pct"] == 50, f"{row['progress_pct']}%")
check("running seconds tracked", row["running_sec"] >= 12, f"{row['running_sec']}s")

# 3. the active-job lookup the UI polls
active = repo.get_active_job(topic_id)
check("active job returned", active is not None and active["id"] == "job-1")
check("active carries progress", active["progress_step"] == "writing image prompts")
check("active carries pct", active["progress_pct"] == 50)

# 4. progress is clamped, so a step reporting over 100% cannot break the bar
repo.set_job_progress("job-1", 9, 4, "done", "finished")
row = next(j for j in repo.get_topic_jobs(topic_id) if j["id"] == "job-1")
check("pct clamped to 100", row["progress_pct"] == 100, f"{row['progress_pct']}%")

# 5. no active job for a finished topic
with connect(str(tmp)) as conn:
    conn.execute("UPDATE job_queue SET status = 'completed' WHERE id = 'job-1'")
check("no active job when idle", repo.get_active_job(topic_id) is None)

# 6. a job with no progress reports no percentage rather than dividing by zero
with connect(str(tmp)) as conn:
    conn.execute("UPDATE job_queue SET status = 'active', progress_total = 0 WHERE id = 'job-1'")
row = next(j for j in repo.get_topic_jobs(topic_id) if j["id"] == "job-1")
check("no pct without a total", row["progress_pct"] is None)

import shutil
shutil.rmtree(tmp.parent, ignore_errors=True)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL JOB-PROGRESS CHECKS PASSED")
