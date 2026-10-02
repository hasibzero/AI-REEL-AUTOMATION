"""Exchange a short-lived user token for a permanent page access token.

The Graph API explorer issues a two-hour token. Uploading with that means the
pipeline stops working every couple of hours, which is what happened here:
"Session has expired on 02-Oct-26 10:00 PDT", error 190 subcode 463.

The exchange is two calls and neither can be done outside this machine, since
the app secret never leaves it:

  1. Trade the short user token for a long-lived user token.
  2. Ask that user token for its pages, which come with page tokens of their
     own. Those do not expire.

Run it, paste the user token when asked. The app secret is read from .env
and never printed.

Usage: venv\Scripts\python.exe -u get_page_token.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import httpx

ENV = Path(__file__).parent / ".env"
GRAPH = "https://graph.facebook.com/v21.0"

# What the workflow actually needs to publish a reel.
#
# There is no video_upload permission: it belonged to the older video upload
# API and has been deprecated, which is why the explorer does not offer it.
# For the Content Publishing API that posts a Reel, pages_manage_posts is the
# permission that matters -- it is what allows publishing to the page -- and
# pages_show_list is what lets the token find the page at all.
NEEDED = ["pages_show_list", "pages_manage_posts", "pages_read_engagement"]


def read_env(path):
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        t = line.strip()
        if not t or t.startswith("#") or "=" not in t:
            continue
        k, v = t.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k.strip()] = v
    return out


def write_env(path, updates):
    """Rewrite specific keys, leaving everything else alone."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    seen = set()
    out = []
    for line in lines:
        t = line.strip()
        if t and not t.startswith("#") and "=" in t:
            k = t.split("=", 1)[0].strip()
            if k in updates:
                out.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen:
            out.append(f"{k}={v}")
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def die(msg, detail=""):
    print(f"\n  [!!] {msg}")
    if detail:
        print(f"       {detail}")
    sys.exit(1)


def main():
    env = read_env(ENV)
    app_id = env.get("META_APP_ID") or env.get("FACEBOOK_APP_ID") or env.get("FB_APP_ID") or ""
    secret = env.get("META_APP_SECRET") or env.get("FACEBOOK_APP_SECRET") or env.get("FB_APP_SECRET") or ""

    if not app_id or not secret:
        die("app id or secret missing from .env",
            "expected META_APP_ID and META_APP_SECRET")

    print("Exchange a short-lived user token for a permanent page token.\n")

    user_token = sys.stdin.readline().strip()
    if not user_token:
        die("no token pasted")
    if len(user_token) < 40:
        die("that does not look like an access token",
            f"only {len(user_token)} characters")

    # 1. long-lived user token
    try:
        r = httpx.get(f"{GRAPH}/oauth/access_token", timeout=30, params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": secret,
            "fb_exchange_token": user_token,
        })
    except Exception as e:
        die("could not reach Facebook", str(e)[:120])

    d = r.json()
    if "error" in d:
        e = d["error"]
        die("Facebook rejected the user token", e.get("message"))
    long_token = d.get("access_token")
    if not long_token:
        die("no access token came back", str(d)[:150])
    expires = d.get("expires_in")
    print(f"  step 1 ok: long-lived user token"
          + (f" (expires in {expires // 86400}d)" if expires else " (no expiry)"))

    # 2. the pages it can post to
    try:
        r = httpx.get(f"{GRAPH}/me/accounts", timeout=30, params={
            "access_token": long_token,
            "fields": "id,name,access_token,tasks",
        })
    except Exception as e:
        die("could not reach Facebook", str(e)[:120])
    d = r.json()
    if "error" in d:
        die("Facebook rejected the long-lived token", d["error"].get("message"))
    pages = d.get("data") or []
    if not pages:
        die("that token can see no pages",
            "it needs pages_show_list, and it must be for an admin of the page")

    print(f"  step 2 ok: {len(pages)} page(s) reachable")
    for pg in pages:
        tasks = ",".join(pg.get("tasks") or [])
        print(f"    - {pg.get('name')} ({pg.get('id')})  tasks: {tasks}")

    # Prefer a page this token can actually post to.
    postable = [p for p in pages
                if not p.get("tasks") or "CREATE_CONTENT" in (p.get("tasks") or [])
                or "MANAGE" in (p.get("tasks") or [])]
    chosen = (postable or pages)[0]
    token = chosen.get("access_token")
    if not token:
        die("no page token came back for " + chosen.get("name", "the page"))

    write_env(ENV, {"FB_PAGE_ID": chosen["id"],
                    "FB_PAGE_ACCESS_TOKEN": token,
                    # The long-lived user token is kept because the file
                    # transfer goes to rupload.facebook.com, a different host
                    # from graph.facebook.com, and it rejects a page token with
                    # NotAuthorizedError. Starting the upload works either way,
                    # which is what makes the failure look like a permissions
                    # problem rather than a token-shape one.
                    "META_USER_ACCESS_TOKEN": long_token})

    print(f"\n  saved to .env:")
    print(f"    FB_PAGE_ID            = {chosen['id']}")
    print(f"    FB_PAGE_ACCESS_TOKEN  = {token[:14]}...{token[-6:]} ({len(token)} chars)")
    print(f"    META_USER_ACCESS_TOKEN= {long_token[:14]}...{long_token[-6:]}")
    print("\n  Now run:  powershell -ExecutionPolicy Bypass -File .\\Restart-n8n.ps1")
    print("  which restarts n8n with the new token in its environment.")


if __name__ == "__main__":
    main()