"""acquisition/edgar/client.py: throttled GET for official SEC hosts (pattern of acquisition/v2/http.py and
acquisition/akinda/client.py).

- Only https URLs on ALLOWED_HOSTS; anything else is refused before any network call.
- Descriptive User-Agent on every request; at most one request per MIN_INTERVAL_S.
- 401/403 -> EdgarFatal (never retried; the run stops). 429/5xx/network errors -> retried with RETRY_SLEEPS_S.
- Redirects are never followed; a 3xx, 404 or other status is returned to the caller as a non-200 result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any, Callable
from urllib.parse import urlparse

from acquisition.edgar.contract import (ALLOWED_HOSTS, FATAL_STATUSES, MIN_INTERVAL_S, RETRY_SLEEPS_S, RETRY_STATUSES,
                                        TIMEOUT_S, USER_AGENT)


class EdgarFatal(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class EdgarGuardError(ValueError):
    """A URL outside the pinned SEC hosts was refused before any network call."""


@dataclass
class FetchResult:
    url: str
    status: int | None                 # final HTTP status; None if every attempt failed without a response
    body: bytes | None                 # only for status 200
    attempts: list[dict[str, Any]] = field(default_factory=list)


def check_url(url: str) -> str:
    p = urlparse(url)
    if p.scheme != "https" or p.hostname not in ALLOWED_HOSTS:
        raise EdgarGuardError(f"refusing non-SEC URL: {url}")
    return url


class EdgarClient:
    def __init__(self, *, get: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, min_interval_s: float = MIN_INTERVAL_S,
                 user_agent: str = USER_AGENT) -> None:
        if get is None:
            import requests
            get = requests.get
        self._get, self._sleep, self._clock, self._min = get, sleep, clock, min_interval_s
        self.headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        self._last: float | None = None

    def _throttle(self) -> None:
        if self._last is not None:
            wait = self._min - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def fetch(self, url: str) -> FetchResult:
        check_url(url)
        res = FetchResult(url, None, None)
        for n in range(len(RETRY_SLEEPS_S) + 1):
            if n:
                self._sleep(RETRY_SLEEPS_S[n - 1])
            self._throttle()
            try:
                resp = self._get(url, headers=dict(self.headers), timeout=TIMEOUT_S, allow_redirects=False)
            except OSError as exc:                       # requests' exceptions subclass OSError
                res.attempts.append({"attempt": n + 1, "error": type(exc).__name__})
                continue
            status = int(resp.status_code)
            res.attempts.append({"attempt": n + 1, "status": status})
            if status in FATAL_STATUSES:
                raise EdgarFatal(f"HTTP {status} from {url}", status=status)
            if status in RETRY_STATUSES:
                continue
            res.status = status
            res.body = bytes(resp.content) if status == 200 else None
            return res
        return res
