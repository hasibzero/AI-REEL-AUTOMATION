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


def build_caption(topic, scenes=None) -> str:
    """The text that goes under the reel.

    Not the script and not a restatement of the title: a caption that opens with
    the same sentence as the video makes a viewer who has just watched feel they
    have been told nothing, and it reads as a repost. So it leads with the
    hook, gives one line of the payoff, a nudge, and a few tags.
    """
    text = (getattr(topic, "topic_text", "") or "").strip()
    hook = text
    # The hook is also scene one's spoken line when one exists; a longer hook
    # than the title makes a better opener for a caption block.
    if scenes:
        first = (scenes[0].get("narration") or scenes[0].get("narration_text") or "").strip()
        if len(first) > len(hook):
            hook = first

    niche = (getattr(topic, "niche", "") or "").strip().lower()
    tags = _HASHTAGS.get(niche, [niche.replace("_", "")] if niche else [])
    parts = [hook]
    # The title is only worth a second line when it says something the hook
    # does not. They are often near-identical, and a caption that opens with
    # the sentence the video just spoke reads as a repost.
    if text and len(text.split()) >= 6 and text.lower() != hook.lower():
        overlap = len(set(text.lower().split()) & set(hook.lower().split()))
        if overlap / max(1, len(set(text.lower().split()))) < 0.7:
            parts.append(text)
    body = "\n\n".join(p for p in parts if p).strip()
    if tags:
        body += "\n\n" + " ".join(f"#{t}" for t in tags)
    return body[:2200]


_HASHTAGS = {
    "science": ["Science", "Facts", "DidYouKnow", "ScienceTok"],
    "personal_finance": ["PersonalFinance", "MoneyTips", "FinanceTok", "Money"],
    "health": ["Health", "Wellness", "HealthTok", "Fitness"],
    "love": ["Love", "Relationships", "RelationshipTok"],
    "legal_drama": ["Law", "LegalDrama", "JusticeTok", "LawTok"],
    "quotes": ["Quotes", "Motivation", "Inspiration", "QuoteTok"],
}


def build_payload(topic, video_path: Path, platform: str,
                  scenes=None) -> Dict[str, Any]:
    """What n8n receives. Kept small and printable on purpose."""
    payload = {
        "event": "reel.ready",
        "topic_id": str(topic.id),
        "topic_text": topic.topic_text,
        "niche": topic.niche,
        "platform": platform,
        "platforms": list(topic.platforms or []),
        # Absolute, because n8n reads the file itself and its working directory
        # is its own data folder -- a relative path would resolve there and not
        # here. resolve() also collapses the "..\.." a relative path would need.
        "video_path": str(video_path.resolve()),
        "filename": video_path.name,
        "size_mb": round(video_path.stat().st_size / 1_048_576, 1)
        if video_path.exists() else None,
        "caption": build_caption(topic, scenes),
    }
    # The page credentials travel with the call rather than sitting in n8n.
    #
    # n8n blocks $env in expressions, and the fix for that is either storing the
    # token in n8n's database or switching the guard off -- and the guard is
    # tested with `if (process.env.N8N_BLOCK_ENV_ACCESS_IN_NODE)`, where the
    # string "false" is truthy, so setting it to false turns the block ON.
    # Sending the token per call avoids the whole question: n8n never holds it,
    # and the call is signed with the shared secret and goes to loopback.
    page_id = _cfg("FB_PAGE_ID")
    token = _cfg("FB_PAGE_ACCESS_TOKEN")
    if page_id and token:
        payload["page_id"] = page_id
        payload["page_access_token"] = token
    return payload


async def notify_reel_ready(topic, video_path: Path, platform: str,
                            scenes=None, caption: str = "") -> bool:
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

    payload = build_payload(topic, Path(video_path), platform, scenes)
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
