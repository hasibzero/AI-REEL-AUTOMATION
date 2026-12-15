"""Staging scene images into the flat artwork folder.

Checks the three things that matter for a folder meant to be browsed: the files
are there, they are links rather than copies so it costs no disk, and two
different topics producing the same ComfyUI filename do not overwrite each
other.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")
from src.utils.config import settings
from src.queue.worker import PipelineWorker

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


FLAT = Path(settings.image_upload_dir)
# Start from empty so a stale file cannot be mistaken for one this run wrote.
if FLAT.exists():
    for f in FLAT.iterdir():
        if f.is_file():
            f.unlink()
FLAT.mkdir(parents=True, exist_ok=True)

worker = PipelineWorker.__new__(PipelineWorker)  # staging needs no repo, comfy or queue

# Two real scene images from different topics, which is the normal case.
real = sorted(Path("H:/AI REEL/output").glob("love/*/images/*.png"))[:2]
check("found real images to stage", len(real) >= 2, f"{len(real)}")

T1 = "2b3ba0ee-bcbd-453d-9cb8-399e7b49e32c"
T2 = "82562406-d5a8-4868-bc78-762dcdc5463f"
worker._stage_image(real[0], T1)
worker._stage_image(real[1], T2)

staged = sorted(p for p in FLAT.iterdir() if p.is_file())
check("both images staged", len(staged) == 2, [p.name for p in staged])
check("staged under the topic id",
      all(p.name.startswith(("2b3ba0ee", "82562406")) for p in staged),
      [p.name for p in staged])
check("original filename is kept after the prefix",
      all(real[0].name in p.name for p in staged if p.name.startswith("2b3ba0ee")))

# Hard link, not copy: same inode means the bytes are stored once.
linked = [p for p in staged if os.stat(p).st_ino == os.stat(real[0]).st_ino
          or os.stat(p).st_ino == os.stat(real[1]).st_ino]
check("staged as a hard link, so it costs no extra disk", len(linked) == 2,
      f"{len(linked)}/2 share an inode with the original")

# The collision case: two topics, byte-identical filename. Two fresh topic ids,
# so both names are genuinely new -- staging a third time under an id already
# staged would replace its own file and undercount.
collide_src = real[0]
name = collide_src.name
same_name_dir = Path("C:/Users/hasib/AppData/Local/Temp/kilo/collide")
same_name_dir.mkdir(parents=True, exist_ok=True)
other = same_name_dir / name
other.write_bytes(collide_src.read_bytes())
before = len(list(FLAT.iterdir()))
worker._stage_image(other, "deadbeef-0000-0000-0000-000000000000")
worker._stage_image(other, "cafebabe-0000-0000-0000-000000000000")
after = sorted(p for p in FLAT.iterdir() if p.is_file())
check("two topics with the same ComfyUI filename do not collide",
      len(after) == before + 2, f"{before} -> {len(after)}")
names = {p.name for p in after}
check("both copies of the colliding name are present",
      f"deadbeef_{name}" in names and f"cafebabe_{name}" in names,
      sorted(n for n in names if n.endswith(name)))

# Re-staging the same image replaces rather than duplicating.
n = len(list(FLAT.iterdir()))
worker._stage_image(real[0], T1)
check("re-staging replaces instead of duplicating",
      len(list(FLAT.iterdir())) == n, f"{n} -> {len(list(FLAT.iterdir()))}")

# A missing source is not a crash.
check("missing source returns None, does not raise",
      worker._stage_image(FLAT / "does_not_exist.png", T1) is None)

print()
print("staged now:", len(list(FLAT.iterdir())), "files in", FLAT)
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL IMAGE STAGING CHECKS PASSED")
