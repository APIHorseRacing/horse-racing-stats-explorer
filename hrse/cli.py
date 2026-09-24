"""Command line entry point."""

import argparse
import datetime
import os
import re
import sys

from . import __version__, keystore, stats, ui
from .api import DOCS, PLAN_RATES, PRICING, SITE, ApiError, Client
from .cache import DAY, FOREVER, HOUR, NEVER, Cache
from .shapes import records_table, scalars

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CACHE_DIR = os.path.join(DATA, "cache")
PROBE_DIR = os.path.join(DATA, "probe")
PROBE_ZIP = os.path.join(DATA, "probe-results.zip")
EXPORTS = os.path.join(DATA, "exports")

FREE_KEY = SITE + "/auth/google"
STATS_PLAN = "analyst"


# ---------------------------------------------------------------- key check

def _check(client):
    """The up-front check. /v1/account/usage does not count against quota."""
    env = client.get("/account/usage", {"days": 1}, ttl=NEVER)
    meta = env.get("meta") or {}
    plan = (meta.get("plan") or "").lower()
    if "x-ratelimit-limit" not in client.last_headers and plan in PLAN_RATES:
        client.set_rate(PLAN_RATES[plan])
    return env, meta, plan


def _onboard():
    ui.panel("Horse Racing Stats Explorer", [
        "This tool reads trainer, jockey and course statistics (A/E and",
        "level stakes) from the Horse Racing API.",
        "",
        ui.kv("Free key", FREE_KEY),
        ui.kv("Statistics", "need the Complete + Analyst plan"),
        ui.kv("Pricing", PRICING),
        "",
        ui.dim("The key is checked, then saved to " + keystore.key_file()),
        ui.dim("Set AHR_KEY in the environment instead if you prefer."),
    ])


def get_client(args, quiet=False):
    """Resolves the key, checks it live and returns (client, meta, plan)."""
    cache = Cache(CACHE_DIR)
    key, source = keystore.from_env()
    if not key:
        key = keystore.from_file()
        source = "saved key" if key else None

    for attempt in range(3):
        if not key:
            if not sys.stdin.isatty():
                raise SystemExit("No API key. Set AHR_KEY, or run this once in a terminal to save one.")
            if attempt == 0:
                _onboard()
            key = keystore.prompt()
            source = "prompt"
            if not key:
                raise SystemExit(1)
        client = Client(key, cache, use_cache=not args.no_cache)
        try:
            with ui.Spinner("Checking your key"):
                env, meta, plan = _check(client)
        except ApiError as exc:
            if exc.code == "unauthorized" and source == "prompt":
                ui.fail("That key was not recognised. Check it on your account page and try again.")
                key = None
                continue
            raise
        if source == "prompt":
            path = keystore.save(key)
            ui.ok("Key accepted and saved to " + path)
        if not quiet and plan != STATS_PLAN:
            ui.warn("Your key is on the %s plan. Statistics need Complete + Analyst: %s" % (plan or "unknown", PRICING))
        return client, meta, plan, env
    raise SystemExit(1)


# ---------------------------------------------------------------- errors

def render_error(exc):
    d = exc.detail
    lines = []
    if exc.code == "unauthorized":
        lines = ["The API did not recognise this key.",
                 "If you rotated it, save the new one: python3 explorer.py key --reset"]
    elif exc.code == "upgrade_required":
        lines = ["Your key is valid, but this plan does not reach that endpoint.",
                 ui.kv("Your plan", d.get("your_plan", "")),
                 ui.kv("Reaches on", ", ".join(d.get("reaches_on") or [])),
                 ui.kv("Pricing", PRICING)]
    elif exc.code in ("outside_plan_window", "outside_window"):
        lines = ["That date is outside what your plan reads.",
                 ui.kv("Window", d.get("window", "")),
                 ui.kv("Requested", d.get("requested", ""))]
    elif exc.code == "quota_exceeded":
        lines = ["The monthly allowance is used up. It resets on the first.",
                 "python3 explorer.py status shows the month so far."]
    elif exc.code == "rate_limited":
        lines = ["Still rate limited after waiting as asked. Try again in a minute."]
    elif exc.code == "forbidden":
        lines = ["The account is disabled or the key revoked. This is not a rate limit."]
    elif exc.code == "network":
        lines = [exc.message]
    else:
        lines = [exc.message]
    if exc.request_id:
        lines += ["", ui.dim("request_id " + exc.request_id)]
    ui.panel("API said: " + exc.code, lines, colour=ui.red)


