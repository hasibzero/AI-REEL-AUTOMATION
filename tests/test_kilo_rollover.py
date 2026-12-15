"""Kilo multi-model rollover: mocked + live."""
import asyncio
import sys
from unittest.mock import patch

import httpx

sys.path.insert(0, "H:/AI REEL")
from src.llm.client import KiloClient

failures = []


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        failures.append(name)


async def main():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        model = json.loads(request.content.decode())["model"]
        seen.append(model)
        if model == "m1":
            return httpx.Response(503, json={"error": "overloaded"})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "second-wins"}}],
            "usage": {"total_tokens": 5}})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    kilo = KiloClient(api_key="k", model="m1,m2")
    with patch.object(httpx, "AsyncClient",
                      lambda **kw: orig(transport=transport)):
        resp = await kilo.complete("hi")
    check("rolls to second model", resp.content == "second-wins"
          and seen == ["m1", "m2"] and resp.model == "kilo:m2")

    # all fail -> raises
    def handler_all(request):
        return httpx.Response(503, json={"error": "busy"})
    kilo2 = KiloClient(api_key="k", model="m1,m2")
    with patch.object(httpx, "AsyncClient",
                      lambda **kw: orig(transport=httpx.MockTransport(handler_all))):
        try:
            await kilo2.complete("hi")
            check("all-fail raises", False)
        except RuntimeError:
            check("all-fail raises", True)

asyncio.run(main())
print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ROLLOVER CHECKS PASSED")
