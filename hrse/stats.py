"""Reading and printing the API's standard statistics block.

Shape, as returned by every statistics endpoint (probe of 2026-09-24):

  runs, priced, first, second, third, fourth,
  win_pct (fraction), top3_pct (fraction), expected_wins,
  a_e, a_e_range [low, high] (95%, Poisson), a_e_beats_market,
  significant, low_sample, pl_1pt (level stakes, units), roi_pct (percent)

A breakdown lives under data[data.by], each row carrying its label under
the same key (a by=course row has "course": "Ascot").
"""

import csv
import os
import re

from . import ui

BLOCK = ["runs", "priced", "first", "second", "third", "fourth", "win_pct", "top3_pct",
         "expected_wins", "a_e", "a_e_range", "a_e_beats_market", "significant",
         "low_sample", "pl_1pt", "roi_pct"]

# Dimensions with a natural order; everything else sorts by runs.
ORDERED = {"sp_band", "field_size", "layoff", "year", "month", "draw", "class", "section", "distance"}


# ---------------------------------------------------------------- formatting

def pct(fraction, places=1):
    if fraction is None:
        return ""
    return ("%." + str(places) + "f%%") % (fraction * 100)


def signed(value, places=1, suffix=""):
    if value is None:
        return ""
    text = ("{:+,." + str(places) + "f}").format(value) + suffix
    if value > 0:
        return ui.green(text)
    if value < 0:
        return ui.red(text)
    return text


def ae_text(row):
    a_e = row.get("a_e")
    if a_e is None:
        return ""
    text = "%.2f" % a_e
    if row.get("low_sample"):
        return ui.dim(text)
    if row.get("significant"):
        return ui.bold(ui.green(text) if a_e > 1 else ui.red(text))
    return text


def range_text(row):
    rng = row.get("a_e_range")
    if not rng:
        return ""
    text = "%.2f-%.2f" % (rng[0], rng[1])
    return ui.dim(text) if row.get("low_sample") else text


def reading(row):
    """Plain words for what the row can and cannot support."""
    if not row.get("runs"):
        return ui.dim("no runs")
    if row.get("a_e") is None:
        return ui.dim("unpriced")
    if row.get("low_sample"):
        return ui.dim("too thin")
    if row.get("significant"):
        return ui.green("beat SP") if row["a_e"] > 1 else ui.red("below SP")
    return "no edge shown"


def reading_long(row):
    if not row.get("runs"):
        return "No runs in this window."
    if row.get("a_e") is None:
        return "No priced runs, so no A/E."
    if row.get("low_sample"):
        return "Too few expected winners to tell anything from A/E."
    lo, hi = row.get("a_e_range") or (None, None)
    if row.get("significant"):
        side = "more" if row["a_e"] > 1 else "less"
        return "Won %s often than SP implied; the 95%% range %.2f-%.2f excludes 1.00." % (side, lo, hi)
    return "The 95%% range %.2f-%.2f includes 1.00: not distinguishable from the market." % (lo, hi)


# ---------------------------------------------------------------- rows

def breakdown(data):
    by = data.get("by")
    rows = data.get(by) if by else None
    return by, rows if isinstance(rows, list) else []


def label_of(row, key):
    value = row.get(key)
    return "(not recorded)" if value is None or value == "" else str(value)


def _natural(label):
    text = str(label).lower()
    if text.startswith("odds-on"):
        return (0.0, text)
    frac = re.search(r"(\d+)/(\d+)", text)
    if frac:
        return (float(frac.group(1)) / float(frac.group(2)), text)
    num = re.search(r"\d+(\.\d+)?", text)
    if num:
        return (float(num.group(0)), text)
    return (float("inf"), text)


def sort_rows(rows, key, sort):
    if sort == "api":
        return list(rows)
    if sort == "natural" or (sort is None and key in ORDERED):
        return sorted(rows, key=lambda r: _natural(label_of(r, key)))
    field = {"runs": "runs", "wins": "first", "a_e": "a_e", "roi": "roi_pct", "pl": "pl_1pt", None: "runs"}[sort]
    return sorted(rows, key=lambda r: (r.get(field) is None, -(r.get(field) or 0)))


