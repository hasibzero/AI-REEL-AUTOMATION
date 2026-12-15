"""Which stage failures get a second attempt, and which are bugs.

The point of this test is not that errors happen -- an LLM gateway and a GPU
renderer will always have a bad minute -- but that a stage failure must not
end a topic, and that a genuine bug must not be hidden behind three retries.

Usage: venv\Scripts\python.exe -u tests\test_stage_resilience.py
"""
import ast
import asyncio
import glob
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.queue.resilience import (  # noqa: E402
    StageError,
    dependency_down,
    is_transient,
    retry_delay,
    wrap,
)

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


# ---------------------------------------------------------------------------
# Transient: worth another attempt
TRANSIENT = [
    ConnectionRefusedError("All connection attempts failed"),
    ConnectionResetError("connection reset by peer"),
    TimeoutError("ComfyUI generation timeout after 600s"),
    RuntimeError("Groq API error 429: rate_limit_exceeded"),
    RuntimeError("Groq API error 503: service unavailable"),
    OSError("All connection attempts failed"),
    RuntimeError("LLM did not return a JSON object"),
    RuntimeError("LLM returned an empty response"),
    RuntimeError("ComfyUI generation timeout after 600s"),
    FileNotFoundError("No output images in ComfyUI history for abc123"),
    RuntimeError("CUDA out of memory"),
]
for exc in TRANSIENT:
    check(f"retries {type(exc).__name__}: {str(exc)[:44]!r}",
          is_transient(exc))

# ---------------------------------------------------------------------------
# Permanent: another attempt produces the same failure, so surface it
PERMANENT = [
    ValueError("Topic 123e4567 not found"),
    ValueError("Publication 99 not found"),
    RuntimeError("No connected tiktok channel; connect it on the Channels page first"),
    RuntimeError("Blocked by platform rules: banned"),
    FileNotFoundError(
        "No font file for family 'Comic Neue' in C:/fonts. "
        "Install a '<Family>-Bold.ttf' there or set FONTS_DIR."),
    TypeError("PipelineWorker._final_filename() takes 2 positional arguments but 3 were given"),
    NameError("name 'still_off_script' is not defined"),
    AttributeError("'dict' object has no attribute 'message'"),
    KeyError("scenes"),
    RuntimeError("One-call script did not meet the brief from llama3.1:8b: "
                  "scenes [5] have image prompts unrelated to their line."),
    FileNotFoundError("C:/fonts/JetBrains-Bold.ttf"),
]
for exc in PERMANENT:
    check(f"does not retry {type(exc).__name__}: {str(exc)[:44]!r}",
          not is_transient(exc))

# A StageError decides for itself, whatever its text says.
check("StageError(transient=False) wins over a timeout-looking message",
      not is_transient(StageError("generate_tts failed: connection refused",
                                  transient=False)))
check("StageError(transient=True) wins over a bug-looking message",
      is_transient(StageError("render_video failed: is not defined",
                              transient=True)))

# An error we have never seen is retried: the cost of a wasted attempt is
# small next to losing a half-finished topic.
check("unknown errors are retried", is_transient(RuntimeError("something new")))
check("KeyboardInterrupt is not retried", not is_transient(KeyboardInterrupt()))

# ---------------------------------------------------------------------------
# Backoff grows, is capped, and is jittered so jobs do not retry in lockstep
d1, d2, d3 = retry_delay(1), retry_delay(2), retry_delay(3)
check("delay grows", d1 < d2 < d3, f"{d1} {d2} {d3}")
check("delay stays under the cap", retry_delay(12) <= 90 * 1.25, retry_delay(12))
spread = {retry_delay(1) for _ in range(12)}
check("delay is jittered", len(spread) > 1, f"{sorted(spread)}")

# ---------------------------------------------------------------------------
# wrap() keeps the classification and adds the stage name
w = wrap("generate_images", ConnectionRefusedError("All connection attempts failed"))
check("wrap keeps transient", w.transient, w)
check("wrap names the stage", "generate_images" in str(w), w)
check("wrap keeps advice", wrap("script", StageError("x", transient=False,
                                                      advice="pin a model")).advice
      == "pin a model")

# ---------------------------------------------------------------------------
# The health gate answers, and only complains about what is actually down
down = asyncio.run(dependency_down("generate_images"))
check("dependency_down returns a name or None",
      down is None or down in ("ComfyUI", "Ollama"), down)
# A stage that needs neither service must not be gated by one being down.
check("a TTS stage is not gated by ComfyUI",
      asyncio.run(dependency_down("generate_tts")) in (None, "Ollama"))

# ---------------------------------------------------------------------------
# The actual bug that started this: a method missing @staticmethod is called
# as self.m(a, b), so self silently arrives as a third argument.
bad = []
for path in glob.glob(str(ROOT / "src/**/*.py"), recursive=True):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), path)
    for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        for fn in cls.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            decs = [d.id if isinstance(d, ast.Name) else getattr(d, "attr", "")
                    for d in fn.decorator_list]
            args = [a.arg for a in fn.args.args]
            if args and args[0] not in ("self", "cls") and "staticmethod" not in decs:
                bad.append(f"{Path(path).name}:{fn.lineno} {cls.name}.{fn.name}")
check("no instance method is missing @staticmethod", not bad, bad)

# And the one that broke, resolved and called both ways.
from src.queue.worker import PipelineWorker  # noqa: E402


class _T:
    id = "abc12345-0000-0000-0000-000000000000"
    topic_text = "Why octopuses have three hearts"
    niche = "science"


worker = PipelineWorker.__new__(PipelineWorker)
check("_final_filename called directly", PipelineWorker._final_filename(_T(), "tiktok"))
check("_final_filename called on an instance", worker._final_filename(_T(), "tiktok"))
check("_final_filename includes the platform",
      worker._final_filename(_T(), "youtube").endswith("- youtube - abc12345.mp4"))

# ---------------------------------------------------------------------------
# The worker actually retries, and stops when it should.
worker_src = (ROOT / "src/queue/worker.py").read_text(encoding="utf-8")
check("worker retries inside the job", "_requeue_for_retry" in worker_src)
check("retry respects max_attempts", "attempt < max_attempts" in worker_src)
check("worker waits for a downed service", "dependency_down" in worker_src)
check("a retry shifts the image seed",
      "seed_nonce" in worker_src)
check("the topic's status says it is retrying", "_note_retry" in worker_src)
check("fail_job is reached only after retries",
      worker_src.index("_requeue_for_retry") < worker_src.index("self.queue.fail_job"))

# An ffmpeg failure must report the line that says why, not the log's tail.
ff = (ROOT / "src/video/ffmpeg_builder.py").read_text(encoding="utf-8")
check("ffmpeg reports the error lines", "_ffmpeg_error" in ff)
check("ffmpeg no longer slices the tail", "stderr[-2000:]" not in ff)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL STAGE-RESILIENCE CHECKS PASSED")