# ---------------------------------------------------------------- dates and cache life

ARCHIVE_START = "2017-01-01"


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date()


def window(args):
    """Explicit dates on every stats call. Without them the API quietly uses
    the last twelve months, which is not what a career view should show."""
    to = args.to or _today().isoformat()
    if args.frm:
        frm = args.frm
    elif args.last:
        m = re.fullmatch(r"(\d+)([dmy])", args.last.strip().lower())
        if not m:
            raise SystemExit("--last takes a number and d, m or y, e.g. 90d, 12m, 3y.")
        n, unit = int(m.group(1)), m.group(2)
        days = n * {"d": 1, "m": 30.44, "y": 365.25}[unit]
        frm = (datetime.date.fromisoformat(to) - datetime.timedelta(days=int(days))).isoformat()
    else:
        frm = ARCHIVE_START
    for d in (frm, to):
        try:
            datetime.date.fromisoformat(d)
        except ValueError:
            raise SystemExit("Dates are YYYY-MM-DD: %s" % d)
    return frm, to


def life(date_to):
    """A range that ended a few days ago is settled: cache it for good.
    Anything reaching the present can still move, so six hours."""
    try:
        ended = datetime.date.fromisoformat(date_to)
    except ValueError:
        return 6 * HOUR
    return FOREVER if ended < _today() - datetime.timedelta(days=3) else 6 * HOUR


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40] or "x"


def csv_target(args, *parts):
    if args.csv is None:
        return None
    if args.csv:
        return args.csv
    return os.path.join(EXPORTS, "-".join(slug(p) for p in parts if p) + ".csv")


# ---------------------------------------------------------------- name resolution

KINDS = {
    "trainer": {"prefix": "tr_", "search": "/trainers/search", "one": "/trainers/%s", "stats": "/trainers/%s/stats"},
    "jockey": {"prefix": "jk_", "search": "/jockeys/search", "one": "/jockeys/%s", "stats": "/jockeys/%s/stats"},
    "owner": {"prefix": "ow_", "search": "/owners/search", "one": "/owners/%s", "stats": "/owners/%s/stats"},
    "course": {"prefix": "cr_", "search": None, "one": "/courses/%s", "stats": "/courses/%s/stats"},
}

DIMS = ["course", "region", "run_type", "distance", "going", "surface", "class", "year", "month",
        "draw", "field_size", "layoff", "sp_band", "trainer", "jockey", "owner", "sire"]
FIXED = {"trainer": {"trainer"}, "jockey": {"jockey"}, "owner": {"owner"}, "course": {"course", "region"}}


def _runs(item):
    for k in ("runs", "runners", "rides", "races"):
        if isinstance(item.get(k), int):
            return item[k]
    rec = item.get("record")
    if isinstance(rec, dict) and isinstance(rec.get("runs"), int):
        return rec["runs"]
    return None


def candidates(client, kind, text):
    if kind == "course":
        env = client.get("/courses", ttl=DAY)
        items = [c for c in env.get("data") or [] if text.lower() in (c.get("name") or "").lower()]
    else:
        env = client.get(KINDS[kind]["search"], {"q": text, "limit": 25}, ttl=DAY)
        items = [i for i in env.get("data") or [] if isinstance(i, dict)]
    idkey = kind + "_id"
    items = [i for i in items if i.get(idkey)]
    return sorted(items, key=lambda i: -(_runs(i) or 0)), idkey


def resolve(client, kind, text):
    """Name or id to (id, name). Exact name first, then the busiest match.
    Names are not merged, so the alternatives are shown rather than guessed."""
    if text.startswith(KINDS[kind]["prefix"]):
        return text, None
    if len(text) < 2:
        raise SystemExit("A name needs at least two characters.")
    with ui.Spinner("Looking up %s %s" % (kind, text)):
        items, idkey = candidates(client, kind, text)
    if not items:
        raise SystemExit("No %s matches '%s'. Try: python3 explorer.py find %s --type %s" % (kind, text, text, kind))
    exact = [i for i in items if (i.get("name") or "").lower() == text.lower()]
    pick = (exact or items)[0]
    others = [i for i in items if i is not pick][:4]
    if others and not exact:
        alt = ", ".join("%s (%s%s)" % (o.get("name"), o.get(idkey), ", %s runs" % ui.number(_runs(o)) if _runs(o) is not None else "") for o in others)
        ui.note("Matched '%s' to %s (%s). Others: %s" % (text, pick.get("name"), pick.get(idkey), alt))
        ui.note("Pass an id to choose another, e.g. python3 explorer.py %s %s" % (kind, others[0].get(idkey)))
    return pick.get(idkey), pick.get("name")


