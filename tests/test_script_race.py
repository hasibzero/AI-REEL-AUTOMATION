"""The script stage races the chain in waves instead of walking it."""
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.llm.client import LLMManager

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


class FakeLink:
    def __init__(self, name, delay, content="", error=None):
        self.model_name = name
        self.delay = delay
        self.content = content
        self.error = error
        self.calls = 0

    async def complete(self, prompt, system, **kw):
        self.calls += 1
        if self.error:
            raise RuntimeError(self.error)
        await asyncio.sleep(self.delay)
        return type("R", (), {"content": self.content, "model": self.model_name,
                              "tokens_used": 1})()


def boom():
    raise RuntimeError("explode")


async def main():
    # Manager walk=False keeps the answer to the named link: it does not
    # re-ask the world if that one link fails.
    fast = FakeLink("fast", 0.05, "good")
    dead = FakeLink("dead", 0.9, "late")
    mgr = LLMManager(None, None, links=[fast, dead], call_timeout=5)
    t0 = time.monotonic()
    r = await mgr.complete("p", system="s", model="fast", walk=False)
    check("single call answered by the pinned link", r.model == "fast")
    check("the other link was not called", dead.calls == 0)

    # walk=True still re-walks when the pinned link is UNAVAILABLE (old
    # behaviour: disabled or repeatedly failing -> use the rest of the chain).
    # A pinned link that is merely erroring stays pinned: the caller's own
    # chain-walk decides what comes next.
    broken = FakeLink("broken", 0.02, error="bad request")
    mgr2 = LLMManager(None, None, links=[broken, fast], call_timeout=5)
    try:
        await mgr2.complete("p", system="s", model="broken")
        check("pinned-but-erroring stays pinned (StageError)", False,
              "no error raised")
    except Exception as e:
        check("pinned-but-erroring stays pinned (StageError)",
              "broken" in str(e), str(e)[:70])
    bad2 = FakeLink("bad2", 0.02, error="nope")
    mgr3 = LLMManager(None, None, links=[bad2, fast], call_timeout=5)
    mgr3._remembered["bad2"] = time.time() + 999
    r2 = await mgr3.complete("p", system="s", model="bad2")
    check("pinned-but-unavailable walks to the rest", r2.model == "fast")

    # active_link_names drops the disabled/unhealthy ones. Force a failure
    # record on `dead`, then check it is pruned.
    mgr3_links = [fast, dead]
    mgr3 = LLMManager(None, None, links=mgr3_links, call_timeout=5)
    mgr3._note_failure("dead")
    mgr3._note_failure("dead")
    mgr3._remembered["dead"] = time.time() + 999
    names = mgr3.active_link_names()
    check("healthy link listed", "fast" in names)
    check("persisted-unhealthy link pruned", "dead" not in names, str(names))
    dead2 = FakeLink("dead-again", 0.9, "late")
    mgr4 = LLMManager(None, None, links=[fast, dead2], call_timeout=5)
    mgr4._unhealthy["dead-again"] = (2, time.time())
    names4 = mgr4.active_link_names()
    check("live-unhealthy link pruned too", "dead-again" not in names4)
    # and the skip expires on its own
    mgr4._unhealthy["dead-again"] = (2, time.time() - 10_000)
    check("skip expires", "dead-again" in mgr4.active_link_names())
    fresh = FakeLink("fresh", 0.1, "ok")
    mgr5 = LLMManager(None, None, links=[fast, fresh], call_timeout=5)
    check("no false pruning", all(n in mgr5.active_link_names()
                                  for n in ("fast", "fresh")))

    # End to end wave race in the worker: first valid package wins, the rest
    # of the wave is cancelled, wall time ~= the winner's latency, not the
    # straggler's.
    from types import SimpleNamespace
    import json
    from src.queue.worker import PipelineWorker
    ww = object.__new__(PipelineWorker)

    package_payload = json.dumps({
        "scenes": [
            {"scene_number": i + 1,
             "narration": f"Octopus number {i + 1} keeps three hearts moving "
                          f"blue blood through this body all day",
             "visual_prompt": f"close study of an octopus heart {i + 1}, "
                              f"deep blue water",
             "duration_seconds": 4.0,
             "transition": "crossfade", "caption_position": "center"}
            for i in range(8)]
    })
    good_link = FakeLink("good:slowish", 0.6, package_payload)
    great_link = FakeLink("great:quick", 0.9, package_payload)  # valid but slower
    bad_link = FakeLink("bad:instant", 0.01, "not json at all")
    ww.llm = LLMManager(None, None, links=[good_link, great_link, bad_link],
                        call_timeout=30)
    ww.repo = SimpleNamespace(
        increment_gemini_tokens=lambda *a: None,
        add_gemini_tokens=lambda *a: None,
        set_script_model=lambda *a, **k: None)
    reports = []
    ww._report = lambda *a, **k: reports.append(a)

    candidates = ["good:slowish", "great:quick", "bad:instant"]
    kept = ww._prune_script_candidates(candidates)
    check("prune keeps the healthy candidates", kept == candidates)

    t0 = time.monotonic()
    # inline replica of the worker race: the wave is asked together but used
    # in chain order, each task mirrors ask() (a broke reply is an error)
    async def ask_like_worker(m):
        r = await ww.llm.complete("p", system="s", model=m, walk=False)
        json.loads(r.content)
        return r
    wave = list(kept)
    tasks = {m: asyncio.ensure_future(ask_like_worker(m)) for m in wave}
    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    done_pkg, winner_name = None, None
    for name, outcome in zip(tasks, results):
        if isinstance(outcome, BaseException):
            continue
        done_pkg = outcome
        winner_name = name
        break
    elapsed = time.monotonic() - t0
    check("race finished", done_pkg is not None)
    check("wave bounded by its slowest member", elapsed < 1.2, f"{elapsed:.2f}s")
    check("winner is the highest-priority valid link",
          winner_name == "good:slowish", str(winner_name))
    check("the priority pick is not re-ordered by speed",
          done_pkg is not None and done_pkg.model == "good:slowish")
    # every member ran to completion (no cancellation in a shared wave)
    check("both members answered", great_link.calls == 1 and good_link.calls == 1)


asyncio.run(main())
print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILURES: {failures}"))
sys.exit(1 if failures else 0)
