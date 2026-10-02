"""Import the reel workflow into n8n and switch its webhook on.

Matching is by webhook path, not by name. Matching by name created a second
workflow the moment the name changed, and both then claimed /webhook/reel-ready
-- which n8n reports only as "There is a conflict with one of the webhooks",
with no mention of the other workflow. The path is the thing that actually has
to be unique, so that is what identifies it here.

The API key is read from a file outside the project so it stays out of git.

Usage: venv\Scripts\python.exe -u import_n8n_workflow.py
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
KEY_FILE = Path(r"H:\npm-global\.n8n-api-key")
WORKFLOW = ROOT / "n8n" / "facebook-reel-autopost.json"
BASE = "http://127.0.0.1:5678"


def call(path, method="GET", body=None):
    req = urllib.request.Request(f"{BASE}{path}", method=method)
    req.add_header("X-N8N-API-KEY", KEY_FILE.read_text(encoding="utf-8").strip())
    req.add_header("Content-Type", "application/json")
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data, timeout=90) as r:
            return json.loads(r.read() or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"HTTP {e.code} on {method} {path}: {detail}")


def webhook_paths(workflow):
    out = []
    for n in workflow.get("nodes", []):
        if n.get("type", "").endswith("webhook"):
            p = n.get("parameters", {}).get("path")
            if p:
                out.append(p)
    return out


wf = json.loads(WORKFLOW.read_text(encoding="utf-8"))
name = wf["name"]
wanted = set(webhook_paths(wf))

existing = call("/api/v1/workflows?limit=100")["data"]

# Same path, different workflow: retire the other one, or its webhook path can
# never be claimed and the import fails with an unhelpful conflict.
mine = [w for w in existing if w["id"] not in
        {x["id"] for x in existing if set(webhook_paths(x)) & wanted}]
clashes = [w for w in existing
           if w not in mine and set(webhook_paths(w)) & wanted]
for c in clashes:
    print(f"  retiring duplicate that also claims {'/'.join(sorted(wanted))}: "
          f"{c['id']} ({c['name']})")
    call(f"/api/v1/workflows/{c['id']}", "DELETE")

target = next((w for w in mine if set(webhook_paths(w)) == wanted), None)

payload = {"name": name, "nodes": wf["nodes"],
           "connections": wf["connections"],
           "settings": wf.get("settings", {})}

if target:
    print(f"updating {target['id']} ({name})")
    result = call(f"/api/v1/workflows/{target['id']}", "PUT", payload)
else:
    print(f"importing {name}")
    result = call("/api/v1/workflows", "POST", payload)

wid = result["id"]
print(f"  workflow id: {wid}")

# Imported workflows start inactive, which looks exactly like the worker
# calling into the void.
print("  activating...")
call(f"/api/v1/workflows/{wid}/activate", "POST")

check = call(f"/api/v1/workflows/{wid}")
print("  ACTIVE" if check.get("active") else "  WARNING: did not report active")
print(f"\nopen {BASE}/workflow/{wid}")