# ---------------------------------------------------------------- shared views

def market_baseline(client, frm, to, region=None):
    """What backing every priced runner returned over the same window."""
    try:
        env = client.get("/market/sp-performance", {"date_from": frm, "date_to": to, "region": region}, ttl=life(to))
        return (env.get("data") or {}).get("overall") or {}
    except ApiError:
        return {}


def baseline_line(base, region):
    if not base.get("runs"):
        return None
    return ui.kv("Market baseline", "every priced runner%s in the window: A/E %.2f, ROI %s" % (
        " in " + region if region else "", base.get("a_e") or 0, signed_pct(base.get("roi_pct"))))


def signed_pct(v):
    return stats.signed(v, 1, "%")


def run_type_note(client, by):
    if by != "run_type":
        return
    try:
        ref = client.get("/reference", ttl=DAY).get("data") or {}
        cov = client.get("/meta/coverage", ttl=HOUR).get("data") or {}
        typed = sum(r.get("races") or 0 for r in ref.get("run_types") or [])
        total = cov.get("races") or 0
        if total:
            ui.note("run_type is recorded on %s of %s races (%s, from /v1/reference), so most runs sit under (not recorded)."
                    % (ui.number(typed), ui.number(total), stats.pct(typed / total, 0)))
    except ApiError:
        pass


# ---------------------------------------------------------------- entity command

def cmd_entity(args):
    kind = args.command
    if args.by and args.by in FIXED[kind]:
        raise SystemExit("A %s cannot be split by %s: it is the same for every row." % (kind, args.by))
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    ident, name = resolve(client, kind, args.name)
    frm, to = window(args)
    ttl = life(to)
    note = None

    with ui.Spinner("Reading %s %s" % (kind, name or ident)):
        try:
            record = (client.get(KINDS[kind]["one"] % ident, ttl=DAY).get("data") or {})
        except ApiError as exc:
            if exc.code == "not_found":
                raise SystemExit("Nothing has the id %s." % ident)
            raise
        name = name or record.get("name")
        params = {"date_from": frm, "date_to": to, "by": args.by, "min_runs": args.min_runs if args.by else None}
        if args.region:
            data, note = region_view(client, kind, ident, args, frm, to, ttl)
        else:
            data = client.get(KINDS[kind]["stats"] % ident, params, ttl=ttl).get("data") or {}
        base = market_baseline(client, frm, to, args.region)

    overall = data.get("overall") or {}
    win = data.get("window") or {}
    rec = record.get("record") or {}
    head = [
        ui.kv("Id", ident),
        ui.kv("Window", "%s to %s%s" % (win.get("from", frm), win.get("to", to), "   " + ui.dim(win["note"]) if win.get("note") else "")),
    ]
    if args.region:
        head.append(ui.kv("Region", args.region))
    if rec.get("first_run") or rec.get("last_run"):
        # The record endpoint reads a recent window, not the whole career, so
        # label it by what its dates show rather than calling it the archive.
        recent = False
        try:
            recent = datetime.date.fromisoformat(rec.get("first_run") or "") > _today() - datetime.timedelta(days=400)
        except ValueError:
            pass
        head.append(ui.kv("Recent record" if recent else "In the archive", "%s to %s, %s runs%s" % (
            rec.get("first_run") or "?", rec.get("last_run") or "?", ui.number(rec.get("runs") or 0),
            ", %s horses" % ui.number(rec["horses"]) if rec.get("horses") else "")))
    if kind == "course" and record.get("region"):
        head.append(ui.kv("Region", "%s, %s races since %s" % (record.get("region"), ui.number(record.get("races")), record.get("first_meeting"))))
    print()
    ui.panel("%s  %s" % (kind.capitalize(), name or ident), head + [""] + stats.block_lines(overall) + [x for x in [baseline_line(base, args.region)] if x])
    if note:
        ui.warn(note)
    if data.get("note"):
        ui.note(data["note"])

    by, rows = stats.breakdown(data)
    rows = [r for r in rows if (r.get("runs") or 0) >= args.min_runs]
    if args.by and by:
        print()
        if not rows:
            ui.note("No rows with at least %d runs." % args.min_runs)
        else:
            stats.table(rows, by, title="By %s  (min %d runs)" % (by.replace("_", " "), args.min_runs), top=args.top, sort=args.sort)
            stats.chance_note(rows)
            run_type_note(client, by)
            cap_note(rows)
        target = csv_target(args, kind, name or ident, by, frm, to)
        if target and rows:
            ui.ok("CSV: " + stats.write_csv(target, rows, by, {kind: name or ident, "date_from": frm, "date_to": to}))
    elif args.csv is not None:
        ui.note("--csv writes a breakdown. Add --by, e.g. --by course.")
    footer(client)
    return 0


