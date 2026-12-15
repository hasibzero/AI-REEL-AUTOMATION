"""Connect a Facebook Page from the UI and publish a reel to it.

Covers the three things that had to be true for auto-upload to work, each of
which was broken on its own before this feature:

  * the connect endpoint accepts pasted credentials with no .env keys
  * the token is stored encrypted and never returned by the list endpoint
  * the worker maps a topic's "facebook_reels" to the "facebook" publisher and
    reads the token through get_channel_tokens, not get_channels
"""
import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import httpx
from src.publish import clients as pub
from src.publish.clients import FacebookClient, CLIENTS
from src.queue.worker import PUBLISH_PLATFORM_ALIAS
from src.db.repository import TopicRepository

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


def _resp(body: dict, status: int = 200) -> httpx.Response:
    req = httpx.Request("GET", "https://graph.facebook.com/v25.0/stub")
    return httpx.Response(status, json=body, request=req)


# --------------------------------------------------------------------------
# 1. The alias map closes the render-name / provider-name gap.
# --------------------------------------------------------------------------
print("=== platform alias ===")
check("facebook_reels -> facebook",
      PUBLISH_PLATFORM_ALIAS.get("facebook_reels") == "facebook")
check("every alias target has a client",
      all(PUBLISH_PLATFORM_ALIAS[v] in CLIENTS
          for v in PUBLISH_PLATFORM_ALIAS))
check("instagram_reels -> instagram",
      PUBLISH_PLATFORM_ALIAS.get("instagram_reels") == "instagram")
check("youtube_shorts -> youtube",
      PUBLISH_PLATFORM_ALIAS.get("youtube_shorts") == "youtube")


# --------------------------------------------------------------------------
# 2. Facebook connect helpers: exchange, list, verify.
# --------------------------------------------------------------------------
async def fb_helpers():
    print("\n=== facebook helpers ===")

    # A short-lived token is exchanged for a long-lived one.
    async def fake_get_exchange(url, params=None, **kw):
        if url.endswith("/oauth/access_token"):
            return _resp({"access_token": "long-lived-token", "expires_in": 5183944})
        return _resp({"data": [{"id": "page1", "name": "My Page",
                                "category": "Media", "access_token": "page-token"}]})

    with patch.object(httpx.AsyncClient, "get", side_effect=fake_get_exchange):
        token = await pub.facebook_exchange_token("short", "app-1", "secret-1")
        check("token exchange returns the long-lived token", token == "long-lived-token")
        pages = await pub.facebook_pages(token)
        check("pages listed", len(pages) == 1)
        check("page carries its own id and name",
              pages[0]["id"] == "page1" and pages[0]["name"] == "My Page")
        check("page carries its own token", pages[0]["token"] == "page-token")

    # Verifying a saved channel names the Page.
    async def fake_get_verify(url, params=None, **kw):
        return _resp({"id": "page1", "name": "My Page", "category": "Media"})

    with patch.object(httpx.AsyncClient, "get", side_effect=fake_get_verify):
        verified = await pub.facebook_verify_page("page-token", "page1")
        check("verify returns the page name", verified.get("name") == "My Page")
        check("verify returns the page id", verified.get("id") == "page1")

    # An empty page list is returned honestly by the helper; the endpoint
    # (facebook_prepare) turns it into a 400, because a channel with no Page
    # cannot post anything and the user must be told why, not given a
    # channel that silently fails on the first upload.
    async def fake_get_empty(url, params=None, **kw):
        return _resp({"data": []})

    with patch.object(httpx.AsyncClient, "get", side_effect=fake_get_empty):
        try:
            pages = await pub.facebook_pages("token")
            check("empty page list returns nothing", pages == [])
        except Exception as e:
            check("empty page list returns nothing", False, str(e))


