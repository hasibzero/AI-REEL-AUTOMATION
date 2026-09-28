"""Benchmark ComfyUI generation via its HTTP API.

Usage: bench.py <width> <height> [steps] [label] [seed] [cfg]
Reports wall-clock seconds for a full prompt->history completion.
"""
import json
import sys
import time
import uuid
import urllib.request

BASE = "http://127.0.0.1:8188"
WF = "comfyui/workflows/qwen-image-gen.json"


def post(path, payload):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(req, timeout=60))


def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=60))


def main():
    width = int(sys.argv[1])
    height = int(sys.argv[2])
    steps = int(sys.argv[3]) if len(sys.argv) > 3 else None
    label = sys.argv[4] if len(sys.argv) > 4 else f"{width}x{height}"
    seed = int(sys.argv[5]) if len(sys.argv) > 5 else 12345
    cfg = float(sys.argv[6]) if len(sys.argv) > 6 else None
    sampler = sys.argv[7] if len(sys.argv) > 7 else None
    prefix = f"bench_{label}"

    wf = json.load(open(WF))
    wf["5"]["inputs"]["width"] = width
    wf["5"]["inputs"]["height"] = height
    wf["3"]["inputs"]["seed"] = seed
    if steps:
        wf["3"]["inputs"]["steps"] = steps
    if cfg is not None:
        wf["3"]["inputs"]["cfg"] = cfg
    if sampler:
        wf["3"]["inputs"]["sampler_name"] = sampler
    wf["9"]["inputs"]["filename_prefix"] = prefix
    wf["6"]["inputs"]["text"] = (
        "surreal conceptual fine-art sculpture, cracked marble and bronze, "
        "dramatic chiaroscuro lighting, museum installation, 9:16 vertical"
    )

    print(f"[{label}] {width}x{height} steps={steps or 'default'} "
          f"cfg={cfg if cfg is not None else 'default'} "
          f"sampler={sampler or 'default'} seed={seed} ...", flush=True)
    t0 = time.time()
    res = post("/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})
    pid = res["prompt_id"]

    while True:
        time.sleep(1)
        hist = get(f"/history/{pid}")
        if pid in hist:
            break
        if time.time() - t0 > 1800:
            print("TIMEOUT")
            return

    elapsed = time.time() - t0
    ok = hist[pid].get("status", {}).get("completed", False)
    print(f"[{label}] completed={ok} elapsed={elapsed:.1f}s", flush=True)
    print(f"PATH={prefix}_00001_.png", flush=True)


main()