def region_view(client, kind, ident, args, frm, to, ttl):
    """Region filtering. The angles endpoint takes trainer_id, jockey_id and
    course_id with a region; if the response's filters do not echo the id,
    the API ignored it, so fall back to the by=region row and say so."""
    idkey = kind + "_id"
    if kind != "owner":
        env = client.get("/analysis/angles", {idkey: ident, "region": args.region, "by": args.by,
                                               "min_runs": args.min_runs if args.by else None,
                                               "date_from": frm, "date_to": to}, ttl=ttl)
        data = env.get("data") or {}
        if idkey in (data.get("filters") or {}):
            return data, None
    env = client.get(KINDS[kind]["stats"] % ident, {"by": "region", "date_from": frm, "date_to": to}, ttl=ttl)
    rows = (env.get("data") or {}).get("region") or []
    row = next((r for r in rows if str(r.get("region", "")).upper() == args.region.upper()), None)
    data = {"window": (env.get("data") or {}).get("window"), "overall": row or {}}
    msg = "The API does not yet filter this view by region, so this is the %s row of the by=region split" % args.region
    if args.by:
        msg += "; --by is not available together with --region until it does"
    return data, msg + "."


def cap_note(rows):
    if len(rows) == 100:
        ui.note("The API returns at most 100 rows, busiest first. Rankings here are within those 100.")


def need_stats(plan):
    if plan != STATS_PLAN:
        ui.panel("Statistics need Complete + Analyst", [
            "Your key is on the %s plan. A/E, level stakes and every breakdown" % (plan or "unknown"),
            "come from the statistics endpoints, which only Complete + Analyst reads.",
            ui.kv("Pricing", PRICING)], colour=ui.yellow)
        raise SystemExit(1)


def footer(client):
    ui.note("%d requests, %d from cache. Data as of the latest sync; A/E is at starting price." % (client.network + client.cached, client.cached))


# ---------------------------------------------------------------- leaders

def cmd_leaders(args):
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    frm, to = window(args)
    params = {"by": args.dimension, "region": args.region, "run_type": args.run_type, "going": args.going,
              "field_size": args.field_size, "sp_band": args.sp_band, "min_runs": args.min_runs,
              "date_from": frm, "date_to": to}
    if args.course:
        cid, _n = resolve(client, "course", args.course)
        params["course_id"] = cid
    with ui.Spinner("Ranking %ss" % args.dimension.replace("_", " ")):
        data = client.get("/analysis/angles", params, ttl=life(to)).get("data") or {}
    by, rows = stats.breakdown(data)
    rows = [r for r in rows if (r.get("runs") or 0) >= args.min_runs]
    tested = rows
    if args.significant:
        rows = [r for r in rows if r.get("significant")]
    filters = ", ".join("%s %s" % (k, v) for k, v in (data.get("filters") or {}).items() if k not in ("date_from", "date_to"))
    overall = data.get("overall") or {}
    print()
    ui.panel("Leaders by %s" % args.dimension.replace("_", " "), [
        ui.kv("Window", "%s to %s" % (frm, to)),
        ui.kv("Filters", filters or "none"),
        ui.kv("Population", "%s runs, A/E %s, ROI %s" % (ui.number(overall.get("runs")), "%.2f" % overall["a_e"] if overall.get("a_e") is not None else "-", signed_pct(overall.get("roi_pct")))),
        ui.kv("Floor", "%d runs a row" % args.min_runs),
    ])
    if not rows:
        ui.note("No rows cleared the floor%s." % (" and significance" if args.significant else ""))
        return 0
    stats.table(rows, by, top=args.top, sort=args.sort or "a_e")
    stats.chance_note(tested)
    cap_note(stats.breakdown(data)[1])
    target = csv_target(args, "leaders", args.dimension, args.region, frm, to)
    if target:
        ui.ok("CSV: " + stats.write_csv(target, rows, by, {"date_from": frm, "date_to": to, "filters": filters}))
    footer(client)
    return 0


