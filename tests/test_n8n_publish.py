"""The n8n handover: what is sent, what is signed, and what must never fail.

A render that has been written to disk must not be failed by a webhook that is
down, so everything here is built to return rather than raise. That is the
whole design: the pipeline's output does not depend on the poster.

Usage: venv\Scripts\python.exe -u tests\test_n8n_publish.py
"""
import asyncio
import hashlib
import hmac
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


from src.publish import n8n  # noqa: E402


class _Topic:
    id = "abc12345-0000-0000-0000-000000000000"
    topic_text = "How octopuses have three hearts"
    niche = "science"
    platforms = ["facebook_reels"]


# --- the config is read from BOTH places
# The bug this guards: every lookup here used os.environ, and .env is loaded
# into the pydantic settings object rather than the process environment. So a
# correctly configured .env read as absent and the webhook could never fire --
# and the only symptom was describe() saying configured: false.
os.environ["N8N_WEBHOOK_URL"] = "http://127.0.0.1:5678/webhook/reel-ready"
check("a value in the environment is read",
      n8n._cfg("N8N_WEBHOOK_URL") == "http://127.0.0.1:5678/webhook/reel-ready",
      n8n._cfg("N8N_WEBHOOK_URL"))
os.environ.pop("N8N_WEBHOOK_URL", None)
from_settings = n8n._cfg("N8N_WEBHOOK_URL")
from src.utils.config import settings  # noqa: E402
declared = getattr(settings, "n8n_webhook_url", "")
check("a value only in .env is read too (this was the bug)",
      (not declared) or from_settings == declared,
      f"settings={declared!r} resolved={from_settings!r}")
check("the field is declared, or .env cannot reach it at all",
      declared or not os.path.exists(os.path.join(ROOT, ".env"))
      or "N8N_WEBHOOK_URL" not in (ROOT / ".env").read_text(encoding="utf-8"),
      "pydantic drops keys that are not declared fields")

# --- off unless configured, and switchable
os.environ["N8N_ENABLED"] = "false"
os.environ["N8N_WEBHOOK_URL"] = "http://127.0.0.1:5678/webhook/reel-ready"
check("N8N_ENABLED=false is an off switch", not n8n.enabled())

os.environ["N8N_ENABLED"] = "true"
check("a webhook url switches it on", n8n.enabled())

_real_cfg = n8n._cfg


def _blank(name, default=""):
    return "" if name == "N8N_WEBHOOK_URL" else _real_cfg(name, default)


n8n._cfg = _blank
check("no webhook url means disabled", not n8n.enabled())
n8n._cfg = _real_cfg

# --- the payload carries a path, not the video
tmp = Path(tempfile.mkdtemp())
video = tmp / "final_octopus - facebook - abc12345.mp4"
video.write_bytes(b"x" * 1_500_000)
payload = n8n.build_payload(_Topic(), video, "facebook_reels")
check("event name is reel.ready", payload["event"] == "reel.ready")
check("it carries the video path", payload["video_path"] == str(video))
check("it carries the filename", payload["filename"] == video.name)
check("it carries the topic text", "octopus" in payload["topic_text"].lower())
check("it carries the size", payload["size_mb"] == 1.4, str(payload["size_mb"]))
check("it does NOT carry the video bytes",
      "video_bytes" not in payload and len(json.dumps(payload)) < 2000,
      f"{len(json.dumps(payload))} bytes of JSON for a 1.5MB video")

# --- the signature is real and verifiable
sig = n8n._sign("s3cret", "the body")
check("the signature is a sha256 hex digest",
      len(sig) == 64 and all(c in "0123456789abcdef" for c in sig))
check("a different body signs differently", sig != n8n._sign("s3cret", "other"))
check("a different secret signs differently", sig != n8n._sign("other", "the body"))
check("it verifies with the shared secret",
      hmac.compare_digest(sig, hmac.new(b"s3cret", b"the body",
                                        hashlib.sha256).hexdigest()))

# --- a webhook that is down must not raise
os.environ["N8N_WEBHOOK_URL"] = "http://127.0.0.1:9/webhook/reel-ready"
try:
    delivered = asyncio.run(
        n8n.notify_reel_ready(_Topic(), video, "facebook_reels"))
    check("an unreachable webhook returns False rather than raising",
          delivered is False, str(delivered))
