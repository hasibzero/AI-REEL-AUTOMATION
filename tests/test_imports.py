"""Every name a module uses must be bound somewhere it can see.

`os` was restored out of worker.py when the file was rewritten, and the result
was not an ImportError -- the module imported fine, and the NameError only
fired hours later inside a render job. `py_compile` cannot see that, and a
naive "is this name imported" scan is useless, because it flags every loop
variable. So this walks scopes with symtable and asks the real question: is
there a name this code loads that no enclosing scope, import, or builtin
binds?
"""
import builtins
import sys
import symtable
from pathlib import Path

ROOT = Path("H:/AI REEL")
sys.path.insert(0, str(ROOT))

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


MODULES = [
    "src/queue/worker.py",
    "src/db/repository.py",
    "src/video/ffmpeg_builder.py",
    "src/video/pillow_renderer.py",
    "src/video/pillow_spec.py",
    "src/publish/clients.py",
    "src/style_bible/loader.py",
    "src/llm/models.py",
    "src/tts/service.py",
    "src/tts/kokoro_client.py",
    "src/utils/media.py",
    "src/utils/tokens.py",
    "src/utils/config.py",
]


def bound_in(table: symtable.SymbolTable) -> set:
    """Names this scope binds: assignments, imports, params, defs, for/with."""
    out = set()
    for sym in table.get_symbols():
        if sym.is_assigned() or sym.is_imported() or sym.is_parameter():
            out.add(sym.get_name())
    return out


def unresolved(path: Path):
    """Free names no enclosing scope can see, which would raise NameError.

    The chain is passed down rather than walked up, because SymbolTable has
    no parent pointer in this Python.
    """
    top = symtable.symtable(path.read_text(encoding="utf-8"),
                            str(path), "exec")

    def walk(table, inherited: set) -> set:
        visible = inherited | bound_in(table) | set(dir(builtins))
        bad = {s.get_name() for s in table.get_symbols()
               if s.is_referenced()
               and s.get_name() not in visible
               and s.get_name() not in ("self", "cls", "__class__",
                                        "__name__", "__file__")}
        for child in table.get_children():
            bad |= walk(child, visible)
        return bad

    return walk(top, set())


print("=== every name is bound where it is used ===")
for rel in MODULES:
    path = ROOT / rel
    if not path.exists():
        check("{} exists".format(rel), False)
        continue
    try:
        bad = unresolved(path)
    except SyntaxError as e:
        check("{} parses".format(rel), False, str(e))
        continue
    check("{} has no unbound name".format(rel), not bad, str(sorted(bad)))

print("\n=== the regression that started this ===")
w = ROOT / "src/queue/worker.py"
check("worker.py has no unbound name (os was the bug)", not unresolved(w),
      str(sorted(unresolved(w))))
check("worker.py imports os for os.link", "import os" in w.read_text(encoding="utf-8"))
check("worker.py imports subprocess for the shell spawn",
      "import subprocess" in w.read_text(encoding="utf-8"))
check("worker.py imports shutil for the staging copy",
      "import shutil" in w.read_text(encoding="utf-8"))
check("worker.py imports json for the Remotion package",
      "import json" in w.read_text(encoding="utf-8"))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