# ---------------------------------------------------------------- market

MARKET = {
    "sp": ("/market/sp-performance", "sp_band"),
    "movers": ("/market/movers", "by_movement"),
    "layoff": ("/analysis/layoff", "layoff"),
    "overround": ("/market/overround", None),
}


def cmd_market(args):
    client, _meta, plan, _ = get_client(args)
    need_stats(plan)
    frm, to = window(args)
    path, key = MARKET[args.view]
    params = {"region": args.region, "run_type": args.run_type, "date_from": frm, "date_to": to}
    if args.view == "sp":
        params["field_size"] = args.field_size
    if args.view == "overround":
        params = {"region": args.region, "by": args.by or "field_size", "date_from": frm, "date_to": to}
    with ui.Spinner("Reading the market"):
        data = client.get(path, params, ttl=life(to)).get("data") or {}
    print()
    title = {"sp": "What each price band returned", "movers": "Did the money know?", "layoff": "Days since last run",
             "overround": "How fat the books were"}[args.view]
    head = [ui.kv("Window", "%s to %s" % (frm, to)), ui.kv("Region", args.region or "all")]
    if data.get("overall"):
        head += [""] + stats.block_lines(data["overall"])
    ui.panel(title, head)
    if args.view == "overround":
        by = data.get("by") or "field_size"
        rows = sorted(data.get(by) or [], key=lambda r: stats._natural(r.get(by)))
        ui.table([by.replace("_", " "), "races", "mean book", "margin", "tightest", "fattest"],
                 [[r.get(by), ui.number(r.get("races")), "%.1f%%" % r["mean_book"] if r.get("mean_book") else "",
                   "%.1f%%" % r["margin_pct"] if r.get("margin_pct") is not None else "",
                   r.get("tightest"), r.get("fattest")] for r in rows], align="<>>>>>")
        if data.get("excluded"):
            ui.note("Excluded %s races: %s" % (data["excluded"].get("races"), data["excluded"].get("reason")))
    else:
        rows = data.get(key) or []
        label = {"by_movement": "movement"}.get(key, key)
        stats.table(rows, label, top=0, sort="natural" if key != "by_movement" else "runs", heading=label.replace("_", " "))
        stats.chance_note(rows)
        target = csv_target(args, "market", args.view, args.region, frm, to)
        if target:
            ui.ok("CSV: " + stats.write_csv(target, rows, label, {"date_from": frm, "date_to": to, "region": args.region or ""}))
    if data.get("note"):
        ui.note(data["note"])
    footer(client)
    return 0


# ---------------------------------------------------------------- dashboard, status, find

def cmd_dashboard(args):
    client, meta, plan, usage_env = get_client(args)
    usage = usage_env.get("data") or {}
    month = usage.get("this_month") or {}
    ui.panel("Horse Racing Stats Explorer", [
        ui.kv("Plan", ui.green(plan) if plan == STATS_PLAN else ui.yellow(plan or "unknown")),
        ui.kv("Window", meta.get("window", "")),
        ui.kv("Data as of", meta.get("data_as_of", "")),
        ui.kv("This month", "%s of %s requests used" % (ui.number(month.get("requests")), ui.number(month.get("quota"))) if month else "?"),
    ])
    if plan != STATS_PLAN:
        need_stats(plan)
    to = _today().isoformat()
    frm = (_today() - datetime.timedelta(days=365)).isoformat()
    with ui.Spinner("Reading the last twelve months in Britain"):
        sp = client.get("/market/sp-performance", {"region": "GB", "date_from": frm, "date_to": to}, ttl=6 * HOUR).get("data") or {}
        lead = client.get("/analysis/angles", {"region": "GB", "by": "trainer", "min_runs": 150, "date_from": frm, "date_to": to}, ttl=6 * HOUR).get("data") or {}
    print()
    stats.table(sp.get("sp_band") or [], "sp_band", title="GB, last 12 months: what each price band returned", top=0, heading="price band")
    print()
    rows = [r for r in (lead.get("trainer") or []) if not r.get("low_sample")]
    if rows:
        stats.table(rows, "trainer", title="GB, last 12 months: busiest trainers ranked by A/E", top=10, sort="a_e")
        stats.chance_note(rows)
    else:
        ui.note("No trainer rows came back for the last twelve months.")
    print()
    ui.panel("Next", [
        "python3 explorer.py trainer \"P F Nicholls\" --by course",
        "python3 explorer.py jockey \"R L Moore\" --by sp_band --last 3y",
        "python3 explorer.py course Ascot --by trainer --min-runs 50",
        "python3 explorer.py leaders jockey --region IRE --significant",
        "python3 explorer.py market --view movers --region GB",
        "python3 explorer.py holdout --by trainer --split 2024-01-01",
        "python3 explorer.py draw Chester --distance 5f",
        ui.dim("Every command takes --from, --to, --last, --min-runs and --csv. --help lists the rest."),
    ])
    footer(client)
    return 0


