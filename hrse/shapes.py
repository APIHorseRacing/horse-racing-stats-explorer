"""Permissive readers for response shapes.

The manual says v1 only ever gains fields, so nothing here rejects a key it
does not recognise. These helpers are used where the exact shape is not yet
pinned down (search results, coverage), and by the probe to write an outline
of every real response.
"""

from . import ui


def find_id(obj, prefix):
    """First string anywhere in obj that starts with an id prefix like 'tr_'."""
    if isinstance(obj, str):
        return obj if obj.startswith(prefix) else None
    if isinstance(obj, dict):
        for value in obj.values():
            hit = find_id(value, prefix)
            if hit:
                return hit
    if isinstance(obj, list):
        for value in obj:
            hit = find_id(value, prefix)
            if hit:
                return hit
    return None


def describe(obj):
    if isinstance(obj, dict):
        return "object, %d keys" % len(obj)
    if isinstance(obj, list):
        return "array of %d" % len(obj)
    if obj is None:
        return "null"
    return type(obj).__name__


def outline(obj, prefix="", out=None, depth=0):
    """Flat lines like 'data[0].a_e: float = 1.04', first list element only."""
    out = [] if out is None else out
    if depth > 8:
        return out
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = "%s.%s" % (prefix, key) if prefix else key
            if isinstance(value, (dict, list)):
                out.append("%s: %s" % (path, describe(value)))
                outline(value, path, out, depth + 1)
            else:
                out.append("%s: %s = %s" % (path, describe(value), _sample(value)))
    elif isinstance(obj, list) and obj:
        outline(obj[0], prefix + "[0]", out, depth + 1)
    return out


def _sample(value):
    text = repr(value)
    return text if len(text) <= 70 else text[:67] + "..."


def _scalar(value):
    return value is None or isinstance(value, (str, int, float, bool))


def record_columns(items, limit=7):
    """Columns for a list of dicts: ids and names first, then other scalars."""
    seen = []
    for item in items[:25]:
        if isinstance(item, dict):
            for key, value in item.items():
                if key not in seen and _scalar(value):
                    seen.append(key)
    first = [k for k in seen if k == "name" or k.endswith("_name")]
    ids = [k for k in seen if k == "id" or k.endswith("_id")]
    rest = [k for k in seen if k not in first and k not in ids]
    return (first + ids + rest)[:limit]


def records_table(items, title=None):
    items = [i for i in items if isinstance(i, dict)]
    if not items:
        ui.note("Nothing came back.")
        return
    cols = record_columns(items)
    rows = []
    for item in items:
        row = []
        for col in cols:
            value = item.get(col)
            row.append(ui.number(value, 2) if isinstance(value, (int, float)) and not isinstance(value, bool) else value)
        rows.append(row)
    align = "".join(">" if all(isinstance(i.get(c), (int, float)) for i in items if i.get(c) is not None) and c not in ("id",) and not c.endswith("_id") else "<" for c in cols)
    ui.table(cols, rows, align=align, title=title)


def scalars(obj, limit=14):
    """Top-level scalar fields of an object as (key, value) pairs."""
    if not isinstance(obj, dict):
        return []
    pairs = [(k, v) for k, v in obj.items() if _scalar(v)]
    return pairs[:limit]
