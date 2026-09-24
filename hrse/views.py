"""Phase 3 views: holdout (out of sample), draw bias, going and compare.

Each takes the parsed args, like the commands in cli.py.
"""

import datetime

from . import stats, ui
from .api import ApiError
from .cli import (ARCHIVE_START, KINDS, _today, csv_target, footer, get_client, life,
                  need_stats, resolve, signed_pct, window)


def _window_check(data, frm, to):
    """Warn when the API answered for a different range than was asked."""
    win = data.get("window") or {}
    got = (win.get("from"), win.get("to"))
    if got[0] and (got[0] != frm or (got[1] and got[1] < to)):
        ui.warn("Asked for %s to %s; the API answered for %s to %s." % (frm, to, got[0], got[1]))


def _floor(rows, min_runs):
    return [r for r in rows if (r.get("runs") or 0) >= min_runs]


def _ae(row):
    return "" if row is None else stats.ae_text(row)


def _rng(row):
    return "" if row is None else stats.range_text(row)


# ---------------------------------------------------------------- holdout

def holdout(args):
    """Find it on one period, test it on the next. The manual's two-call check."""
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    try:
        split = datetime.date.fromisoformat(args.split)
    except ValueError:
        raise SystemExit("--split is a date, YYYY-MM-DD.")
    frm = args.frm or ARCHIVE_START
    to = args.to or _today().isoformat()
    a_to = (split - datetime.timedelta(days=1)).isoformat()
    b_from = split.isoformat()
    if not (frm <= a_to and b_from <= to):
        raise SystemExit("--split has to fall inside the window (%s to %s)." % (frm, to))

    entity = next(((k, getattr(args, k)) for k in ("trainer", "jockey", "course", "owner") if getattr(args, k, None)), None)
    if entity:
        kind, name = entity
        ident, label = resolve(client, kind, name)
        path = KINDS[kind]["stats"] % ident
        base = {"by": args.by, "min_runs": args.min_runs}
        subject = "%s %s" % (kind, label or ident)
        if args.region:
            ui.warn("--region is ignored for a single %s until the API filters that view by region." % kind)
    else:
        path = "/analysis/angles"
        args.region = None if args.region_all else (args.region or "GB")
        base = {"by": args.by, "region": args.region, "run_type": args.run_type, "going": args.going,
                "field_size": args.field_size, "sp_band": args.sp_band, "min_runs": args.min_runs}
        subject = "every %s%s" % (args.by.replace("_", " "), " in " + args.region if args.region else "")

    with ui.Spinner("Finding: %s to %s" % (frm, a_to)):
        a = client.get(path, dict(base, date_from=frm, date_to=a_to), ttl=life(a_to)).get("data") or {}
    with ui.Spinner("Testing: %s to %s" % (b_from, to)):
        b = client.get(path, dict(base, date_from=b_from, date_to=to), ttl=life(to)).get("data") or {}

    key, a_rows = stats.breakdown(a)
    _k, b_rows = stats.breakdown(b)
    key = key or args.by
    a_rows = _floor(a_rows, args.min_runs)
    b_map = {stats.label_of(r, key): r for r in _floor(b_rows, args.min_runs)}
    testable = [r for r in a_rows if not r.get("low_sample") and r.get("a_e") is not None]
    picked = testable if args.all else [r for r in testable if r.get("significant")]

    ao, bo = a.get("overall") or {}, b.get("overall") or {}
    print()
    ui.panel("Holdout: %s" % subject, [
        ui.kv("Find on", "%s to %s   %s runs, A/E %s" % (frm, a_to, ui.number(ao.get("runs")), _ae(ao))),
        ui.kv("Test on", "%s to %s   %s runs, A/E %s" % (b_from, to, ui.number(bo.get("runs")), _ae(bo))),
        ui.kv("Split by", "%s, at least %d runs a row in each period" % (key.replace("_", " "), args.min_runs)),
        ui.kv("Findings", "%d of %d testable rows were significant in the first period" % (
            sum(1 for r in testable if r.get("significant")), len(testable))),
    ])
    if not picked:
        ui.note("Nothing was significant in the first period, so there is nothing to test. --all tests every row.")
        footer(client)
        return 0

    held = reversed_ = 0
    body = []
    out = []
    ranked = sorted(picked, key=lambda x: -(x.get("a_e") or 0))
    for i, r in enumerate(ranked):
        lab = stats.label_of(r, key)
        br = b_map.get(lab)
        verdict, word = _verdict(r, br)
        held += word == "held"
        reversed_ += word == "reversed"
        if args.top and i >= args.top:
            out.append(dict(r, **{"b_" + k: (br or {}).get(k) for k in ("runs", "a_e", "a_e_range", "significant", "roi_pct")}, verdict=word))
            continue
        body.append([lab, ui.number(r.get("runs")), _ae(r), _rng(r),
                     ui.number(br.get("runs")) if br else "", _ae(br), _rng(br),
                     signed_pct(br.get("roi_pct")) if br else "", verdict])
        out.append(dict(r, **{"b_" + k: (br or {}).get(k) for k in ("runs", "a_e", "a_e_range", "significant", "roi_pct")}, verdict=word))
    ui.table([key.replace("_", " "), "runs", "A/E", "range", "runs", "A/E", "range", "ROI", "second period"],
             body, align="<>>>>>>><", title="First period  |  second period")
    if args.top and len(ranked) > args.top:
        ui.note("Showing %d of %d rows (the count below covers all). --top 0 shows all." % (args.top, len(ranked)))
    n = len(picked)
    ui.note("%d of %d held up out of sample%s. If none were real, about %.1f would hold by chance (2.5%% each, same side)." % (
        held, n, ", %d reversed" % reversed_ if reversed_ else "", n * 0.025))
    if len(b_rows) == 100 or len(stats.breakdown(a)[1]) == 100:
        ui.note("A period returned 100 rows, the API's cap; a row missing from the second period may be outside the busiest 100.")
    target = csv_target(args, "holdout", subject, key, args.split)
    if target:
        stats.write_csv(target, out, key, {"split": args.split})
        ui.ok("CSV: " + target + " (first-period block, with b_ columns for the second)")
    footer(client)
    return 0


