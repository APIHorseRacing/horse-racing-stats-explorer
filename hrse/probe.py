"""Records one real response from every endpoint the explorer is built on.

The manual documents every endpoint and parameter but not the exact JSON of
a statistics row, so this writes the real thing to data/probe/ with a shape
outline, then bundles it as data/probe-results.zip. About 37 requests, paced
from your plan's rate. Nothing it saves contains your key.
"""

import json
import os
import time
import zipfile

from . import ui
from .api import ApiError
from .shapes import describe, find_id, outline

# (name, path template, params). {trainer}, {jockey}, {course} and {owner}
# are filled from the search results at the top of the run.
CALLS = [
    ("coverage", "/meta/coverage", {}),
    ("countries", "/countries", {}),
    ("reference", "/reference", {}),
    ("usage", "/account/usage", {"by": "endpoint", "days": 7}),
    ("courses_gb", "/courses", {"region": "GB"}),
    ("search_trainer", "/search", {"q": "{q_trainer}", "type": "trainer", "limit": 5}),
    ("search_jockey", "/search", {"q": "{q_jockey}", "type": "jockey", "limit": 5}),
    ("search_course", "/search", {"q": "{q_course}", "type": "course", "limit": 5}),
    ("search_owner", "/owners/search", {"q": "{q_owner}", "limit": 5}),
    ("trainer", "/trainers/{trainer}", {}),
    ("trainer_stats", "/trainers/{trainer}/stats", {}),
    ("trainer_stats_by_course", "/trainers/{trainer}/stats", {"by": "course", "min_runs": 30}),
    ("trainer_stats_by_year", "/trainers/{trainer}/stats", {"by": "year"}),
    ("trainer_stats_2024_by_sp", "/trainers/{trainer}/stats", {"by": "sp_band", "date_from": "2024-01-01", "date_to": "2024-12-31"}),
    ("trainer_jockeys", "/trainers/{trainer}/jockeys", {"min_runs": 20}),
    ("trainer_courses", "/trainers/{trainer}/courses", {"min_runs": 20}),
    ("trainer_owners", "/trainers/{trainer}/owners", {"min_runs": 20}),
    ("trainer_form", "/trainers/{trainer}/form", {"limit": 5}),
    ("jockey", "/jockeys/{jockey}", {}),
    ("jockey_stats", "/jockeys/{jockey}/stats", {}),
    ("jockey_stats_by_run_type", "/jockeys/{jockey}/stats", {"by": "run_type"}),
    ("jockey_trainers", "/jockeys/{jockey}/trainers", {"min_runs": 20}),
    ("course", "/courses/{course}", {}),
    ("course_stats", "/courses/{course}/stats", {}),
    ("course_stats_by_trainer", "/courses/{course}/stats", {"by": "trainer", "min_runs": 30}),
    ("course_draw_bias_5f", "/courses/{course}/draw-bias", {"distance": "5f"}),
    ("course_favourites", "/courses/{course}/favourites", {}),
    ("course_going_record", "/courses/{course}/going-record", {}),
    ("owner_stats", "/owners/{owner}/stats", {}),
    ("sp_performance_gb", "/market/sp-performance", {"region": "GB"}),
    ("overround_by_field", "/market/overround", {"by": "field_size", "region": "GB"}),
    ("movers_gb", "/market/movers", {"region": "GB"}),
    ("angles_gb_trainers_2024", "/analysis/angles", {"region": "GB", "by": "trainer", "min_runs": 200, "date_from": "2024-01-01"}),
    ("angles_trainer_gb_by_year", "/analysis/angles", {"trainer_id": "{trainer}", "region": "GB", "by": "year"}),
    ("angles_window_clamp", "/analysis/angles", {"by": "region", "date_from": "2010-01-01", "date_to": "2017-06-30"}),
    ("layoff_gb", "/analysis/layoff", {"region": "GB"}),
    ("error_fixed_dimension", "/trainers/{trainer}/stats", {"by": "trainer"}),
]

PREFIX = {"trainer": "tr_", "jockey": "jk_", "course": "cr_", "owner": "ow_"}


def _fill(value, ids):
    if isinstance(value, str) and "{" in value:
        for key, repl in ids.items():
            value = value.replace("{%s}" % key, repl or "")
    return value


def _scrub(obj, key):
    """Belt and braces: the API never echoes the key, but strip it if it did."""
    text = json.dumps(obj)
    return json.loads(text.replace(key, "[key]")) if key and key in text else obj


def run(client, out_dir, zip_path, terms):
    os.makedirs(out_dir, exist_ok=True)
    for name in os.listdir(out_dir):
        if name.endswith(".json") or name.endswith(".txt"):
            os.remove(os.path.join(out_dir, name))

    ids = {"q_" + k: v for k, v in terms.items()}
    for kind in PREFIX:
        ids[kind] = None

    rows = []
    summary = ["Probe run " + time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), ""]
    total = len(CALLS)

    for n, (name, path_t, params_t) in enumerate(CALLS, 1):
        path = _fill(path_t, ids)
        params = {k: _fill(v, ids) for k, v in params_t.items()}
        needs = [k for k in PREFIX if "{%s}" % k in path_t or any("{%s}" % k in str(v) for v in params_t.values())]
        missing = [k for k in needs if not ids.get(k)]
        if missing:
            rows.append([n, name, "", "", ui.yellow("skipped"), "no %s id found" % missing[0]])
            continue

        record = {"name": name, "path": path, "params": params}
        with ui.Spinner("[%d/%d] %s" % (n, total, path)):
            try:
                env = client.get(path, params)
                record.update(http=client.last_status, ok=True, envelope=env)
                shape = describe(env.get("data"))
                note = ""
            except ApiError as exc:
                record.update(http=exc.http, ok=False, error_code=exc.code, envelope=exc.body)
                shape = ui.yellow(exc.code)
                note = exc.message
        record["ms"] = client.last_ms
        record["headers"] = {k: v for k, v in client.last_headers.items() if k.startswith("x-ratelimit") or k in ("x-request-id", "retry-after")}
        record = _scrub(record, client.key)

        # Search results feed the later calls.
        if name.startswith("search_"):
            kind = name.split("_", 1)[1]
            ids[kind] = find_id(record.get("envelope"), PREFIX[kind])
            note = ids[kind] or "no %s id in results" % kind

        with open(os.path.join(out_dir, "%02d_%s.json" % (n, name)), "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, ensure_ascii=False)

        summary.append("=== %02d %s  GET %s %s  http=%s ms=%s" % (n, name, path, json.dumps(params), record.get("http"), record["ms"]))
        summary.extend(outline(record.get("envelope")))
        summary.append("")

        http = record.get("http")
        rows.append([n, name, http, ui.number(record["ms"]), shape, note])

    with open(os.path.join(out_dir, "_outline.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(summary))

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(os.listdir(out_dir)):
            zf.write(os.path.join(out_dir, name), "probe/" + name)

    ui.table(["#", "call", "http", "ms", "data", "note"], rows, align="><>><<", title="Probe results")
    return ids
