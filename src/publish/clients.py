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

RUPLOAD = "https://rupload.facebook.com/video-upload/{page_id}/{video_id}"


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
        "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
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
        if r.status_code >= 400:
            # Google explains the failure in the body (redirect_uri_mismatch,
            # invalid_client, invalid_grant). The bare "400 Bad Request" hid
            # which one, and each needs a different fix.
            raise RuntimeError("Google token exchange failed: " + _oauth_error_text(r))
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
# Facebook connect helpers (pasted-token connect flow)
# --------------------------------------------------------------------------

async def facebook_exchange_token(short_token: str, app_id: str,
                                  app_secret: str) -> str:
    """Trade a short-lived user token for a long-lived (~60d) one."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{META_API}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": app_id,
            "client_secret": app_secret, "fb_exchange_token": short_token})
        r.raise_for_status()
        return r.json().get("access_token") or short_token


async def facebook_pages(user_token: str) -> list:
    """Pages a user token can post to, each carrying its own Page token."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{META_API}/me/accounts", params={
            "fields": "id,name,category,access_token",
            "access_token": user_token})
        r.raise_for_status()
        pages = r.json().get("data", [])
    return [{"id": p["id"], "name": p.get("name", ""),
             "category": p.get("category", ""), "token": p["access_token"]}
            for p in pages if p.get("access_token")]