# ---------------------------------------------------------------- printing

def block_lines(row, width=16):
    runs = row.get("runs") or 0
    lines = [
        ui.kv("Runs", "%s (%s priced)" % (ui.number(runs), ui.number(row.get("priced") or 0)), width),
        ui.kv("Wins", "%s  %s" % (ui.number(row.get("first") or 0), ui.dim(pct(row.get("win_pct")))), width),
        ui.kv("Placed top 3", pct(row.get("top3_pct")), width),
        ui.kv("Expected wins", ui.number(row.get("expected_wins")), width),
        ui.kv("A/E", "%s  %s" % (ae_text(row), ui.dim("95% " + range_text(row)) if row.get("a_e_range") else ""), width),
        ui.kv("Reading", reading_long(row), width),
        ui.kv("Level stakes", signed(row.get("pl_1pt"), 2, " pts"), width),
        ui.kv("ROI", signed(row.get("roi_pct"), 1, "%"), width),
    ]
    return lines


def whole_fields(rows):
    """True when every row covers entire fields (a course split by going,
    distance or year): one winner and one expected winner per race, so A/E
    is exactly 1.00 by construction and says nothing."""
    priced = [r for r in rows if r.get("runs") and r.get("expected_wins") is not None]
    return len(priced) > 0 and all(abs((r.get("expected_wins") or 0) - (r.get("first") or 0)) < 0.51 for r in priced)


def table(rows, key, title=None, top=25, sort=None, heading=None):
    rows = sort_rows(rows, key, sort)
    whole = whole_fields(rows)
    shown = rows[:top] if top else rows
    body = []
    for r in shown:
        body.append([
            label_of(r, key),
            ui.number(r.get("runs")),
            ui.number(r.get("first")),
            pct(r.get("win_pct")),
            ui.number(r.get("expected_wins")),
            ae_text(r),
            range_text(r),
            signed(r.get("pl_1pt"), 1) if r.get("a_e") is not None else "",
            signed(r.get("roi_pct"), 1, "%"),
            ui.dim("whole fields") if whole else reading(r),
        ])
    ui.table([heading or key.replace("_", " "), "runs", "wins", "win%", "exp", "A/E", "95% range", "P/L pts", "ROI", "reading"],
             body, align="<>>>>>>>><", title=title)
    if top and len(rows) > top:
        ui.note("Showing %d of %d rows. --top 0 shows all, --csv writes all." % (top, len(rows)))
    if whole:
        ui.note("Each row is every runner in whole races, so wins equal expected wins and A/E is 1.00 by construction.")
        ui.note("Read ROI instead: a less negative figure means more of the winners came at long prices.")


def chance_note(rows):
    """The multiple comparisons line the manual asks for."""
    if whole_fields(rows):
        return
    tested = [r for r in rows if not r.get("low_sample") and r.get("a_e") is not None]
    if len(tested) < 2:
        return
    sig = sum(1 for r in tested if r.get("significant"))
    expect = len(tested) * 0.05
    ui.note("%d of %d testable rows are significant at 95%%; about %.1f would be by chance alone." % (sig, len(tested), expect))
    if sig and sig <= expect * 2:
        ui.note("That is close to chance: treat any single standout as a hypothesis, then test it on a later period.")


def write_csv(path, rows, key, extra=None):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    cols = [c for c in BLOCK if c != "a_e_range"]
    more = []
    for r in rows:
        for k in r:
            if k != key and k not in BLOCK and k not in more:
                more.append(k)
    extra = extra or {}

    def cell(v):
        if isinstance(v, list):
            return "-".join("" if x is None else str(x) for x in v)
        return v

    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(list(extra.keys()) + [key] + cols + ["a_e_low", "a_e_high"] + more)
        for r in rows:
            rng = r.get("a_e_range") or [None, None]
            w.writerow(list(extra.values()) + [r.get(key)] + [r.get(c) for c in cols] + list(rng) + [cell(r.get(k)) for k in more])
    return path
