"""Deciding what to retry, how long to wait, and when to stop.

A failed stage should almost never end a topic. Half an hour of image
generation sits behind the script stage, so a single dropped HTTP connection
or an LLM that answered with prose must not throw that away. The rule used
here is deliberately narrow:

  - Transient failures (network, timeout, a service that is restarting, a
    model that returned something unusable) are retried with growing pauses.
  - Permanent failures (a script that breaks a rule on every attempt, a
    missing font, a topic that does not exist) are not retried. Retrying
    them only burns GPU time and delays the error you need to see.

The distinction matters more than the retry count: a blanket "try three
times" hides real bugs behind a slower pipeline, and a blanket "fail now"
loses work that one more attempt would have finished.
"""
import json
import random
import re
from typing import Optional

# Substrings that mean "the thing I tried to reach was not there". Matched
# against the lowercased error text, so this covers aiohttp, urllib, httpx and
# ffmpeg wording without importing each of them.
_TRANSIENT_MARKERS = (
    "all connection attempts failed",
    "connection refused",
    "connection reset",
    "connection aborted",
    "connection closed",
    "cannot connect to host",
    "name or service not known",
    "temporary failure in name resolution",
    "getaddrinfo",
    "max retries exceeded",
    "broken pipe",
    "timed out",
    "timeout",
    "read timeout",
    "server disconnected",
    "remote end closed connection",
    "incomplete read",
    "connection was closed unexpectedly",
    "too many open files",
    "out of memory",
    "cuda error",
    "cuda out of memory",
    "cannot allocate memory",
    "server error",
    "internal server error",
    "service unavailable",
    "bad gateway",
    "gateway timeout",
    "too many requests",
    "rate limit",
    "overloaded",
    "overloaded_error",
    "503",
    "502",
    "429",
    # A gateway can answer 200 with a provider error envelope, or with prose
    # around the JSON. Both are the model's mood, not a broken request.
    "llm did not return a json object",
    "llm returned an empty response",
    "unexpected end of json input",
    "expecting value",
    "invalid json",
    "json_invalid",
    # ComfyUI restarting mid-poll, or the graph being evicted.
    "comfyui generation timeout",
    "comfyui error",
    "comfyui queue failed",
    "comfyui upload failed",
    "no output images in comfyui history",
    "prompt has been emptied",
    # Disk hiccups on a full or briefly unavailable volume.
    "disk quota exceeded",
    "no space left on device",
    "device or resource busy",
    "the process cannot access the file",
)

# Markers short enough to appear inside an unrelated word are matched as
# patterns instead: 'enotfound' is a DNS error, but it is also the tail of
# 'FileNotFoundError', which is the opposite decision.
_TRANSIENT_PATTERNS = tuple(
    re.compile(p, re.I) for p in (
        r"\benotfound\b",
        r"\beconnreset\b",
        r"\beconnrefused\b",
        r"\b503\b",
        r"\b502\b",
        r"\b429\b",
        r"\bhttpx?\b.*\b(429|503|502)\b",
    )
)

# A retry will produce exactly the same answer, so retrying only costs time.
# Most of these are bugs or misconfiguration, and the point is to surface
# them rather than hide them behind a longer queue.
_PERMANENT_MARKERS = (
    "topic not found",
    "publication not found",
    "no connected",
    "blocked by platform rules",
    # A revoked OAuth grant. Retrying sends the same dead token to the same
    # server; the channel has to be reconnected.
    "invalid_grant",
    "reconnect the channel",
    "authorization expired or was revoked",
    # Provider allowances that only reset on a clock, never on a retry.
    "quota is used up",
    "quota exceeded",
    "quotaexceeded",
    "no font",
    "font not found",
    "no font file for family",
    "no such file or directory: fonts",
    "did not meet the brief",
    "not a directory",
    "is a directory",
    "takes 2 positional arguments",
    "missing 1 required positional argument",
    "is not defined",
    "not enough values to unpack",
    "cannot import name",
    "has no attribute",
)

# Failures that are permanent by nature: the input is wrong, so no number of
# attempts changes the outcome.
_PERMANENT_TYPES = (FileNotFoundError, PermissionError, NotADirectoryError,
                    IsADirectoryError, ImportError, AttributeError,
                    TypeError, NameError, KeyError, IndexError,
                    NotImplementedError, json.JSONDecodeError)