def cmd_status(args):
    client, meta, plan, usage_env = get_client(args, quiet=True)
    with ui.Spinner("Reading coverage"):
        cov = client.get("/meta/coverage", ttl=HOUR).get("data") or {}
    usage = usage_env.get("data") or {}
    month = usage.get("this_month") or {}
    ui.panel("Your key", [
        ui.kv("Plan", ui.green(plan) if plan == STATS_PLAN else ui.yellow(plan or "unknown")),
        ui.kv("Window", meta.get("window", "")),
        ui.kv("Data as of", meta.get("data_as_of", "")),
        ui.kv("Rate", "%s a minute, pacing every %.2fs" % (client.per_minute, client.gap)),
        ui.kv("This month", "%s of %s requests (%s)" % (ui.number(month.get("requests")), ui.number(month.get("quota")), stats.pct(month.get("used_pct"), 2)) if month else "?"),
        ui.kv("Today", ui.number((usage.get("today") or {}).get("requests"))),
    ])
    order = cov.get("result_order") or {}
    ui.panel("Archive", [
        ui.kv("From", cov.get("first_race")),
        ui.kv("Races", ui.number(cov.get("races"))),
        ui.kv("Runners", ui.number(cov.get("runners"))),
        ui.kv("Horses", ui.number(cov.get("horses"))),
        ui.kv("Countries", ui.number(cov.get("countries"))),
        ui.kv("Full result", stats.pct(order.get("full_pct"), 0) + " of races carry a full finishing order"),
    ])
    refused = usage.get("refused") or []
    if refused:
        ui.table(["refused endpoint", "reason", "times", "last"], [[r.get("endpoint"), r.get("reason"), r.get("times"), r.get("last")] for r in refused],
                 align="<<><", title="Requests your plan could not reach (last 30 days)")
    files, size = Cache(CACHE_DIR).usage()
    ui.note("Cache: %s responses, %.1f MB in %s" % (ui.number(files), size / 1e6, CACHE_DIR))
    return 0


def cmd_find(args):
    client, _meta, _plan, _ = get_client(args, quiet=True)
    if len(args.query) < 2:
        raise SystemExit("A search needs at least two characters.")
    with ui.Spinner("Searching for " + args.query):
        if args.type in ("trainer", "jockey", "owner", "course"):
            items, idkey = candidates(client, args.type, args.query)
            groups = {args.type: items}
        else:
            env = client.get("/search", {"q": args.query, "type": args.type, "limit": args.limit}, ttl=DAY)
            groups = {}
            for item in env.get("data") or []:
                groups.setdefault(item.get("type") or "result", []).append(item)
    shown = False
    for group, items in groups.items():
        if items:
            records_table(items[: args.limit], title=group)
            shown = True
    if not shown:
        ui.note("Nothing matched " + args.query)
    return 0


def cmd_key(args):
    if args.reset:
        keystore.forget()
        ui.ok("Saved key removed.")
        get_client(args)
        return 0
    key, source = keystore.from_env()
    if key:
        where = "environment variable " + source
    else:
        key = keystore.from_file()
        where = keystore.key_file() if key else "none saved"
    ui.panel("API key", [ui.kv("Key", keystore.mask(key) or ui.yellow("none")), ui.kv("From", where)])
    return 0


def cmd_cache(args):
    cache = Cache(CACHE_DIR)
    if args.clear:
        cache.clear()
        ui.ok("Cache cleared.")
        return 0
    files, size = cache.usage()
    ui.panel("Cache", [ui.kv("Folder", CACHE_DIR), ui.kv("Responses", ui.number(files)),
                       ui.kv("Size", "%.1f MB" % (size / 1e6)),
                       ui.kv("Kept", "for good once a range ended 3+ days ago; 6 hours if it reaches today")])
    return 0


