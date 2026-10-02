"""Import the reel workflow into n8n and switch its webhook on.

Importing through the API rather than by hand means the workflow in the repo
and the one running cannot drift, and re-importing after a change is the same
command. The API key is read from a file outside the project so it is not a
secret in git.

Usage: venv\Scripts\python.exe -u import_n8n_workflow.py
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent  # the script sits at the project root
KEY_FILE = Path(r"H:\npm-global\.n8n-api-key")
WORKFLOW = ROOT / "n8n" / "facebook-reel-autopost.json"
BASE = "http://127.0.0.1:5678"


def call(path, method="GET", body=None):
    req = urllib.request.Request(f"{BASE}{path}", method=method)
    req.add_header("X-N8N-API-KEY", KEY_FILE.read_text(encoding="utf-8").strip())
    req.add_header("Content-Type", "application/json")
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data, timeout=60) as r:
            return json.loads(r.read() or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"HTTP {e.code} on {method} {path}: {detail}")


wf = json.loads(WORKFLOW.read_text(encoding="utf-8"))
name = wf["name"]

# Replace rather than duplicate: importing the same file twice would leave two
# webhooks on the same path and only one of them would ever fire.
existing = call("/api/v1/workflows?limit=100")["data"]
mine = [w for w in existing if w["name"] == name]

if mine:
    old = mine[0]
    print(f"updating existing workflow {old['id']} ({name})")
    result = call(f"/api/v1/workflows/{old['id']}", "PUT",
                  {"name": name, "nodes": wf["nodes"],
                   "connections": wf["connections"], "settings": wf.get("settings", {})})
else:
    print(f"importing {name}")
    result = call("/api/v1/workflows", "POST",
                  {"name": name, "nodes": wf["nodes"],
                   "connections": wf["connections"],
                   "settings": wf.get("settings", {})})

wid = result["id"]
print(f"  workflow id: {wid}")

# The webhook only receives when the workflow is active. Imported workflows
# start inactive, which looks exactly like the worker calling into the void.
print("  activating...")
call(f"/api/v1/workflows/{wid}/activate", "POST")

active = [w for w in call("/api/v1/workflows?limit=100")["data"] if w["id"] == wid]
if active and active[0].get("active"):
    print("  ACTIVE")
else:
    print("  WARNING: did not report active -- check it in the n8n UI")

print(f"\nopen {BASE}/workflow/{wid} to see it")