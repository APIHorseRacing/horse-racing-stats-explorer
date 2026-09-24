"""Terminal output: colour, boxed panels, aligned tables and a spinner.

Standard library only. Falls back to plain ASCII when the terminal cannot
print Unicode, and to no colour when output is not a terminal or NO_COLOR
is set.
"""

import itertools
import os
import re
import shutil
import sys
import threading
import time

if os.name == "nt":
    os.system("")  # turns on ANSI escape handling in Windows 10+ consoles

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _is_tty(stream):
    return hasattr(stream, "isatty") and stream.isatty()


def _wants_color():
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return _is_tty(sys.stdout)


def _unicode_ok():
    enc = (getattr(sys.stdout, "encoding", None) or "").lower()
    return "utf" in enc


COLOR = _wants_color()
UNICODE = _unicode_ok()


def set_color(on):
    global COLOR
    COLOR = bool(on)


def _style(code):
    def apply(text):
        text = str(text)
        return "\x1b[%sm%s\x1b[0m" % (code, text) if COLOR else text
    return apply


bold = _style("1")
dim = _style("2")
red = _style("31")
green = _style("32")
yellow = _style("33")
blue = _style("34")
magenta = _style("35")
cyan = _style("36")


if UNICODE:
    G = dict(tl="\u256d", tr="\u256e", bl="\u2570", br="\u256f", h="\u2500", v="\u2502",
             lt="\u251c", rt="\u2524", tt="\u252c", bt="\u2534", x="\u253c", ell="\u2026",
             ok="\u2713", bad="\u2717", dot="\u00b7")
    FRAMES = "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"
else:
    G = dict(tl="+", tr="+", bl="+", br="+", h="-", v="|", lt="+", rt="+", tt="+", bt="+",
             x="+", ell="~", ok="OK", bad="X", dot="-")
    FRAMES = "|/-\\"


def term_width():
    return max(60, shutil.get_terminal_size((100, 24)).columns)


def vlen(text):
    return len(_ANSI.sub("", str(text)))


def plain(text):
    return _ANSI.sub("", str(text))


def truncate(text, width):
    text = str(text)
    if vlen(text) <= width:
        return text
    raw = plain(text)
    return raw[: max(0, width - len(G["ell"]))] + G["ell"]


def pad(text, width, align="<"):
    text = str(text)
    gap = width - vlen(text)
    if gap <= 0:
        return text
    if align == ">":
        return " " * gap + text
    if align == "^":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def number(value, places=None):
    """Thousands separators for ints and floats; passes anything else through.
    Floats keep up to four decimals unless places is given."""
    if isinstance(value, bool) or value is None:
        return "" if value is None else str(value)
    if isinstance(value, int):
        return "{:,}".format(value)
    if isinstance(value, float):
        if places is None:
            text = "{:,.4f}".format(value).rstrip("0")
            return text[:-1] if text.endswith(".") else text
        return "{:,.{p}f}".format(value, p=places)
    return str(value)


def panel(title, lines, colour=cyan, width=None):
    """A rounded box with a title in the top border."""
    lines = [str(l) for l in (lines or [""])]
    need = max([vlen(l) for l in lines] + [vlen(title) + 4]) + 4
    width = width or min(max(need, 44), term_width())
    inner = width - 4
    t = " %s " % title
    top = colour(G["tl"] + G["h"]) + bold(t) + colour(G["h"] * max(0, width - 3 - vlen(t)) + G["tr"])
    out = [top]
    for line in lines:
        out.append(colour(G["v"]) + " " + pad(truncate(line, inner), inner) + " " + colour(G["v"]))
    out.append(colour(G["bl"] + G["h"] * (width - 2) + G["br"]))
    print("\n".join(out))


def kv(label, value, width=16):
    return dim(pad(label, width)) + " " + str(value)


def table(headers, rows, align=None, title=None, colour=cyan):
    """Aligned table. align is a string like '<<>>' (one char per column)."""
    headers = [str(h) for h in headers]
    rows = [["" if c is None else str(c) for c in r] for r in rows]
    n = len(headers)
    align = (align or "<" * n).ljust(n, "<")
    widths = [vlen(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r[:n]):
            widths[i] = max(widths[i], vlen(c))

    # Shrink the widest left-aligned column until the table fits the terminal.
    limit = term_width()
    while sum(widths) + 3 * n + 1 > limit:
        candidates = [i for i in range(n) if align[i] == "<" and widths[i] > 10]
        if not candidates:
            break
        i = max(candidates, key=lambda k: widths[k])
        widths[i] -= 1

    def line(l, m, r):
        return colour(l + m.join(G["h"] * (w + 2) for w in widths) + r)

    def row(cells, style=None):
        parts = []
        for i in range(n):
            c = truncate(cells[i] if i < len(cells) else "", widths[i])
            c = pad(c, widths[i], align[i])
            parts.append(" " + (style(c) if style else c) + " ")
        return colour(G["v"]) + colour(G["v"]).join(parts) + colour(G["v"])

    out = []
    if title:
        out.append(bold(title))
    out.append(line(G["tl"], G["tt"], G["tr"]))
    out.append(row(headers, bold))
    out.append(line(G["lt"], G["x"], G["rt"]))
    for r in rows:
        out.append(row(r))
    out.append(line(G["bl"], G["bt"], G["br"]))
    print("\n".join(out))


def note(text):
    print(dim("  " + text))


def ok(text):
    print(green(G["ok"]) + " " + text)


def warn(text):
    print(yellow("!") + " " + text)


def fail(text):
    print(red(G["bad"]) + " " + text)


def _plain():
    """HRSE_PLAIN=1, a dumb terminal or CI: no animation, just one line."""
    return bool(os.environ.get("HRSE_PLAIN") or os.environ.get("CI")) or os.environ.get("TERM", "") == "dumb"


class Spinner:
    """Shows a spinner on stderr while a block runs. Silent when not a terminal."""

    def __init__(self, text):
        self.text = text
        self._stop = threading.Event()
        self._thread = None
        self._live = _is_tty(sys.stderr) and not _plain()
        self._drew = False
        self._said = False

    def update(self, text):
        self.text = text

    def _run(self):
        # Quick calls finish before anything is drawn, so logs stay clean.
        if self._stop.wait(0.35):
            return
        for frame in itertools.cycle(FRAMES):
            if self._stop.is_set():
                break
            self._drew = True
            sys.stderr.write("\r" + cyan(frame) + " " + truncate(self.text, term_width() - 4) + "\x1b[K")
            sys.stderr.flush()
            time.sleep(0.12)

    def __enter__(self):
        if _plain() and not self._said:
            # Captured logs: one line per step, no animation.
            sys.stderr.write(dim("... " + self.text) + "\n")
            sys.stderr.flush()
            self._said = True
        if self._live:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        if self._thread:
            self._stop.set()
            self._thread.join()
            if self._drew:
                sys.stderr.write("\r\x1b[K")
                sys.stderr.flush()
        return False