def cmd_probe(args):
    from . import probe
    client, _meta, _plan, _ = get_client(args)
    client.use_cache = False
    terms = {"trainer": args.trainer, "jockey": args.jockey, "course": args.course, "owner": args.owner}
    ui.panel("Probe", [
        "Recording one real response from each endpoint the explorer uses.",
        ui.kv("Samples", "trainer %s, jockey %s, course %s, owner %s" % (args.trainer, args.jockey, args.course, args.owner)),
        ui.kv("Requests", "about %d, paced at %s a minute" % (len(probe.CALLS), client.per_minute)),
        ui.kv("Output", PROBE_ZIP),
    ])
    probe.run(client, PROBE_DIR, PROBE_ZIP, terms)
    ui.ok("Saved %s (%d requests this run)" % (PROBE_ZIP, client.network))
    return 0


# ---------------------------------------------------------------- parser

def _window_args(p):
    g = p.add_argument_group("window")
    g.add_argument("--from", dest="frm", metavar="YYYY-MM-DD", help="start date (default: archive start, 2017-01-01)")
    g.add_argument("--to", metavar="YYYY-MM-DD", help="end date (default: today, UTC)")
    g.add_argument("--last", metavar="N[dmy]", help="a window ending today, e.g. 90d, 12m, 3y")


def _out_args(p, min_runs=30):
    p.add_argument("--min-runs", type=int, default=min_runs, help="drop rows with fewer runs (default %d)" % min_runs)
    p.add_argument("--sort", choices=["runs", "wins", "a_e", "roi", "pl", "natural", "api"], help="row order")
    p.add_argument("--top", type=int, default=25, help="rows to print, 0 for all (CSV always has all)")
    p.add_argument("--csv", nargs="?", const="", metavar="FILE", help="write the rows to CSV (default: data/exports/...)")