def _verdict(a, b):
    if b is None:
        return ui.dim("not in second period"), "missing"
    if b.get("a_e") is None or b.get("low_sample"):
        return ui.dim("too thin to test"), "thin"
    same = (a["a_e"] > 1) == (b["a_e"] > 1)
    if b.get("significant"):
        return (ui.green("held up"), "held") if same else (ui.red("reversed"), "reversed")
    return ("same side, not significant", "faded") if same else (ui.yellow("gone"), "gone")


# ---------------------------------------------------------------- draw

THIRDS = {"low": 0, "middle": 1, "high": 2}


def draw(args):
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    cid, name = resolve(client, "course", args.course)
    frm, to = window(args)
    params = {"distance": args.distance, "going": args.going, "min_runners": args.min_runners,
              "date_from": frm, "date_to": to}
    with ui.Spinner("Reading the draw at %s" % (name or cid)):
        data = client.get("/courses/%s/draw-bias" % cid, params, ttl=life(to)).get("data") or {}
    # Distances match exactly as published: Chester's 5f is "5f 15y". If the
    # asked distance is not one of them and exactly one starts with it, use it.
    avail = data.get("distances_available") or []
    if args.distance and avail and args.distance not in avail:
        near = [d for d in avail if d.split(" ")[0] == args.distance.split(" ")[0]]
        if len(near) == 1:
            ui.note("%s publishes %s as '%s'; using that." % (name or cid, args.distance, near[0]))
            args.distance = near[0]
            params["distance"] = near[0]
            with ui.Spinner("Reading the draw at %s, %s" % (name or cid, near[0])):
                data = client.get("/courses/%s/draw-bias" % cid, params, ttl=life(to)).get("data") or {}
        elif near:
            ui.warn("Distances match exactly as published. %s has %s: pass one with --distance." % (
                name or cid, ", ".join("'%s'" % d for d in near)))
            footer(client)
            return 0
    print()
    head = [ui.kv("Window", "%s to %s" % ((data.get("window") or {}).get("from", frm), (data.get("window") or {}).get("to", to))),
            ui.kv("Distance", data.get("distance") or ui.yellow("all distances together"))]
    if args.going:
        head.append(ui.kv("Going", args.going))
    ui.panel("Draw  %s" % (data.get("course") or name or cid), head)
    _window_check(data, frm, to)
    if not args.distance:
        ui.warn("No --distance: averaging every trip hides a bias that is real at one of them.")
    if data.get("distances_available"):
        ui.note("Distances here: " + ", ".join(data["distances_available"]))
    thirds = sorted(data.get("by_third") or [], key=lambda r: THIRDS.get(r.get("section"), 9))
    if thirds:
        stats.table(thirds, "section", title="By third of the draw", top=0, sort="api", heading="third")
        stats.chance_note(thirds)
    else:
        ui.note("No races with a recorded draw matched.")
    if args.stalls and data.get("by_stall"):
        print()
        stats.table(data["by_stall"], "draw", title="By stall (thin by design: read the thirds)", top=0, sort="natural", heading="stall")
    if data.get("note"):
        ui.note(data["note"])
    target = csv_target(args, "draw", name or cid, args.distance or "all", frm, to)
    if target and thirds:
        ui.ok("CSV: " + stats.write_csv(target, thirds, "section", {"course": name or cid, "distance": args.distance or ""}))
    footer(client)
    return 0


