"""Ad-hoc read-only status of topics, jobs and rendered output.

Usage: venv\Scripts\python.exe status.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.db.sqlite_util import connect

conn = connect("data/topics.db")
print("topics by status:")
for row in conn.execute("SELECT status, COUNT(*) c FROM topics GROUP BY status ORDER BY c DESC"):
    print(f"   {row['status']:14} {row['c']}")

print("\njobs by status/type:")
for row in conn.execute(
    "SELECT status, job_type, COUNT(*) c FROM job_queue GROUP BY status, job_type ORDER BY status, job_type"
):
    print(f"   {row['status']:10} {row['job_type']:18} {row['c']}")

done = conn.execute("SELECT COUNT(*) c FROM topics WHERE status = 'done'").fetchone()["c"]
print(f"\ntopics with a finished render: {done}")

print("\nrendered videos on disk:")
for path in sorted(Path("output").glob("*/final_*.mp4")):
    print(f"   {path.parent.name[:8]}  {path.name:28} {path.stat().st_size / 1e6:5.1f} MB")

active = conn.execute(
    "SELECT id, job_type, started_at FROM job_queue WHERE status = 'active'"
).fetchall()
print(f"\nactive jobs: {len(active)}")
for row in active:
    print(f"   {row['id'][:8]} {row['job_type']}")
conn.close()
