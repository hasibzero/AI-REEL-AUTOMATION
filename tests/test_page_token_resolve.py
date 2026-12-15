"""Resolve which Page a Page Access Token belongs to, and save it.

`GET /me` with a Page token answers with that Page's own id and name, which
removes the last manual step from connecting: the user pastes a token and
the Page ID is found, not typed. A user token pasted here must be reported
as such rather than saved, because it would fail at publish with a message
about the wrong object.
"""
import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import httpx
from src.publish import clients as pub
from src.db.repository import TopicRepository

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


def _resp(body):
    return httpx.Response(200, json=body,
                          request=httpx.Request("GET", "https://graph.facebook.com/v25.0/me"))


async def main():
    print("=== facebook_page_from_token ===")

    # A Page token answers with the Page itself, and is recognisable as one.
    async def page_tok(url, params=None, **kw):
        return _resp({"id": "12345", "name": "My Page", "category": "Media"})

    with patch.object(httpx.AsyncClient, "get", side_effect=page_tok):
        r = await pub.facebook_page_from_token("page-token")
    check("page token resolves its own id", r["id"] == "12345", f"(got {r['id']})")
    check("page token resolves its own name", r["name"] == "My Page")
    check("recognised as a page", r["is_page"] is True)

    # A user token answers with the user, which must not look like a Page.
    async def user_tok(url, params=None, **kw):
        return _resp({"id": "999", "name": "Hasib Rahman"})

    with patch.object(httpx.AsyncClient, "get", side_effect=user_tok):
        r = await pub.facebook_page_from_token("user-token")
    check("user token is not treated as a page", r["is_page"] is False)

    print("\n=== save a channel from a resolved Page token ===")
    repo = TopicRepository()
    cid = repo.upsert_channel("facebook", "My Page", account_id="12345",
                             access_token="page-token")
    try:
        row = [c for c in repo.get_channels("facebook", active_only=True) if c["id"] == cid]
        check("channel active and found for the topic platform 'facebook_reels'",
              bool(row))
        tokens = repo.get_channel_tokens(cid)
        check("token stored decryptable", tokens and tokens["access_token"] == "page-token")
        check("account_id is the resolved Page id", tokens["account_id"] == "12345")
    finally:
        repo.delete_channel(cid)


asyncio.run(main())
print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILURES: {failures}"))
sys.exit(1 if failures else 0)