# ---------------------------------------------------------------- going

def going(args):
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    cid, name = resolve(client, "course", args.course)
    frm, to = window(args)
    params = {"run_type": args.run_type, "date_from": frm, "date_to": to}
    with ui.Spinner("Reading the ground at %s" % (name or cid)):
        data = client.get("/courses/%s/going-record" % cid, params, ttl=life(to)).get("data") or {}
        try:
            fav = client.get("/courses/%s/favourites" % cid, params, ttl=life(to)).get("data") or {}
        except ApiError:
            fav = {}
    print()
    ui.panel("Going  %s" % (data.get("course") or name or cid), [
        ui.kv("Window", "%s to %s" % ((data.get("window") or {}).get("from", frm), (data.get("window") or {}).get("to", to))),
        ui.kv("Run type", args.run_type or "all"),
    ])
    _window_check(data, frm, to)
    rows = _floor(data.get("going") or [], args.min_runs)
    if rows:
        stats.table(rows, "going", title="Every runner, by going as published", top=args.top, sort=args.sort)
        stats.chance_note(rows)
        ui.note("Goings are exact strings from the source, so near-duplicates are separate rows.")
    else:
        ui.note("No goings with at least %d runs." % args.min_runs)
    if (fav.get("overall") or {}).get("runs"):
        print()
        ui.panel("Favourites here", stats.block_lines(fav["overall"]))
        if fav.get("note"):
            ui.note(fav["note"])
    target = csv_target(args, "going", name or cid, args.run_type, frm, to)
    if target and rows:
        ui.ok("CSV: " + stats.write_csv(target, rows, "going", {"course": name or cid}))
    footer(client)
    return 0


# ---------------------------------------------------------------- compare

def _overlap(a, b):
    ra, rb = a.get("a_e_range"), b.get("a_e_range")
    if not ra or not rb or a.get("low_sample") or b.get("low_sample"):
        return ui.dim("too thin")
    return "ranges overlap" if ra[0] <= rb[1] and rb[0] <= ra[1] else ui.bold("differ")