async def facebook_verify_page(token: str, page_id: str) -> dict:
    """Check a Page token against the live API; returns the Page's identity."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{META_API}/{page_id}", params={
            "fields": "id,name,category", "access_token": token})
        r.raise_for_status()
        return r.json()


async def facebook_page_from_token(token: str) -> dict:
    """Which Page a Page Access Token belongs to.

    A user token answers with the person instead, and is_reported back as
    such (is_page False) so the caller saves it as a channel.
    """
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{META_API}/me", params={
            "fields": "id,name", "access_token": token})
        r.raise_for_status()
        me = r.json()
    # A Page token identifies the Page itself; a user token identifies a
    # person. Ask for the Page-specific role field to tell them apart.
    is_page = me.get("category") not in (None, "",) or "name" in me and False
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(f"{META_API}/{me['id']}", params={
                "fields": "category", "access_token": token})
            is_page = r.status_code == 200 and bool(r.json().get("category"))
    except Exception:
        is_page = False
    return {"is_page": bool(is_page), "id": me.get("id"),
            "name": me.get("name", "")}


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


class PublishAuthError(RuntimeError):
    """The platform refused our stored credentials.

    Retrying cannot help: Google answers ``invalid_grant`` when a refresh
    token is expired or revoked, and no number of attempts revives it. The
    message says so, and ``needs_reconnect`` lets the caller mark the channel
    instead of burning the job's retries on a certain failure.
    """

    def __init__(self, platform: str, message: str):
        super().__init__(message)
        self.platform = platform
        self.needs_reconnect = True


def _youtube_reason(r) -> str:
    """Google's machine-readable reason ("quotaExceeded", "authError", ...).

    A 403 from YouTube is not automatically a credentials problem: the most
    common one is the daily upload quota, which resolves itself at midnight
    Pacific and must not be reported as "reconnect your channel".
    """
    try:
        data = r.json()
    except ValueError:
        return ""
    err = data.get("error")
    if isinstance(err, dict):
        for item in err.get("errors") or []:
            if isinstance(item, dict) and item.get("reason"):
                return str(item["reason"])
        return str(err.get("status") or "")
    return str(err or "")


_QUOTA_REASONS = ("quotaexceeded", "dailylimitexceeded", "ratelimitexceeded",
                  "uploadlimitexceeded")


def _is_quota_error(reason: str) -> bool:
    return reason.lower() in _QUOTA_REASONS


class PublishQuotaError(RuntimeError):
    """The platform's upload allowance for today is spent.

    Nothing is wrong with the video or the credentials: the API quota resets
    at midnight Pacific. Retrying now only wastes attempts, so the message
    says when to try again.
    """

    def __init__(self, platform: str, message: str):
        super().__init__(message)
        self.platform = platform


def _oauth_error_text(r) -> str:
    """Turn an OAuth error body into one readable sentence.

    httpx's `raise_for_status` reports only "400 Bad Request"; Google puts the
    reason in the JSON body ("invalid_grant", "invalid_client"), and that is
    the part that tells you whether to reconnect or to fix the .env keys.
    """
    try:
        data = r.json()
    except ValueError:
        body = (r.text or "").strip()[:300]
        return body or f"HTTP {r.status_code}"
    if not isinstance(data, dict):
        return str(data)[:300]
    nested = data.get("error")
    if isinstance(nested, dict):
        # Google API errors (the upload endpoints) wrap the message in an
        # object: {"error": {"code": .., "message": .., "errors": [..]}}.
        # Printing the raw dict in the UI helped nobody.
        message = str(nested.get("message") or "").strip()
        reason = _youtube_reason(r)
        if message:
            return f"{reason}: {message}" if reason and reason != message else message
        return reason or f"HTTP {r.status_code}"
    code = str(data.get("error") or "").strip()
    desc = str(data.get("error_description") or "").strip()
    if code == "invalid_grant":
        return ("invalid_grant - the code or refresh token is expired, revoked, "
                "or already used")
    if code == "invalid_client":
        return ("the OAuth client id/secret do not match the client this "
                "channel was connected with (invalid_client)")
    if code and desc:
        return f"{code}: {desc}"
    return code or desc or f"HTTP {r.status_code}"


# --------------------------------------------------------------------------
# YouTube (resumable upload)
# --------------------------------------------------------------------------

class YouTubeClient(PlatformClient):
    platform = "youtube"

    def __init__(self, *args):
        self.client_id = args[0] if len(args) > 0 else settings.google_client_id
        self.client_secret = args[1] if len(args) > 1 else settings.google_client_secret

    async def access_token(self, channel: dict, repo=None,
                           force_refresh: bool = False) -> str:
        expires_at = float(channel.get("expires_at") or 0)
        access = (channel.get("access_token") or "").strip()
        # A token with no recorded expiry came from the pasted-token flow,
        # which has no way to know when it dies. It must still be used: the
        # old check treated "unknown expiry" as "expired", so a freshly pasted
        # YouTube token was thrown away and the publish failed on a refresh it
        # never needed. An upload that turns out to be unauthorised asks for a
        # refresh explicitly (see publish()).
        if not force_refresh and access and (expires_at == 0
                                             or expires_at - time.time() > 120):
            return access
        if not channel.get("refresh_token"):
            raise PublishAuthError(
                "youtube",
                "YouTube access token expired and no refresh token is stored - "
                "reconnect the channel")
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post("https://oauth2.googleapis.com/token", data={
                "client_id": self.client_id, "client_secret": self.client_secret,
                "refresh_token": channel["refresh_token"], "grant_type": "refresh_token"})
            if r.status_code >= 400:
                raise PublishAuthError(
                    "youtube",
                    "YouTube token refresh failed: " + _oauth_error_text(r)
                    + " - reconnect the channel to grant fresh access")
            data = r.json()
        access = data.get("access_token")
        if not access:
            raise PublishAuthError("youtube",
                                   "YouTube token refresh returned no access token")
        if repo is not None and channel.get("id"):
            repo.set_channel_access_token(channel["id"], access,
                                          time.time() + data.get("expires_in", 3600))
        return access

    async def publish(self, channel, video_path, title, description, repo=None,
                      privacy: str = "public", **opts) -> PublishResult:
        token = await self.access_token(channel, repo)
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
        start = f"{YOUTUBE_UPLOAD}?uploadType=resumable&part=snippet,status"
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(start, json=meta, headers=headers)
            if r.status_code in (401, 403) and channel.get("refresh_token"):
                # The stored access token had no known expiry (pasted-token
                # flow) or was revoked early. One refresh, then one retry.
                logger.info("YouTube rejected the access token; refreshing it")
                token = await self.access_token(channel, repo, force_refresh=True)
                headers["Authorization"] = f"Bearer {token}"
                r = await c.post(start, json=meta, headers=headers)
            if r.status_code >= 400:
                detail = _oauth_error_text(r)
                reason = _youtube_reason(r)
                if _is_quota_error(reason):
                    raise PublishQuotaError(
                        "youtube",
                        "YouTube's daily upload quota is used up - try this "
                        "video again after midnight Pacific")
                if r.status_code in (401, 403):
                    raise PublishAuthError(
                        "youtube",
                        f"YouTube rejected the upload credentials: {detail}")
                raise RuntimeError(
                    f"YouTube upload rejected (HTTP {r.status_code}): {detail}")
            session = r.headers["location"]
            r = await c.put(session, content=blob, headers={
                "Authorization": f"Bearer {token}",
                "Content-Length": str(len(blob)),
                "Content-Range": f"bytes 0-{len(blob)-1}/{len(blob)}"})
            if r.status_code >= 400:
                detail = _oauth_error_text(r)
                reason = _youtube_reason(r)
                if _is_quota_error(reason):
                    raise PublishQuotaError(
                        "youtube",
                        "YouTube's daily upload quota is used up - try this "
                        "video again after midnight Pacific")
                if r.status_code in (401, 403):
                    raise PublishAuthError(
                        "youtube",
                        f"YouTube rejected the upload: {detail}")
                raise RuntimeError(
                    f"YouTube upload failed (HTTP {r.status_code}): {detail}")
            vid = r.json()["id"]
        return PublishResult(remote_id=vid,
                             remote_url=f"https://www.youtube.com/shorts/{vid}")


# --------------------------------------------------------------------------
# TikTok (chunked FILE_UPLOAD, direct post)
# --------------------------------------------------------------------------

class TikTokClient(PlatformClient):
    platform = "tiktok"
    CHUNK = 10 * 1024 * 1024

    def __init__(self, *args):
        self.access_token = args[0] if len(args) > 0 else ""
        self.refresh_token = args[1] if len(args) > 1 else ""

    async def publish(self, channel, video_path, title, description, repo=None,
                      privacy: str = "SELF_ONLY", cancel_check=None, **opts) -> PublishResult:
        from src.utils.cancellation import JobCancelled
        token = channel.get("access_token") or self.access_token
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

    def __init__(self, *args):
        self.access_token = args[0] if len(args) > 0 else ""
        self.refresh_token = args[1] if len(args) > 1 else ""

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
        token = channel.get("access_token") or self.access_token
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
# Facebook Reels (Page: init -> rupload -> finish -> status check)
# --------------------------------------------------------------------------

class FacebookClient(PlatformClient):
    platform = "facebook"

    def __init__(self, *args):
        self.access_token = args[0] if len(args) > 0 else ""
        self.refresh_token = args[1] if len(args) > 1 else ""

    async def publish(self, channel, video_path, title, description, repo=None,
                      cancel_check=None, **opts) -> PublishResult:
        from src.utils.cancellation import JobCancelled
        token = channel.get("access_token") or self.access_token
        page_id = channel["account_id"]
        blob = await _read_file(video_path)
        text = f"{title or ''}\n\n{description or ''}".strip()[:2000]
        async with httpx.AsyncClient(timeout=300) as c:
            # Step 1: initialize the upload session.
            r = await c.post(f"{META_API}/{page_id}/video_reels",
                             data={"upload_phase": "start", "access_token": token})
            r.raise_for_status()
            started = r.json()
            upload_url = started.get("upload_url")
            video_id = started.get("video_id")
            if not upload_url or not video_id:
                raise RuntimeError(f"Failed to start Facebook upload session: {started}")

            # Step 2: raw POST of the whole file to the rupload endpoint. Not
            # multipart: Facebook wants the bare bytes with a byte-range and
            # the token as OAuth, and rejects multipart bodies with Errno 22.
            size = len(blob)
            headers = {"Authorization": f"OAuth {token}",
                       "Offset": "0",
                       "file_size": str(size)}
            r = await c.post(upload_url, content=blob, headers=headers,
                             timeout=httpx.Timeout(connect=30.0, read=600.0,
                                                   write=600.0, pool=30.0))
            r.raise_for_status()

            # Step 3: finish, with video_state PUBLISHED (otherwise it lands
            # in the Page's drafts instead of going live).
            r = await c.post(f"{META_API}/{page_id}/video_reels", data={
                "upload_phase": "finish", "video_id": video_id,
                "video_state": "PUBLISHED", "description": text,
                "access_token": token})
            r.raise_for_status()
            vid = r.json().get("id") or video_id

            # Best-effort status check: if the API reports it stayed a draft,
            # raise instead of reporting success.
            await asyncio.sleep(2)
            try:
                r = await c.get(f"{META_API}/{vid}", params={
                    "fields": "status",
                    "access_token": token})
                if r.status_code == 200:
                    phase = (((r.json().get("status") or {}).get("publishing_phase") or {})
                             .get("publish_status") or "")
                    if phase and phase != "published":
                        raise RuntimeError(
                            f"The reel went to drafts (publish_status={phase}) rather "
                            "than posting: check the Page token and publish permissions")
            except (httpx.RequestError, httpx.HTTPStatusError):
                pass
        return PublishResult(remote_id=str(vid))

    async def get_page_video_insights(self, page_id: str, access_token: str,
                                      days: int = 30) -> dict:
        """Video performance metrics for a Page over the last N days.

        Best-effort: metrics the token cannot read come back as null rather
        than failing the whole report, since partial data is still useful.
        The response keeps the shape the insights page reads: `videos` is
        the row list, each row already carrying its own nested `insights`.
        """
        since = time.time() - days * 86400
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.get(
                f"{META_API}/{page_id}/videos",
                params={"fields": "id,title,description,created_time,permalink,length",
                        "access_token": access_token, "limit": 25})
            r.raise_for_status()
            videos = r.json().get("data", [])
            out = []
            for v in videos:
                views = likes = comments = shares = impressions = None
                try:
                    ri = await c.get(f"{META_API}/{v['id']}/video_insights",
                                     params={"access_token": access_token,
                                             "metric": "total_video_views,total_video_impressions,"
                                                       "total_video_reactions,total_video_comments,"
                                                       "total_video_shares"})
                    if ri.status_code == 200:
                        for m in ri.json().get("data", []):
                            vals = m.get("values") or []
                            total = sum(x.get("value", 0) for x in vals)
                            name = m.get("name", "")
                            if "views" in name:
                                views = total
                            elif "impressions" in name:
                                impressions = total
                            elif "reactions" in name:
                                likes = total
                            elif "comments" in name:
                                comments = total
                            elif "shares" in name:
                                shares = total
                except (httpx.RequestError, httpx.HTTPStatusError):
                    pass
                # The shape the dashboard reads: the metrics nested inside
                # each video under `insights`, named the way the UI looks up,
                # so one entry taken from `data.videos` is the row itself.
                out.append({
                    "id": v["id"],
                    "title": v.get("title") or "",
                    "description": v.get("description") or "",
                    "created_time": v.get("created_time"),
                    "length": v.get("length"),
                    "permalink_url": v.get("permalink"),
                    "insights": {
                        "video_views": views,
                        "video_views_organic": None,
                        "post_impressions": impressions,
                        "post_likes": likes,
                        "post_comments": comments,
                        "post_shares": shares,
                    },
                })
        return {"videos": out, "days": days}


# --------------------------------------------------------------------------
# Caption builder
# --------------------------------------------------------------------------

_HASHTAGS = {
    "science": ["Science", "Facts", "DidYouKnow", "ScienceTok"],
    "personal_finance": ["PersonalFinance", "MoneyTips", "FinanceTok", "Money"],
    "health": ["Health", "Wellness", "HealthTok", "Fitness"],
    "family": ["Family", "FamilyLove", "FamilyTok"],
    "love": ["Love", "Relationships", "RelationshipTok"],
    "life": ["Life", "LifeLessons", "Relatable"],
    "legal_drama": ["Law", "LegalDrama", "JusticeTok", "LawTok"],
    "quotes": ["Quotes", "Motivation", "Inspiration", "QuoteTok"],
}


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
        first = scenes[0]
        first = (first.get("narration_text") if isinstance(first, dict)
                 else getattr(first, "narration_text", None)) or ""
        first = first.strip()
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


CLIENTS = {"youtube": YouTubeClient, "tiktok": TikTokClient,
           "instagram": InstagramClient, "facebook": FacebookClient}
