"""Response cache under the repo's data/cache folder.

One JSON file per request (path plus sorted parameters). Each record carries
its own lifetime, so the caller decides per endpoint:

  NEVER    do not cache (account usage, the key check)
  FOREVER  reference values, and statistics over a range the archive has
           finished loading (a settled race never changes)
  seconds  anything that can still move (open-ended ranges, coverage)
"""

import hashlib
import json
import os
import shutil
import time
import urllib.parse

NEVER = 0
FOREVER = -1
HOUR = 3600
DAY = 86400


class Cache:
    def __init__(self, root):
        self.root = root

    def _file(self, path, params):
        key = path + "?" + urllib.parse.urlencode(sorted((params or {}).items()))
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return os.path.join(self.root, digest[:2], digest + ".json")

    def get(self, path, params):
        try:
            with open(self._file(path, params), encoding="utf-8") as fh:
                record = json.load(fh)
        except (OSError, ValueError):
            return None
        ttl = record.get("ttl", 0)
        if ttl != FOREVER and time.time() - record.get("saved", 0) > ttl:
            return None
        return record.get("envelope")

    def put(self, path, params, envelope, ttl):
        if ttl == NEVER:
            return
        target = self._file(path, params)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        record = {
            "saved": time.time(),
            "ttl": ttl,
            "path": path,
            "params": params or {},
            "envelope": envelope,
        }
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh, separators=(",", ":"))
        os.replace(tmp, target)

    def usage(self):
        files = 0
        size = 0
        for base, _dirs, names in os.walk(self.root):
            for name in names:
                if name.endswith(".json"):
                    files += 1
                    size += os.path.getsize(os.path.join(base, name))
        return files, size

    def clear(self):
        if os.path.isdir(self.root):
            shutil.rmtree(self.root)
