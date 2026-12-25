"""Client for the public Horse Racing API (https://api.apihorseracing.com/v1).

Reads only through the documented public API. Behaviour follows the manual:

- The key goes in the X-API-Key header, never the query string.
- Requests are paced from the plan's per-minute rate with 10% headroom,
  and the client slows down before X-RateLimit-Remaining reaches zero.
- Only rate_limited (after Retry-After) and server_error (once) are retried.
  Plan refusals, not_found and invalid_* are answers, not failures.
- Branches on error.code, never on the message.
"""

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__
from .cache import NEVER

BASE = "https://api.apihorseracing.com/v1"
SITE = "https://apihorseracing.com"
PRICING = SITE + "/pricing"
DOCS = SITE + "/documentation"
USER_AGENT = "horse-racing-stats-explorer/%s (+https://github.com/APIHorseRacing/horse-racing-stats-explorer)" % __version__

# Per-minute rates from the manual's plan table, used until the first
# response tells us the real figure in X-RateLimit-Limit.
PLAN_RATES = {"free": 60, "live": 180, "archive": 90, "complete": 180, "analyst": 240}


class ApiError(Exception):
    def __init__(self, code, message, http=None, body=None, request_id=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http = http
        self.body = body or {}
        self.request_id = request_id

    @property
    def detail(self):
        err = self.body.get("error") if isinstance(self.body, dict) else None
        return err or {}


def _clean(params):
    return {k: v for k, v in (params or {}).items() if v is not None and v != ""}


class Client:
    def __init__(self, key, cache=None, per_minute=60, use_cache=True):
        self.key = key
        self.cache = cache
        self.use_cache = use_cache
        self.per_minute = per_minute
        self._last = 0.0
        self.network = 0
        self.cached = 0
        self.last_headers = {}
        self.last_status = None
        self.last_ms = 0

    def set_rate(self, per_minute):
        if per_minute and per_minute > 0:
            self.per_minute = per_minute

    @property
    def gap(self):
        return 60.0 / self.per_minute * 1.1

    def url(self, path, params=None):
        query = urllib.parse.urlencode(_clean(params))
        return BASE + path + ("?" + query if query else "")

    def get(self, path, params=None, ttl=NEVER):
        params = _clean(params)
        if ttl != NEVER and self.use_cache and self.cache:
            hit = self.cache.get(path, params)
            if hit is not None:
                self.cached += 1
                return hit
        envelope = self._fetch(path, params)
        if ttl != NEVER and self.cache:
            self.cache.put(path, params, envelope, ttl)
        return envelope

    def pages(self, path, params=None, ttl=NEVER, max_pages=50):
        """Walks a cursor-paginated list. Loops on has_more, never on page size."""
        cursor = None
        for _ in range(max_pages):
            p = dict(params or {})
            if cursor:
                p["cursor"] = cursor
            envelope = self.get(path, p, ttl)
            yield envelope
            meta = envelope.get("meta") or {}
            cursor = meta.get("next_cursor")
            if not meta.get("has_more") or not cursor:
                break

    def _pace(self):
        wait = self._last + self.gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _fetch(self, path, params, attempt=0):
        self._pace()
        request = urllib.request.Request(
            self.url(path, params),
            headers={"X-API-Key": self.key, "Accept": "application/json", "User-Agent": USER_AGENT},
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=90) as resp:
                status = resp.status
                headers = {k.lower(): v for k, v in resp.headers.items()}
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
            raw = exc.read()
        except (OSError, http.client.HTTPException) as exc:  # no connection, or one that stopped part way
            self._last = time.monotonic()
            raise ApiError("network", "Could not reach the API: %s" % getattr(exc, "reason", exc))

        self._last = time.monotonic()
        self.last_ms = int((self._last - started) * 1000)
        self.network += 1
        self.last_status = status
        self.last_headers = headers

        limit = headers.get("x-ratelimit-limit", "")
        if limit.isdigit():
            self.set_rate(int(limit))

        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            body = {}
        error = body.get("error") if isinstance(body, dict) else None

        if status >= 400 or error:
            error = error or {}
            code = error.get("code") or "http_%s" % status
            if code == "rate_limited" and attempt < 3:
                retry = headers.get("retry-after", "5")
                time.sleep(max(1, int(retry) if retry.isdigit() else 5))
                return self._fetch(path, params, attempt + 1)
            if code == "server_error" and attempt < 1:
                time.sleep(3)
                return self._fetch(path, params, attempt + 1)
            raise ApiError(
                code,
                error.get("message") or "HTTP %s" % status,
                status,
                body,
                error.get("request_id") or headers.get("x-request-id"),
            )

        # Slow down before the minute runs out, rather than sprinting into a 429.
        remaining = headers.get("x-ratelimit-remaining", "")
        reset = headers.get("x-ratelimit-reset", "")
        if remaining.isdigit() and int(remaining) <= 2 and reset.isdigit():
            wait = int(reset) - time.time()
            if 0 < wait <= 65:
                time.sleep(wait + 0.5)

        return body if isinstance(body, dict) else {"data": body}