def compare(args):
    kind = args.kind
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    ida, na = resolve(client, kind, args.first)
    idb, nb = resolve(client, kind, args.second)
    na, nb = na or ida, nb or idb
    frm, to = window(args)
    params = {"by": args.by, "min_runs": args.min_runs if args.by else None, "date_from": frm, "date_to": to}
    with ui.Spinner("Reading %s and %s" % (na, nb)):
        a = client.get(KINDS[kind]["stats"] % ida, params, ttl=life(to)).get("data") or {}
        b = client.get(KINDS[kind]["stats"] % idb, params, ttl=life(to)).get("data") or {}
    ao, bo = a.get("overall") or {}, b.get("overall") or {}
    print()
    rows = [
        ["Runs", ui.number(ao.get("runs")), ui.number(bo.get("runs"))],
        ["Wins", ui.number(ao.get("first")), ui.number(bo.get("first"))],
        ["Win %", stats.pct(ao.get("win_pct")), stats.pct(bo.get("win_pct"))],
        ["Expected wins", ui.number(ao.get("expected_wins")), ui.number(bo.get("expected_wins"))],
        ["A/E", _ae(ao), _ae(bo)],
        ["95% range", _rng(ao), _rng(bo)],
        ["Level stakes", stats.signed(ao.get("pl_1pt"), 1), stats.signed(bo.get("pl_1pt"), 1)],
        ["ROI", signed_pct(ao.get("roi_pct")), signed_pct(bo.get("roi_pct"))],
        ["Reading", stats.reading(ao), stats.reading(bo)],
    ]
    ui.table(["%s to %s" % (frm, to), na, nb], rows, align="<>>", title="%s against %s" % (na, nb))
    ui.note("A/E: %s. Non-overlapping 95%% ranges is a cautious test; overlap does not prove they are the same." % _overlap(ao, bo))

    if args.by:
        key = a.get("by") or args.by
        amap = {stats.label_of(r, key): r for r in _floor(stats.breakdown(a)[1], args.min_runs)}
        bmap = {stats.label_of(r, key): r for r in _floor(stats.breakdown(b)[1], args.min_runs)}
        both = [k for k in amap if k in bmap]
        if not both:
            ui.note("No %s has at least %d runs for both." % (key.replace("_", " "), args.min_runs))
        else:
            both.sort(key=lambda k: (stats._natural(k) if key in stats.ORDERED else (-(amap[k]["runs"] + bmap[k]["runs"]),)))
            if args.top:
                shown = both[: args.top]
            else:
                shown = both
            body = [[k, ui.number(amap[k].get("runs")), _ae(amap[k]), signed_pct(amap[k].get("roi_pct")),
                     ui.number(bmap[k].get("runs")), _ae(bmap[k]), signed_pct(bmap[k].get("roi_pct")),
                     _overlap(amap[k], bmap[k])] for k in shown]
            print()
            ui.table([key.replace("_", " "), "runs", "A/E", "ROI", "runs", "A/E", "ROI", "A/E ranges"],
                     body, align="<>>>>>><", title="By %s   %s  |  %s" % (key.replace("_", " "), na, nb))
            if args.top and len(both) > args.top:
                ui.note("Showing %d of %d shared rows. --top 0 shows all." % (args.top, len(both)))
            differ = sum(1 for k in both if "differ" in ui.plain(_overlap(amap[k], bmap[k])))
            ui.note("%d of %d shared rows differ; with many rows, a few will by chance." % (differ, len(both)))
            target = csv_target(args, "compare", na, nb, key, frm, to)
            if target:
                out = [dict(amap[k], **{"b_" + f: bmap[k].get(f) for f in ("runs", "a_e", "a_e_range", "roi_pct", "significant")}) for k in both]
                stats.write_csv(target, out, key, {"a": na, "b": nb})
                ui.ok("CSV: " + target + " (first block, with b_ columns for the second)")
    footer(client)
    return 0