def build_parser():
    p = argparse.ArgumentParser(
        prog="explorer.py",
        description="Trainer, jockey, course and owner statistics (A/E, ROI, level stakes) from the Horse Racing API.",
        epilog="Run with no command for the dashboard. Docs: " + DOCS,
    )
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    p.add_argument("--no-color", action="store_true", help="plain output")
    p.add_argument("--no-cache", action="store_true", help="ignore the local cache for this run")
    sub = p.add_subparsers(dest="command")

    for kind in ("trainer", "jockey", "course", "owner"):
        e = sub.add_parser(kind, help="one %s: A/E, level stakes, and any breakdown" % kind)
        e.add_argument("name", help="a name as published, or an id like %s..." % KINDS[kind]["prefix"])
        e.add_argument("--by", choices=[d for d in DIMS if d not in FIXED[kind]], help="split the block one way")
        if kind != "course":
            e.add_argument("--region", help="one jurisdiction, e.g. GB, IRE, FR, USA")
        else:
            e.set_defaults(region=None)
        _window_args(e)
        _out_args(e)

    l = sub.add_parser("leaders", help="rank trainers, jockeys, owners, sires or courses by A/E")
    l.add_argument("dimension", choices=["trainer", "jockey", "owner", "sire", "course"])
    l.add_argument("--region", default="GB", help="jurisdiction (default GB); 'all' for every one")
    l.add_argument("--course", help="within one course")
    l.add_argument("--run-type", choices=["Flat", "Hurdle", "Chase", "NH Flat"])
    l.add_argument("--going", help="one going, exactly as published")
    l.add_argument("--field-size", help="a field size band, e.g. 8-11")
    l.add_argument("--sp-band", help="a price band, e.g. '7/2 to 7/1'")
    l.add_argument("--significant", action="store_true", help="only rows whose 95%% range excludes 1.00")
    _window_args(l)
    _out_args(l, min_runs=200)

    m = sub.add_parser("market", help="the baseline: price bands, movers, layoff, overround")
    m.add_argument("--view", choices=list(MARKET), default="sp")
    m.add_argument("--region", default="GB", help="jurisdiction (default GB); 'all' for every one")
    m.add_argument("--run-type", choices=["Flat", "Hurdle", "Chase", "NH Flat"])
    m.add_argument("--field-size", help="sp view: a field size band")
    m.add_argument("--by", choices=["field_size", "course", "region", "run_type", "class", "year"], help="overround view: split")
    _window_args(m)
    m.add_argument("--csv", nargs="?", const="", metavar="FILE")

    h = sub.add_parser("holdout", help="find patterns before a date, then test them after it")
    h.add_argument("--split", required=True, metavar="YYYY-MM-DD", help="first day of the test period")
    h.add_argument("--by", required=True, choices=DIMS, help="the dimension to split by")
    for kind in ("trainer", "jockey", "course", "owner"):
        h.add_argument("--" + kind, metavar="NAME", help="within one %s instead of the whole population" % kind)
    h.add_argument("--region", help="jurisdiction (default GB for the population); 'all' for every one")
    h.add_argument("--run-type", choices=["Flat", "Hurdle", "Chase", "NH Flat"])
    h.add_argument("--going")
    h.add_argument("--field-size")
    h.add_argument("--sp-band")
    h.add_argument("--all", action="store_true", help="test every row, not only first-period findings")
    h.add_argument("--from", dest="frm", metavar="YYYY-MM-DD", help="start of the first period (default 2017-01-01)")
    h.add_argument("--to", metavar="YYYY-MM-DD", help="end of the test period (default today)")
    h.add_argument("--min-runs", type=int, default=100, help="runs a row needs in each period (default 100)")
    h.add_argument("--top", type=int, default=25, help="rows to print, 0 for all")
    h.add_argument("--csv", nargs="?", const="", metavar="FILE")

    d = sub.add_parser("draw", help="draw bias at a course: low, middle and high thirds")
    d.add_argument("course")
    d.add_argument("--distance", help="one distance as published, e.g. 5f (strongly advised)")
    d.add_argument("--going", help="one going as published")
    d.add_argument("--min-runners", type=int, help="smallest field to include")
    d.add_argument("--stalls", action="store_true", help="also show each stall (thin by design)")
    _window_args(d)
    d.add_argument("--csv", nargs="?", const="", metavar="FILE")

    g = sub.add_parser("going", help="how the ground changes results at a course, plus favourites")
    g.add_argument("course")
    g.add_argument("--run-type", choices=["Flat", "Hurdle", "Chase", "NH Flat"])
    _window_args(g)
    _out_args(g)

    cp = sub.add_parser("compare", help="two trainers, jockeys, courses or owners side by side")
    cp.add_argument("kind", choices=["trainer", "jockey", "course", "owner"])
    cp.add_argument("first")
    cp.add_argument("second")
    cp.add_argument("--by", choices=DIMS, help="also compare row by row")
    _window_args(cp)
    _out_args(cp)

    sub.add_parser("status", help="your plan, quota and archive coverage")

    f = sub.add_parser("find", help="look up a trainer, jockey, course or owner by name")
    f.add_argument("query")
    f.add_argument("--type", choices=["trainer", "jockey", "course", "horse", "owner"])
    f.add_argument("--limit", type=int, default=10)

    k = sub.add_parser("key", help="show where the key comes from, or replace it")
    k.add_argument("--reset", action="store_true", help="forget the saved key and ask again")

    c = sub.add_parser("cache", help="show or clear the local cache")
    c.add_argument("--clear", action="store_true")

    pr = sub.add_parser("probe", help="record raw responses to data/probe-results.zip (for maintainers)")
    pr.add_argument("--trainer", default="P F Nicholls")
    pr.add_argument("--jockey", default="R L Moore")
    pr.add_argument("--course", default="Ascot")
    pr.add_argument("--owner", default="Godolphin")
    return p


COMMANDS = {"trainer": cmd_entity, "jockey": cmd_entity, "course": cmd_entity, "owner": cmd_entity,
            "leaders": cmd_leaders, "market": cmd_market, "status": cmd_status, "find": cmd_find,
            "key": cmd_key, "cache": cmd_cache, "probe": cmd_probe,
            "holdout": lambda a: _view("holdout", a), "draw": lambda a: _view("draw", a),
            "going": lambda a: _view("going", a), "compare": lambda a: _view("compare", a)}


def _view(name, args):
    from . import views
    if name == "compare" and args.by and args.by in FIXED[args.kind]:
        raise SystemExit("A %s cannot be split by %s." % (args.kind, args.by))
    return getattr(views, name)(args)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.no_color:
        ui.set_color(False)
    args.region_all = False
    if getattr(args, "region", None) and args.region.lower() == "all":
        args.region = None
        args.region_all = True
    try:
        return COMMANDS.get(args.command, cmd_dashboard)(args)
    except KeyboardInterrupt:
        print()
        return 130
    except ApiError as exc:
        render_error(exc)
        return 1
