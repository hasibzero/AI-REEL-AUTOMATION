"""Is the site usable on a phone?

Checks the served markup for the things that make a layout work on a small
screen: a drawer instead of a permanent sidebar, a full-width main, and cards
where a table would be too wide. A class name that is present does not mean the
layout works, so the CSS is checked for the rules that actually move things --
the breakpoint, the transform that hides the drawer, and the main offset.

Usage: venv\Scripts\python.exe -u tests\test_responsive_layout.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
SRC = ROOT / "web_ui/frontend/src"

failures = []


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name, extra)
    if not condition:
        failures.append(name)


layout = (SRC / "components/Layout.tsx").read_text(encoding="utf-8")
topics = (SRC / "pages/Topics.tsx").read_text(encoding="utf-8")

# --- the sidebar must not be permanently in the content on a phone
check("the sidebar is not a permanent column at every width",
      "lg:translate-x-0" in layout,
      "hidden below lg via transform")
check("the sidebar starts off-screen on a phone",
      "-translate-x-full" in layout)
check("it slides in when opened",
      re.search(r"open\s*\?\s*'translate-x-0'", layout) is not None,
      "conditional class")
check("main has no left margin below lg",
      re.search(r'className="lg:ml-60', layout) is not None,
      "offset applies from lg up only")

# --- the phone bar
check("there is a phone-only bar", "lg:hidden" in layout)
check("it has a button that opens the drawer",
      "onClick={() => setOpen(true)}" in layout)
check("the button is labelled for a screen reader", "aria-label" in layout)

# --- the drawer closes the way a phone user expects
check("tapping the scrim closes it", "onClick={() => setOpen(false)}" in layout)
check("Escape closes it", "Escape" in layout)
check("it closes on navigation", "useLocation" in layout,
      "otherwise it covers the page you just opened")
check("the page behind it cannot scroll", "body.style.overflow" in layout)

# --- the widest table becomes cards, not a 40px-per-column scroll
check("the topics table is hidden on phones", "hidden md:block" in topics)
check("the phone view is cards", "md:hidden" in topics)
# the card keeps every piece of the row it replaced
cards = topics.split("md:hidden", 1)[1].split("hidden md:block", 1)[0]
for label, needle in (("topic text", "{t.topic_text}"),
                      ("the upload tick", "tickUpload"),
                      ("retry", "retryTopic"),
                      ("delete", "deleteTopic"),
                      ("status", "meta.label"),
                      ("platforms", "PLATFORM_LABEL")):
    check(f"the card keeps {label}", needle in cards)
check("the card renders one row per topic",
      "visible.map" in cards)

# --- the remaining tables can scroll rather than clip
for page in ("Dashboard.tsx", "TopicDetail.tsx", "Topics.tsx"):
    text = (SRC / "pages" / page).read_text(encoding="utf-8")
    if "<table" in text:
        check(f"{page} wraps its table in an scroller", "overflow-x-auto" in text)

# --- headers wrap instead of pushing the page sideways. A row is safe if it
# can wrap (flex-wrap) or if its children are allowed to shrink, because the
# overflow of a justify-between row comes from children refusing to give way.
for page in ("Dashboard.tsx", "Downloads.tsx", "Topics.tsx"):
    text = (SRC / "pages" / page).read_text(encoding="utf-8")
    risky = []
    for m in re.finditer(r'className="([^"]*flex[^"]*justify-between[^"]*)"', text):
        cls = m.group(1)
        row = text[m.end():m.end() + 700]
        can_shed = ("flex-wrap" in cls or "truncate" in row
                    or "shrink-0" in row or "break-words" in row)
        if not can_shed:
            risky.append(cls[:60])
    check(f"{page} has no header row that cannot shrink", not risky, risky[:1])

# --- the content gutter is smaller on a phone than on a desktop
check("the gutter tightens on phones", "px-4 sm:px-6" in layout)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL RESPONSIVE-LAYOUT CHECKS PASSED")