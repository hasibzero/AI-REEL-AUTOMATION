"""Upload + publish flows for YouTube, TikTok, Facebook and Instagram.

All calls use httpx. Token refresh is handled per platform and persisted
back through the repository. Nothing here is platform-mocked: these are the
real posting APIs, tested against recorded (mocked) HTTP in tests.
"""
import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx

from src.utils.config import settings

logger = logging.getLogger(__name__)

YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
YOUTUBE_UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
TIKTOK_API = "https://open.tiktokapis.com/v2"
META_API = f"https://graph.facebook.com/{settings.meta_api_version}"
META_DIALOG = f"https://www.facebook.com/{settings.meta_api_version}/dialog/oauth"


@dataclass
class PublishResult:
    remote_id: Optional[str] = None
    remote_url: Optional[str] = None


# --------------------------------------------------------------------------
# OAuth connect helpers (used by the API layer)
# --------------------------------------------------------------------------

def google_auth_url(client_id: str, redirect_uri: str) -> str:
    from urllib.parse import urlencode
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/youtube.upload",
        "access_type": "offline", "prompt": "consent",
    })


def tiktok_auth_url(client_key: str, redirect_uri: str) -> str:
    from urllib.parse import urlencode
    return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode({
        "client_key": client_key, "redirect_uri": redirect_uri,
        "response_type": "code", "scope": "video.upload,video.publish",
    })


def meta_auth_url(app_id: str, redirect_uri: str, scopes: str = "") -> str:
    from urllib.parse import urlencode
    from src.utils.config import settings
    scopes = scopes or settings.meta_fb_scopes
    return META_DIALOG + "?" + urlencode({
        "client_id": app_id, "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scopes,
    })


async def exchange_google_code(client_id: str, client_secret: str, code: str,
                               redirect_uri: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
        r.raise_for_status()
        return r.json()


async def exchange_tiktok_code(client_key: str, client_secret: str, code: str,
                               redirect_uri: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{TIKTOK_API}/oauth/token/", json={
            "client_key": client_key, "client_secret": client_secret,
            "code": code, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri})
        r.raise_for_status()
        return r.json()


async def exchange_meta_code(app_id: str, app_secret: str, code: str,
                             redirect_uri: str) -> dict:
    """Code -> short token -> long-lived (~60d) token."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{META_API}/oauth/access_token", params={
            "client_id": app_id, "client_secret": app_secret,
            "redirect_uri": redirect_uri, "code": code})
        r.raise_for_status()
        short = r.json()["access_token"]
        r = await c.get(f"{META_API}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": app_id,
            "client_secret": app_secret, "fb_exchange_token": short})
        r.raise_for_status()
        data = r.json()
        data["access_token"] = data.get("access_token", short)
        return data


async def google_channel_info(access_token: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{YOUTUBE_API}/channels",
                        params={"part": "snippet", "mine": "true"},
                        headers={"Authorization": f"Bearer {access_token}"})
        r.raise_for_status()
        item = r.json()["items"][0]
        return {"account_id": item["id"], "label": item["snippet"]["title"]}


async def tiktok_user_info(access_token: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{TIKTOK_API}/user/info/",
                         params={"fields": "open_id,display_name"},
                         headers={"Authorization": f"Bearer {access_token}"})
        r.raise_for_status()
        user = r.json()["data"]["user"]
        return {"account_id": user["open_id"],
                "label": user.get("display_name") or user["open_id"]}


async def meta_pages(user_token: str) -> list:
    """Pages + linked IG business accounts for channel pickers."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{META_API}/me/accounts", params={
            "fields": "id,name,access_token,instagram_business_account{id,username}",
            "access_token": user_token})
        r.raise_for_status()
        return r.json().get("data", [])


# --------------------------------------------------------------------------
# Publisher base
# --------------------------------------------------------------------------

class PlatformClient:
    platform: str = ""

    async def publish(self, channel: dict, video_path: str, title: str,
                      description: str, repo=None, **opts) -> PublishResult:
        raise NotImplementedError


async def _read_file(path: str) -> bytes:
    return await asyncio.to_thread(Path(path).read_bytes)


# --------------------------------------------------------------------------
# YouTube (resumable upload)
# --------------------------------------------------------------------------

class YouTubeClient(PlatformClient):
    platform = "youtube"

    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret

    async def _token(self, channel: dict, repo=None) -> str:
        if channel.get("expires_at", 0) and channel["expires_at"] - time.time() > 120:
            return channel["access_token"]
        if not channel.get("refresh_token"):
            raise RuntimeError("YouTube token expired and no refresh token stored; reconnect the channel")
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post("https://oauth2.googleapis.com/token", data={
                "client_id": self.client_id, "client_secret": self.client_secret,
                "refresh_token": channel["refresh_token"], "grant_type": "refresh_token"})
            r.raise_for_status()
            data = r.json()
        if repo is not None:
            repo.upsert_channel("youtube", channel["label"],
                                access_token=data["access_token"],
                                expires_at=time.time() + data.get("expires_in", 3600))
        return data["access_token"]

    async def publish(self, channel, video_path, title, description, repo=None,
                      privacy: str = "public", **opts) -> PublishResult:
        token = await self._token(channel, repo)
        blob = await _read_file(video_path)
        meta = {
            "snippet": {
                "title": (title or "Untitled")[:100],
                "description": description or "",
                "categoryId": "22",
            },
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        }
        headers = {"Authorization": f"Bearer {token}",
                   "Content-Type": "application/json; charset=utf-8",
                   "X-Upload-Content-Length": str(len(blob)),
                   "X-Upload-Content-Type": "video/mp4"}
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{YOUTUBE_UPLOAD}?uploadType=resumable&part=snippet,status",
                             json=meta, headers=headers)
            r.raise_for_status()
            session = r.headers["location"]
            r = await c.put(session, content=blob, headers={
                "Authorization": f"Bearer {token}",
                "Content-Length": str(len(blob)),
                "Content-Range": f"bytes 0-{len(blob)-1}/{len(blob)}"})
            r.raise_for_status()
            vid = r.json()["id"]
        return PublishResult(remote_id=vid,
                             remote_url=f"https://www.youtube.com/shorts/{vid}")