except Exception as e:
    check("an unreachable webhook returns False rather than raising", False,
          str(e)[:80])

# --- a missing file is not announced either
os.environ["N8N_WEBHOOK_URL"] = "http://127.0.0.1:5678/webhook/reel-ready"
try:
    delivered = asyncio.run(
        n8n.notify_reel_ready(_Topic(), tmp / "does-not-exist.mp4", "facebook_reels"))
    check("a missing file is not announced", delivered is False, str(delivered))
except Exception as e:
    check("a missing file is not announced", False, str(e)[:80])

# --- what the UI reads
d = n8n.describe()
check("describe reports configured", d["configured"] is True)
check("describe reports the url", "5678" in (d["url"] or ""))
check("describe reports whether it is signed", isinstance(d["signed"], bool))

# --- the API surface
api_src = (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("a status endpoint exists", "/api/publish/n8n\"" in api_src)
check("a result callback exists", "/api/publish/n8n-result" in api_src)
check("a sweep-up endpoint exists", "/api/publish/n8n-pending" in api_src)
check("the callback is authenticated",
      "x-callback-secret" in api_src and "compare_digest" in api_src)
check("a success ticks the reel", "set_uploaded(result.topic_id, True)" in api_src)

# --- the workflow file
# The Facebook calls moved out of n8n and into this project's API. n8n 2.0
# restricts filesystem access, so its Read Binary File node returned an empty
# result with NO error and n8n reported SUCCESS having posted nothing -- a
# silent no-op that looks exactly like a pass. What is left in the workflow is
# what n8n is good at: receive, delegate, report.
wf = json.loads((ROOT / "n8n/facebook-reel-autopost.json").read_text(encoding="utf-8"))
names = [n["name"] for n in wf["nodes"]]
types = [n["type"] for n in wf["nodes"]]
check("the workflow is valid JSON with nodes", bool(names))
check("it receives the reel on a webhook",
      any(t.endswith("webhook") for t in types))
check("it hands the upload to this project's API",
      any("Upload to the page" == n for n in names))
for node in wf["nodes"]:
    if node["name"] == "Upload to the page":
        body = node["parameters"]["jsonBody"]
        check("it sends the video path", "video_path" in body)
        check("it sends the caption", "caption" in body)
        check("it posts to our endpoint",
              "/api/publish/reel" in node["parameters"]["url"])
check("it reports the outcome back", "Report the result" in names)
check("it has an hourly sweep",
      any(t.endswith("scheduleTrigger") for t in types))
check("n8n reads no files itself", "readWriteFile" not in types,
      "the file read is what failed silently")
check("n8n holds no page token", "$env" not in json.dumps(wf),
      "the token travels in the webhook and is read from .env at call time")

# --- and the uploader it delegates to is real
api_src = (ROOT / "web_ui/backend/app/main.py").read_text(encoding="utf-8")
check("the API has the reel upload endpoint", "/api/publish/reel" in api_src)
check("it uses me/ so no page id is interpolated",
      "me/video_reels" in api_src)
check("it posts the caption as the description", '"description"' in api_src)
check("it marks the reel uploaded on success",
      "repo.set_uploaded(req.topic_id, True)" in api_src)
check("it reports Facebook's own message rather than a generic one",
      "Facebook refused the upload" in api_src)

# --- the worker calls it
worker_src = (ROOT / "src/queue/worker.py").read_text(encoding="utf-8")
check("the worker imports the notifier", "from src.publish.n8n import" in worker_src)
# Look at the call site, not the import: the first mention of the name is the
# import line, and a slice from there says nothing about how it is called.
call = worker_src.index("await notify_reel_ready(")
following = worker_src[call:call + 260]
check("the worker notifies n8n after a render", call > 0)
check("the notification cannot fail a render",
      "except Exception" in following and "logger.warning" in following,
      following[:90].replace("\n", " "))
check("it is notified per platform, after the file is written",
      worker_src.index("_publish_for_upload") < call)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL N8N-PUBLISH CHECKS PASSED")