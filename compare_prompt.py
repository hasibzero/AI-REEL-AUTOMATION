"""Generate one scene twice: old keyword-soup prompt vs the new composed one.

Usage: venv\Scripts\python.exe compare_prompt.py "<scene visual prompt>" [seed]

Writes output/_prompt_check/old_<label>.png and new_<label>.png so the two can
be opened side by side with the same seed and the same settings.
"""
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.style_bible.loader import build_comfy_prompt, load_style_bible

BASE = "http://127.0.0.1:8188"
WORKFLOW = Path(__file__).parent / "comfyui" / "workflows" / "qwen-image-gen.json"

scene = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 4242
label = (sys.argv[3] if len(sys.argv) > 3 else "scene").replace(" ", "_")[:24]

# What the pipeline used to send: the whole style bible concatenated on top of
# the scene prompt, which is the version that produced generic mush.
v = load_style_bible("science")["visual_identity"]
old_prompt = ", ".join([
    scene, v.get("style_modifiers", ""), v.get("lighting", ""),
    v.get("composition", ""), v.get("camera", ""), ", ".join(v["materials"][:6]),
    v.get("texture_keywords", ""),
])
old_prompt = f"{old_prompt}, {v['materials'] and ''}"  # keep as built
new_prompt, _ = build_comfy_prompt(scene, load_style_bible("science"))

out_dir = Path("output/_prompt_check")
out_dir.mkdir(parents=True, exist_ok=True)

base_wf = json.loads(WORKFLOW.read_text(encoding="utf-8"))


def post(path, payload):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(req, timeout=60))


def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=60))


def run(prompt, name):
    wf = json.loads(json.dumps(base_wf))
    for node in wf.values():
        if node.get("class_type") == "CLIPTextEncode":
            current = node["inputs"].get("text", "").lower()
            if "watermark" in current or "blurry" in current:
                continue
            node["inputs"]["text"] = prompt
        elif node.get("class_type") == "KSampler":
            node["inputs"]["seed"] = seed
            node["inputs"]["steps"] = 14
        elif node.get("class_type") == "SaveImage":
            node["inputs"]["filename_prefix"] = f"_prompt_check/{name}"
    t0 = time.time()
    pid = post("/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})["prompt_id"]
    while True:
        time.sleep(1)
        if pid in get(f"/history/{pid}"):
            break
    print(f"{name}: {time.time() - t0:.1f}s -> output/_prompt_check/{name}_00001_.png")


print(f"scene: {scene}\n")
print(f"OLD ({len(old_prompt.split())} words):\n  {old_prompt[:220]}\n")
print(f"NEW ({len(new_prompt.split())} words):\n  {new_prompt}\n")
run(old_prompt, f"old_{label}")
run(new_prompt, f"new_{label}")
