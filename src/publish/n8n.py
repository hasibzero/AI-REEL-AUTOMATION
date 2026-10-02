"""Hand a finished reel to n8n, which does the posting.

Why this exists
---------------
The pipeline renders a file; putting it on a social account is a decision with
credentials, retries and rate limits attached. That is exactly what n8n is
for, and doing it here instead would mean every provider's failure mode,
token refresh and backoff living in the render worker -- where a post that
fails at 2am must not be able to stop a video rendering.

So the split is: this module tells n8n a reel is ready and waits for nothing.
The workflow holds the page token, decides the caption, retries, and reports
back. If n8n is down the reel is still rendered and still in
ready-to-upload; the notification is the only thing lost, which is why a
failure here is logged and never raised.

What is sent
------------
The video path and a little context. Not the video: n8n runs on the same
machine and reads the file itself. Sending 40MB over a local webhook to save
the recipient a file read would be slower and would make one HTTP call decide
whether an upload succeeds.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)

# Long enough for n8n to accept and acknowledge on a busy machine, short
# enough that a render is not held up behind it. The call runs in a thread so
# it never blocks the worker's event loop.
_TIMEOUT_S = 10.0


def _cfg(name: str, default: str = "") -> str:
    """Read a setting the way the rest of the project does.

    Not os.getenv on its own. The .env file is loaded into the pydantic
    settings object and never into the process environment, so a plain
    os.environ lookup returned None forever and the webhook could not fire no
    matter what .env said. Anything already in the environment still wins,
    which is what the launcher and PM2 rely on.
    """
    from src.utils.config import settings

    value = os.environ.get(name)
    if not value:
        # pydantic lower-cases field names, so N8N_WEBHOOK_URL is n8n_webhook_url.
        value = getattr(settings, name.lower(), "")
    return str(value or default).strip()


def _webhook_url() -> str:
    return _cfg("N8N_WEBHOOK_URL")


def _disabled() -> bool:
    return _cfg("N8N_ENABLED", "true").lower() in ("0", "false", "no", "off")


def _sign(secret: str, body: str) -> str:
    """HMAC-SHA256 of the body, so n8n can tell our call from anyone else's.

    A webhook that posts to a Facebook page is worth authenticating: without
    it, anything that can reach the n8n port can publish.
    """
    return hmac.new(secret.encode("utf-8"), body.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def enabled() -> bool:
    return bool(_webhook_url()) and not _disabled()


def _disabled() -> bool:
    return _cfg("N8N_ENABLED", "true").lower() in ("0", "false", "no", "off")


def build_payload(topic, video_path: Path, platform: str) -> Dict[str, Any]:
    """What n8n receives. Kept small and printable on purpose."""
    return {
        "event": "reel.ready",
        "topic_id": str(topic.id),
        "topic_text": topic.topic_text,
        "niche": topic.niche,
        "platform": platform,
        "platforms": list(topic.platforms or []),
        "video_path": str(video_path),
        "filename": video_path.name,
        "size_mb": round(video_path.stat().st_size / 1_048_576, 1)
        if video_path.exists() else None,
        "uploaded_at": None,
        "suggested_caption": (topic.topic_text or "")[:200],
    }


async def notify_reel_ready(topic, video_path: Path, platform: str,
                            caption: str = "") -> bool:
    """Tell n8n one reel is ready. Returns whether it was delivered.

    Never raises. A webhook that is down must not be able to fail a render
    that has already been written to disk.
    """
    if not enabled():
        logger.debug("n8n not configured; not notifying")
        return False
    url = _webhook_url()
    if not video_path or not Path(video_path).exists():
        logger.warning(f"cannot notify n8n: {video_path} does not exist")
        return False

    payload = build_payload(topic, Path(video_path), platform)
    if caption:
        payload["caption"] = caption[:2000]
    body = json.dumps(payload)
    headers = {"Content-Type": "application/json"}
    secret = _cfg("CALLBACK_SECRET")
    if secret:
        headers["X-AI-Reel-Signature"] = _sign(secret, body)

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            r = await client.post(url, content=body, headers=headers)
            if r.status_code >= 400:
                logger.warning(
                    "n8n webhook returned %s: %s",
                    r.status_code, r.text[:200])
                return False
        logger.info("n8n notified: %s (%s)", video_path.name, platform)
        return True
    except Exception as e:
        # Offline, refused, timed out, DNS -- all the same outcome here.
        logger.warning("n8n not reachable at %s (%s); the reel is still "
                       "rendered and still in ready-to-upload", url, e)
        return False


def describe() -> Dict[str, Any]:
    """What the UI shows, so n8n's state is visible without reading logs."""
    url = _webhook_url()
    return {
        "enabled": enabled(),
        "configured": bool(url),
        "disabled_by_env": _disabled(),
        "url": url or None,
        "signed": bool(_cfg("CALLBACK_SECRET")),
    }