# --------------------------------------------------------------------------
# TikTok (chunked FILE_UPLOAD, direct post)
# --------------------------------------------------------------------------

class TikTokClient(PlatformClient):
    platform = "tiktok"
    CHUNK = 10 * 1024 * 1024

    async def publish(self, channel, video_path, title, description, repo=None,
                      privacy: str = "SELF_ONLY", cancel_check=None, **opts) -> PublishResult:
        from src.utils.cancellation import JobCancelled
        token = channel["access_token"]
        blob = await _read_file(video_path)
        size = len(blob)
        chunks = max(1, -(-size // self.CHUNK))
        text = f"{title or ''} {description or ''}".strip()[:150]
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{TIKTOK_API}/post/publish/video/init/", headers=headers, json={
                "post_info": {
                    "title": text,
                    "privacy_level": privacy,
                    "disable_duet": True, "disable_comment": False, "disable_stitch": True,
                },
                "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                                "chunk_size": self.CHUNK, "total_chunk_count": chunks},
            })
            r.raise_for_status()
            init = r.json()["data"]
            upload_url, publish_id = init["upload_url"], init["publish_id"]
            for i in range(chunks):
                if cancel_check is not None and cancel_check():
                    raise JobCancelled("tiktok upload cancelled by user")
                part = blob[i * self.CHUNK:(i + 1) * self.CHUNK]
                r = await c.put(upload_url, content=part, headers={
                    **headers, "Content-Length": str(len(part)),
                    "Content-Range": f"bytes {i*self.CHUNK}-{i*self.CHUNK+len(part)-1}/{size}"})
                r.raise_for_status()
        return PublishResult(remote_id=publish_id)


# --------------------------------------------------------------------------
# Instagram Reels (container -> publish; needs PUBLIC video URL)
# --------------------------------------------------------------------------

class InstagramClient(PlatformClient):
    platform = "instagram"

    async def _poll_ready(self, creation_id: str, token: str, cancel_check=None) -> None:
        from src.utils.cancellation import JobCancelled
        async with httpx.AsyncClient(timeout=30) as c:
            for _ in range(60):
                await asyncio.sleep(10)
                if cancel_check is not None and cancel_check():
                    raise JobCancelled("instagram publish cancelled by user")
                r = await c.get(f"{META_API}/{creation_id}",
                                params={"fields": "status_code", "access_token": token})
                r.raise_for_status()
                code = r.json().get("status_code")
                if code == "FINISHED":
                    return
                if code == "ERROR":
                    raise RuntimeError("Instagram rejected the container (check format/duration/URL)")
        raise TimeoutError("Instagram container never finished processing")

    async def publish(self, channel, video_path, title, description, repo=None,
                      video_url: str = "", cover_url: str = "", cancel_check=None,
                      **opts) -> PublishResult:
        if not video_url:
            raise RuntimeError("Instagram needs a PUBLIC https URL for the video (set PUBLIC_MEDIA_URL)")
        token = channel["access_token"]
        ig_id = channel["account_id"]
        caption = f"{title or ''}\n\n{description or ''}".strip()[:2200]
        body = {"media_type": "REELS", "video_url": video_url, "caption": caption,
                "share_to_feed": True, "access_token": token}
        if cover_url:
            body["cover_url"] = cover_url
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{META_API}/{ig_id}/media", data=body)
            r.raise_for_status()
            creation_id = r.json()["id"]
        await self._poll_ready(creation_id, token, cancel_check=cancel_check)
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{META_API}/{ig_id}/media_publish",
                             data={"creation_id": creation_id, "access_token": token})
            r.raise_for_status()
            media_id = r.json()["id"]
            r = await c.get(f"{META_API}/{media_id}",
                            params={"fields": "permalink", "access_token": token})
            link = r.json().get("permalink") if r.status_code == 200 else None
        return PublishResult(remote_id=media_id, remote_url=link)


# --------------------------------------------------------------------------
# Facebook Reels (Page: init -> upload -> finish)
# --------------------------------------------------------------------------

class FacebookClient(PlatformClient):
    platform = "facebook"

    async def publish(self, channel, video_path, title, description, repo=None, **opts) -> PublishResult:
        token = channel["access_token"]
        page_id = channel["account_id"]
        blob = await _read_file(video_path)
        text = f"{title or ''}\n\n{description or ''}".strip()[:2000]
        async with httpx.AsyncClient(timeout=300) as c:
            r = await c.post(f"{META_API}/{page_id}/video_reels",
                             data={"upload_phase": "start", "access_token": token})
            r.raise_for_status()
            started = r.json()
            r = await c.post(started["upload_url"], files={
                "video_file": (Path(video_path).name, blob, "video/mp4")})
            r.raise_for_status()
            r = await c.post(f"{META_API}/{page_id}/video_reels", data={
                "upload_phase": "finish", "video_id": started["video_id"],
                "description": text, "access_token": token})
            r.raise_for_status()
            vid = r.json().get("id") or started["video_id"]
        return PublishResult(remote_id=str(vid))


CLIENTS = {"youtube": YouTubeClient, "tiktok": TikTokClient,
           "instagram": InstagramClient, "facebook": FacebookClient}
