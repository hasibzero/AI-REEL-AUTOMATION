"""Benchmark ComfyUI generation at a given resolution via its HTTP API.

Usage: bench.py <width> <height> [label]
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
    label = sys.argv[3] if len(sys.argv) > 3 else f"{width}x{height}"

    wf = json.load(open(WF))
    # node 5 = EmptySD3LatentImage, node 3 = KSampler
    wf["5"]["inputs"]["width"] = width
    wf["5"]["inputs"]["height"] = height
    wf["3"]["inputs"]["seed"] = 12345
    wf["6"]["inputs"]["text"] = (
        "surreal conceptual fine-art sculpture, cracked marble and bronze, "
        "dramatic chiaroscuro lighting, museum installation, 9:16 vertical"
    )

    print(f"[{label}] submitting {width}x{height} ...")
    t0 = time.time()
    res = post("/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})
    pid = res["prompt_id"]

    while True:
        time.sleep(1)
        hist = get(f"/history/{pid}")
        if pid in hist:
            break
        if time.time() - t0 > 900:
            print("TIMEOUT")
            return

    elapsed = time.time() - t0
    status = hist[pid].get("status", {})
    ok = status.get("completed", False)
    print(f"[{label}] completed={ok} elapsed={elapsed:.1f}s "
          f"({width * height / 1e6:.2f} MP)")


main()