# Matched as patterns, not substrings: the identifying detail usually sits
# between the words. "Topic 123 not found" does not contain "topic not found".
_PERMANENT_PATTERNS = tuple(
    re.compile(p, re.I) for p in (
        r"\b(topic|publication|job|channel)\b[^.]{0,40}\bnot found\b",
        r"\bno (connected|available)\b",
        r"\bno font file for family\b",
        r"\bfonts?\b[^.]{0,20}\bnot found\b",
        r"\bmissing \d+ required positional argument\b",
        r"\btakes \d+ positional arguments? but \d+ (was|were) given\b",
        r"\bis not defined\b",
        r"\bno font\b",
    )
)


class StageError(RuntimeError):
    """A stage failed in a way the worker knows how to talk about.

    Carries whether another attempt could plausibly succeed, so the decision
    is made once, where the failure is understood, rather than by pattern
    matching the message again at the call site.
    """

    def __init__(self, message: str, transient: bool = True, advice: str = ""):
        super().__init__(message)
        self.transient = transient
        self.advice = advice


def is_transient(exc: BaseException) -> bool:
    """True when another attempt could plausibly succeed.

    An explicitly raised StageError decides for itself; a timeout is always
    worth retrying; everything else falls to the message, and the default for
    an unknown error is to retry, because the cost of one wasted attempt is
    small next to losing a half-finished topic.
    """
    if isinstance(exc, StageError):
        return exc.transient
    if isinstance(exc, (asyncio_cancelled(), KeyboardInterrupt)):
        return False
    if isinstance(exc, TimeoutError):
        return True

    text = f"{type(exc).__name__}: {exc}".lower()

    # Order matters: a permanent marker inside a message that also mentions a
    # timeout ("...validation error" after a slow call) is still permanent.
    for pattern in _PERMANENT_PATTERNS:
        if pattern.search(text):
            return False
    for marker in _PERMANENT_MARKERS:
        if marker in text:
            return False
    for marker in _TRANSIENT_MARKERS:
        if marker in text:
            return True
    for pattern in _TRANSIENT_PATTERNS:
        if pattern.search(text):
            return True
    if isinstance(exc, _PERMANENT_TYPES):
        return False
    return True


def asyncio_cancelled():
    import asyncio
    return asyncio.CancelledError


def retry_delay(attempt: int, base: float = 3.0, cap: float = 90.0) -> float:
    """Seconds to wait before attempt N+1, with jitter.

    Exponential so a service that is down is not hammered, jittered so eight
    scene jobs that failed at the same moment do not return in lockstep and
    fail again together. The cap keeps a long outage from pushing a retry
    past the point where the topic would be abandoned anyway.
    """
    wait = min(cap, base * (2 ** max(0, attempt - 1)))
    return round(wait * (0.75 + random.random() * 0.5), 1)


def wrap(stage: str, exc: BaseException) -> StageError:
    """Turn any exception into a StageError that names its stage."""
    advice = ""
    if isinstance(exc, StageError):
        advice = exc.advice
    text = f"{stage} failed: {exc}"
    return StageError(text, transient=is_transient(exc), advice=advice)


# A dependency that is down is the one failure worth waiting out rather than
# retrying blind: the stage cannot succeed until it comes back, and a retry
# loop that fires every few seconds just fills the log with the same error.
_HEALTH_PROBES = (
    ("ComfyUI", 8188, "/system_stats"),
    ("Ollama", 11434, "/api/tags"),
)


async def dependency_down(name_hint: str = "") -> Optional[str]:
    """Return the name of a service this stage needs if it is unreachable.

    Only the services a stage actually depends on are probed, so an offline
    Ollama does not stall a topic that only needs ComfyUI. Probing is cheap
    and local: a refused connection returns immediately.
    """
    import socket
    import urllib.error
    import urllib.request

    wanted = [n for n, _, _ in _HEALTH_PROBES
              if not name_hint or n.lower() in name_hint.lower()]
    for name, port, _ in _HEALTH_PROBES:
        if name not in wanted:
            continue
        s = socket.socket()
        s.settimeout(1.5)
        try:
            s.connect(("127.0.0.1", port))
        except OSError:
            return name
        finally:
            s.close()
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}{dict((n, p) for n, p, _ in _HEALTH_PROBES)[name]}",
                    timeout=3) as r:
                if r.status >= 500:
                    return name
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                return name
        except Exception:
            # The port answers but the app does not: still down as far as a
            # stage is concerned, and the retry will wait for it.
            return name
    return None

