"""Reclaim job_queue rows left in 'active' by dead workers.

No lease/heartbeat exists, so any worker killed mid-job strands its rows in
'active' forever. get_next_job() only selects status='waiting', so stranded
rows never progress and their topic can never reach 'done'.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.sqlite_util import connect

conn = connect("data/topics.db")
cur = conn.cursor()

rows = cur.execute(
    "SELECT id, job_type, topic_id, attempts FROM job_queue WHERE status = 'active'"
).fetchall()

for r in rows:
    print(dict(r))

if rows:
    cur.execute(
        "UPDATE job_queue SET status = 'waiting', started_at = NULL WHERE status = 'active'"
    )
    conn.commit()
    print(f"\nrequeued {len(rows)} stranded job(s) -> waiting")
else:
    print("\nnothing stranded")

print("\n--- after ---")
for r in cur.execute(
    "SELECT status, job_type, COUNT(*) AS n FROM job_queue GROUP BY status, job_type"
):
    print(dict(r))

conn.close()
