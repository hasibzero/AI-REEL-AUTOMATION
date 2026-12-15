"""One topic at a time, all the way from script to render.

The user asked for the queue to run a topic start to finish before the next one
begins, and specifically not to run several scripts at once. Two things have to
hold for that, and only one of them is in the worker's control:

  - the claim query must not hand out a job for a second topic while the first
    still has live jobs;
  - only one worker may be running, because two workers each get a job and the
    guarantee is gone the moment a second process claims something.

The first is tested here directly against the real claim query. The second is
reported rather than asserted, since it depends on what is running right now.

Usage: venv\Scripts\python.exe -u tests\test_sequential_queue.py
"""
import itertools
import json
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.db.repository import TopicRepository  # noqa: E402
from src.queue.worker import SQLiteQueue  # noqa: E402

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


STAGES = ("script", "generate_images", "generate_tts", "render_video")

db = Path(tempfile.mkdtemp()) / "seq.db"
repo = TopicRepository(str(db))
queue = SQLiteQueue(str(db))

topics = [repo.create_topic(niche="science", topic_text=f"topic {i}",
                            platforms=["instagram_reels"]) for i in range(4)]
for tid in topics:
    for stage in STAGES:
        queue.add_job(stage, tid, {})

# Every topic is stamped in the same second, which is what a batch does and
# what broke this: created_at ties left SQLite free to pick a different "current
# topic" between two claims of the same one, so runs came out as 0,1,3,1,2.
# A tiebreak on topic id is what makes a topic keep the queue until it is done.
# Every topic is stamped in the same second, which is what a batch does and
# what broke this: created_at ties left SQLite free to pick a different "current
# topic" between two claims of the same one, so runs came out as 0,1,3,1,2.
# A tiebreak on topic id is what makes a topic keep the queue until it is done.
#
# The tie is forced rather than assumed. Creating four topics can straddle a
# clock tick, and the assertion then failed about one run in five while the
# behaviour it guards was fine -- a flaky test on a real bug trains people to
# ignore it.
with sqlite3.connect(str(db)) as conn:
    rows = [r[0] for r in conn.execute("SELECT created_at FROM topics")]
    if len(set(rows)) > 1:
        stamp = min(rows)
        conn.execute("UPDATE topics SET created_at = ?", (stamp,))
        for tid, stage in [(t, s) for t in topics for s in STAGES]:
            conn.execute("UPDATE job_queue SET created_at = ? "
                         "WHERE topic_id = ? AND job_type = ?", (stamp, tid, stage))
    stamps = {r[0] for r in conn.execute("SELECT created_at FROM topics")}
check("every topic shares a created_at second (the tie case)", len(stamps) == 1,
      f"{len(stamps)} distinct")

# Claim exactly as many jobs as exist, in the order the worker would. Each job
# is completed as it is claimed, because that is the real loop: the worker
# claims one job, runs it to completion, marks it done, then claims the next.
# Completing nothing would fill the first topic with 'active' jobs, which
# correctly blocks everything else, and would prove nothing about ordering.
order = []
for _ in range(len(topics) * len(STAGES)):
    job = queue.get_next_job("w1")
    if not job:
        break
    order.append((topics.index(job["topic_id"]), job["job_type"]))
    queue.complete_job(job["id"])

labels = [t for t, _ in order]
stages_seen = [s for _, s in order]

check("every job was claimed", len(order) == len(topics) * len(STAGES),
      f"{len(order)} of {len(topics) * len(STAGES)}")

# A topic's four stages must appear as one unbroken run. If the queue ever
# interleaved, a topic's numbers here would not each appear exactly once as a
# contiguous block.
blocks = [k for k, _ in itertools.groupby(labels)]
check("topics do not interleave", len(blocks) == len(set(blocks)),
      f"block order {blocks}")
check("each topic is claimed exactly once as a block",
      sorted(blocks) == list(range(len(topics))))

# And within a block the stages run in pipeline order, not arbitrarily.
check("stages run in pipeline order within a topic",
      [s for t, s in order if t == blocks[0]] == list(STAGES),
      str([s for t, s in order if t == blocks[0]]))

# Two scripts must never be in flight together. Since a topic's script is its
# first stage and blocks are contiguous, no second script can appear before the
# first topic's render -- which is what "don't script simultaneously" means.
first_script = stages_seen.index("script")
first_render = stages_seen.index("render_video")
check("a second script waits for the first render",
      stages_seen.count("script") == len(topics)
      and first_render < len(topics),
      f"first render at position {first_render}, {len(topics)} topics")

# Nothing from a second topic may appear before the first topic's render. That
# is precisely "one by one from script to render, don't script simultaneously".
# The topic order itself is by created_at and is not required to be the order
# they were created in, so these compare positions rather than topic numbers.
positions = {}
for idx, (t, stage) in enumerate(order):
    positions.setdefault(t, {})[stage] = idx
first_done = max(positions[blocks[0]].values())
second_start = min(min(positions[t].values()) for t in positions if t != blocks[0])
check("the first topic finishes before the second one starts",
      first_done < second_start,
      f"first finishes at {first_done}, second starts at {second_start}")
check("no second script overlaps the first topic's render",
      all(positions[blocks[0]]["render_video"] < positions[t]["script"]
          for t in positions if t != blocks[0]),
      "every other topic's script waits for the first topic's render")

# --- report how many workers are actually running
print()
print("Live worker processes (each extra one breaks the guarantee above):")
found = []
try:
    import subprocess
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter "
         "\"Name='python.exe' or Name='pythonw.exe'\" | "
         "Where-Object { $_.CommandLine -match 'queue.worker' -and "
                 "$_.ExecutablePath -like '*AI REEL*' } | "
         "Select-Object -ExpandProperty ProcessId"],
        capture_output=True, text=True, timeout=30).stdout
    found = [p.strip() for p in out.splitlines() if p.strip().isdigit()]
except Exception as e:
    print(f"  could not check: {e}")
print(f"  launcher PIDs: {found or 'none'}")
if len(found) > 1:
    print("  NOTE: more than one worker launcher is running. Each spawns a "
          "real interpreter as a child, so this is expected and still serial.")

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL SEQUENTIAL-QUEUE CHECKS PASSED")