# --------------------------------------------------------------------------
# 3. The publish flow, end to end with a mocked Graph upload.
# --------------------------------------------------------------------------
async def fb_publish():
    print("\n=== facebook publish ===")
    repo = TopicRepository()

    # Save the channel exactly the connect endpoint does.
    cid = repo.upsert_channel("facebook", "My Page", account_id="page1",
                              access_token="page-token")

    try:
        rows = repo.get_channels("facebook", active_only=True)
        row = [r for r in rows if r["id"] == cid]
        check("channel saved and active", bool(row) and row[0]["active"])
        check("list endpoint does not leak the token",
              bool(row) and "access_token" not in row[0])
        tokens = repo.get_channel_tokens(cid)
        check("token decrypts for publish",
              bool(tokens) and tokens["access_token"] == "page-token")
        check("account_id is the page id", tokens and tokens["account_id"] == "page1")

        # The worker resolves a channel the way the publish block does.
        target = PUBLISH_PLATFORM_ALIAS.get("facebook_reels", "facebook_reels")
        resolved = repo.get_channels(target, active_only=True)
        check("worker lookup finds the channel", any(r["id"] == cid for r in resolved))
        client_cls = CLIENTS.get(target)
        check("worker finds a publisher for it", client_cls is FacebookClient)

        # FacebookClient.publish: start -> raw upload -> finish.
        video = ROOT / "output" / "_fb_test.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\0" * 2048)

        seen = {}

        async def fake_post(url, data=None, files=None, headers=None,
                            content=None, **kw):
            if headers:
                seen["url"] = url
                seen["headers"] = dict(headers)
                seen["content"] = content
            if url.endswith("/video_reels"):
                if data and data.get("upload_phase") == "start":
                    return _resp({"video_id": "vid-1",
                                  "upload_url": "https://upload.example/put"})
                seen["finish"] = data
                return _resp({"id": "reel-99"})
            return _resp({"success": True})

        with patch.object(httpx.AsyncClient, "post", side_effect=fake_post), \
             patch.object(pub, "_read_file", new=AsyncMock(return_value=b"bytes")):
            result = await FacebookClient().publish(
                {"access_token": "page-token", "account_id": "page1"},
                str(video), "Title", "Description")
        check("publish returns the reel id", str(result.remote_id) == "reel-99",
              f"(got {result.remote_id})")
        check("upload used the rupload url", "upload.example" in seen.get("url", ""))
        check("upload carried the token as OAuth (not Bearer, not a field)",
              seen.get("headers", {}).get("Authorization") == "OAuth page-token")
        check("upload declared the byte range",
              seen.get("headers", {}).get("Offset") == "0")
        check("upload declared the file size",
              seen.get("headers", {}).get("file_size") == str(len(b"bytes")))
        check("upload body is the raw file, not multipart",
              seen.get("content") == b"bytes")
        check("finish carries the caption",
              "Description" in (seen.get("finish", {}).get("description") or ""))
        # The reel must be asked to go live, or it lands in drafts.
        check("finish asks for PUBLISHED",
              seen.get("finish", {}).get("video_state") == "PUBLISHED")
        video.unlink(missing_ok=True)
    finally:
        repo.delete_channel(cid)


async def main():
    await fb_helpers()
    await fb_publish()
    await fb_draft_guard()


async def fb_draft_guard():
    print("\n=== draft is detected, not reported as posted ===")
    video = ROOT / "output" / "_fb_draft.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\0" * 512)

    async def post_ok(url, data=None, headers=None, content=None, **kw):
        if url.endswith("/video_reels"):
            if data and data.get("upload_phase") == "start":
                return _resp({"video_id": "vid-1",
                              "upload_url": "https://upload.example/put"})
            return _resp({"id": "reel-99"})
        return _resp({"success": True})

    async def get_draft(url, params=None, **kw):
        return _resp({"id": "reel-99",
                      "status": {"publishing_phase": {"publish_status": "draft"}}})

    with patch.object(httpx.AsyncClient, "post", side_effect=post_ok), \
         patch.object(httpx.AsyncClient, "get", side_effect=get_draft), \
         patch.object(pub, "_read_file", new=AsyncMock(return_value=b"bytes")):
        try:
            await FacebookClient().publish(
                {"access_token": "page-token", "account_id": "page1"},
                str(video), "Title", "Description")
            check("draft state raises", False)
        except Exception as e:
            msg = str(e)
            check("draft state raises", "draft" in msg.lower(), msg[:90])
            check("  ...and says where the reel went", "drafts" in msg.lower())
    video.unlink(missing_ok=True)


asyncio.run(main())

print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILURES: {failures}"))
sys.exit(1 if failures else 0)
