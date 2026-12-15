"""Keep a public HTTPS URL pointed at the local API for Instagram publishing.

Why this exists: Instagram's API does not accept an uploaded file. It is given
a URL and Meta's servers fetch the video themselves, over public HTTPS -- so
`http://localhost:8000` can never work, no matter how the rest is configured.
This runs a cloudflared quick tunnel in front of the API and keeps
PUBLIC_MEDIA_URL in .env equal to the hostname Cloudflare hands out.

The quick tunnel's hostname changes on every restart, which is why this is a
supervised process rather than a one-off command: PM2 restarts it, it writes
the new hostname to .env, and the worker reads that value at publish time (see
fresh_env_value) so nothing has to restart mid-topic.

For a URL that never changes, use a named tunnel: add a public hostname for
http://localhost:8000 in the Cloudflare dashboard (the machine already runs a
token-based Cloudflared service), then set PUBLIC_MEDIA_URL by hand and stop
this app.
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
CLOUDFLARED = os.environ.get(
    "CLOUDFLARED_BIN", r"C:\Program Files (x86)\cloudflared\cloudflared.exe")
LOCAL_URL = os.environ.get("TUNNEL_LOCAL_URL", "http://127.0.0.1:8000")
URL_PATTERN = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def set_env_value(name: str, value: str) -> bool:
    """Rewrite one key in .env, in place, keeping everything else.

    Returns True when the file changed. Comments and ordering are preserved so
    a hand-edited .env stays readable.
    """
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    changed = False
    seen = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.split("=", 1)[0].strip() == name:
            seen = True
            if line != f"{name}={value}":
                lines[i] = f"{name}={value}"
                changed = True
    if not seen:
        lines.append(f"{name}={value}")
        changed = True
    if changed:
        ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def current_env_value(name: str) -> str:
    try:
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def main() -> int:
    if not Path(CLOUDFLARED).exists():
        print(f"cloudflared not found at {CLOUDFLARED}", flush=True)
        return 2

    print(f"starting quick tunnel for {LOCAL_URL}", flush=True)
    proc = subprocess.Popen(
        [CLOUDFLARED, "tunnel", "--url", LOCAL_URL, "--no-autoupdate"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        text=True, bufsize=1)

    url = ""
    for line in proc.stderr:
        match = URL_PATTERN.search(line or "")
        if match:
            url = match.group(0)
            break
    if not url:
        print("tunnel exited before it printed a URL", flush=True)
        proc.terminate()
        return 1

    old = current_env_value("PUBLIC_MEDIA_URL")
    if set_env_value("PUBLIC_MEDIA_URL", url):
        print(f"PUBLIC_MEDIA_URL: {old or '(empty)'} -> {url}", flush=True)
    else:
        print(f"PUBLIC_MEDIA_URL already {url}", flush=True)

    # Heartbeat the tunnel's own status lines into the log so `pm2 logs
    # tunnel` shows whether the edge connection is still healthy, and keep
    # the .env value true if the tunnel reconnects with a new hostname.
    for line in proc.stderr:
        line = (line or "").rstrip()
        if line:
            print(line, flush=True)
        match = URL_PATTERN.search(line)
        if match and match.group(0) != url:
            url = match.group(0)
            set_env_value("PUBLIC_MEDIA_URL", url)
            print(f"PUBLIC_MEDIA_URL updated -> {url}", flush=True)
    proc.wait()
    print(f"tunnel exited with code {proc.returncode}", flush=True)
    return proc.returncode or 1


if __name__ == "__main__":
    while True:
        try:
            code = main()
        except Exception as e:  # never leave the tunnel dead and unsupervised
            print(f"tunnel supervisor error: {type(e).__name__}: {e}", flush=True)
            code = 1
        print(f"restarting tunnel in 10s (exit {code})", flush=True)
        time.sleep(10)
