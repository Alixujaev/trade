"""data/alpaca_history.py: Alpaca historical 1D stock bars -> thesis.market_input.PriceSeries (DATA INGESTION ONLY).

The only module of the thesis/market-input stack that performs network I/O. It reuses:
- acquisition/v2/http.py::HttpClient          bounded retry (429/5xx: 3 retries), 401/403 fatal, injectable `get`
- acquisition/v2/contract.py::DailyBarsConfig URL, feed=sip, timeframe=1Day, sort=asc, limit, currency
- acquisition/v2/sessions.py                  1Day bar label = 00:00 America/New_York of the session date
- thesis/calendar.py::xnys_schedule           expected sessions and their actual close instants (early closes)
- thesis/market_input.py::build_price_series  the snapshot's raw-price component
and the repository's credential convention (.env -> ALPACA_API_KEY / ALPACA_SECRET_KEY, acquisition/v2/stage_r.py).

Request (research default, never changed silently): GET /v2/stocks/bars with symbols=<one symbol>, timeframe=1Day,
feed=sip, adjustment=raw, sort=asc, start=<label of first expected session>, end=<label of the last session that
CLOSED at or before as_of> (Alpaca `end` is inclusive), asof=<New York date of as_of>, limit, currency; pages are
followed through next_page_token until it is absent (bounded by MAX_PAGES; a repeated token is an error).

Nothing is repaired: malformed payloads, duplicate or non-chronological sessions, non-session dates, inconsistent
OHLC and bars after the point-in-time boundary raise typed errors. Missing sessions are listed, never filled.
Corporate actions are NOT applied (see LIMITATIONS).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
import math
import os
from pathlib import Path
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo

import pandas as pd

from acquisition.v2.contract import DailyBarsConfig
from acquisition.v2.http import MAX_PAGES, AlpacaRequestError, HttpClient
from acquisition.v2.sessions import label_for, session_of_label
from thesis.calendar import xnys_schedule
from thesis.market_input import PriceSeries, SnapshotBar, build_price_series
from thesis.model import Bar
from thesis.validation import TICKER_RE, bar_errors

NEW_YORK = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
_BASE = DailyBarsConfig()
ADJUSTMENT_TO_SNAPSHOT = {"raw": "raw", "split": "split_adjusted", "all": "fully_adjusted"}
ALLOWED_FEEDS = ("sip", "iex", "delayed_sip")
LIMITATIONS = (
    "corporate actions are not applied: with adjustment=raw the bars are unadjusted and this adapter performs no "
    "split/dividend normalization; raw prices are not equivalent to adjusted research data",
    "Alpaca `asof` only maps the symbol to the entity it denoted on the boundary date; it does not make bar values "
    "point-in-time: bars are Alpaca's data as of fetched_at, including any later corrections",
    "fetched_at is the retrieval time; the MarketInput contract rejects a snapshot created before fetched_at, so "
    "historical snapshots cannot be back-filled with data retrieved later",
)


# ------------------------------------------------------------------ errors

class AlpacaHistoryError(RuntimeError):
    """Base class; messages never contain credentials."""


class ConfigError(AlpacaHistoryError):
    pass


class AlpacaAuthError(AlpacaHistoryError):
    pass


class AlpacaForbiddenError(AlpacaHistoryError):
    pass


class AlpacaRateLimitError(AlpacaHistoryError):
    pass


class MalformedResponseError(AlpacaHistoryError):
    pass


class PaginationError(AlpacaHistoryError):
    pass


class EmptyDataError(AlpacaHistoryError):
    pass


class BarValidationError(AlpacaHistoryError):
    pass


class DataBoundaryError(AlpacaHistoryError):
    """A request or a returned bar would cross a hard protocol data boundary (fail closed; never truncated)."""


class PointInTimeError(AlpacaHistoryError):
    pass


# ------------------------------------------------------------------ configuration and credentials

@dataclass(frozen=True)
class AlpacaDailyConfig:
    url: str = _BASE.url
    feed: str = _BASE.feed                 # "sip"
    timeframe: str = _BASE.timeframe       # "1Day"
    adjustment: str = "raw"
    sort: str = _BASE.sort                 # "asc"
    limit: int = _BASE.limit
    currency: str = _BASE.currency

    def __post_init__(self):
        if self.timeframe != "1Day":
            raise ConfigError("only timeframe=1Day is supported (MarketInput v1 is 1D)")
        if self.feed not in ALLOWED_FEEDS:
            raise ConfigError(f"feed must be one of {ALLOWED_FEEDS}")
        if self.adjustment not in ADJUSTMENT_TO_SNAPSHOT:
            raise ConfigError(f"adjustment must be one of {tuple(ADJUSTMENT_TO_SNAPSHOT)} (representable in the "
                              f"MarketInput snapshot)")
        if self.sort != "asc":
            raise ConfigError("sort must be asc (chronological order is validated, not repaired)")
        if not isinstance(self.limit, int) or not 1 <= self.limit <= 10000:
            raise ConfigError("limit must be an integer in 1..10000")

    @property
    def source_label(self) -> str:
        return f"alpaca:v2/stocks/bars;feed={self.feed};timeframe={self.timeframe};adjustment={self.adjustment}"


DEFAULT_CONFIG = AlpacaDailyConfig()     # research default: feed=sip, timeframe=1Day, adjustment=raw, sort=asc


@dataclass(frozen=True)
class AlpacaCredentials:
    api_key: str = field(repr=False)
    secret_key: str = field(repr=False)

    def __post_init__(self):
        if not self.api_key or not self.secret_key:
            raise ConfigError("Alpaca credentials are missing")

    def __repr__(self) -> str:
        return "AlpacaCredentials(api_key=***, secret_key=***)"


def credentials_from_env(*, load_dotenv_file: bool = True) -> AlpacaCredentials:
    """Repository convention: optional .env at the repo root, then ALPACA_API_KEY / ALPACA_SECRET_KEY."""
    if load_dotenv_file:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    missing = [n for n in ("ALPACA_API_KEY", "ALPACA_SECRET_KEY") if not os.getenv(n)]
    if missing:
        raise ConfigError(f"environment variables not set: {', '.join(missing)}")
    return AlpacaCredentials(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"])


# ------------------------------------------------------------------ result

@dataclass(frozen=True)
class AlpacaDailyResult:
    price: PriceSeries
    source_timestamps: tuple[tuple[date, str], ...]   # (session, Alpaca `t` exactly as received)
    record: dict[str, Any]                            # request/response metadata, no credentials
    limitations: tuple[str, ...] = LIMITATIONS


# ------------------------------------------------------------------ adapter

def _z(ts: pd.Timestamp) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class AlpacaDailyBars:
    def __init__(self, credentials: AlpacaCredentials, *, config: AlpacaDailyConfig = DEFAULT_CONFIG,
                 get: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 min_interval_s: float = 0.35, max_as_of: datetime | None = None) -> None:
        if not isinstance(credentials, AlpacaCredentials):
            raise ConfigError("credentials must be AlpacaCredentials")
        if max_as_of is not None and (not isinstance(max_as_of, datetime) or max_as_of.utcoffset() is None):
            raise ConfigError("max_as_of must be a timezone-aware datetime")
        self.max_as_of = max_as_of               # hard data boundary (None: legacy, no cap)
        self.config = config
        self._secrets = (credentials.api_key, credentials.secret_key)
        self._clock = clock
        self._statuses: list[int] = []
        if get is None:
            import requests
            get = requests.get
        inner = get

        def recording_get(url, params=None, headers=None, timeout=None):
            resp = inner(url, params=params, headers=headers, timeout=timeout)
            self._statuses.append(int(resp.status_code))
            return resp

        self._http = HttpClient(credentials.api_key, credentials.secret_key, get=recording_get, sleep=sleep,
                                min_interval_s=min_interval_s)

    def __repr__(self) -> str:
        return f"AlpacaDailyBars(config={self.config!r}, credentials=***)"

    def _redact(self, text: str) -> str:
        for s in self._secrets:
            text = text.replace(s, "***")
        return text

    def _get(self, params: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        self._statuses.clear()
        try:
            return self._http.get_json(self.config.url, params)
        except AlpacaRequestError as exc:
            status = exc.status if exc.status is not None else (self._statuses[-1] if self._statuses else None)
            msg = self._redact(f"Alpaca request failed (HTTP {status}): {exc}")
            cls = {401: AlpacaAuthError, 403: AlpacaForbiddenError, 429: AlpacaRateLimitError}.get(status,
                                                                                                AlpacaHistoryError)
            raise cls(msg) from None
        except ValueError as exc:                                   # response body is not JSON
            raise MalformedResponseError(self._redact(f"response is not valid JSON: {exc}")) from None

    def fetch(self, symbol: str, *, first_session: date, as_of: datetime) -> AlpacaDailyResult:
        cfg = self.config
        if not isinstance(symbol, str) or not TICKER_RE.match(symbol):
            raise ConfigError(f"symbol {symbol!r} is not an upper-case US equity symbol (not normalised silently)")
        if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
            raise PointInTimeError("as_of must be a timezone-aware datetime")
        if self.max_as_of is not None and as_of > self.max_as_of:
            raise DataBoundaryError(f"as_of {as_of.isoformat()} is after the hard data boundary "
                                    f"{self.max_as_of.isoformat()}; refused before any request")
        as_of_day = as_of.astimezone(NEW_YORK).date()
        if first_session > as_of_day:
            raise PointInTimeError("first_session is after the as_of boundary")
        sched = [s for s in xnys_schedule(first_session, as_of_day) if s.close_utc <= as_of]
        if not sched:
            raise PointInTimeError("no XNYS session closed between first_session and as_of")
        by_day = {s.session: s for s in sched}
        expected = tuple(s.session for s in sched)
        end_session = expected[-1]
        params = {"symbols": symbol, "timeframe": cfg.timeframe, "start": _z(label_for(expected[0])),
                  "end": _z(label_for(end_session)), "feed": cfg.feed, "adjustment": cfg.adjustment,
                  "asof": as_of_day.isoformat(), "limit": cfg.limit, "sort": cfg.sort, "currency": cfg.currency}
        raw: list[dict] = []
        pages: list[dict] = []
        seen_tokens: set[str] = set()
        token: str | None = None
        for _ in range(MAX_PAGES):
            body, info = self._get(dict(params, page_token=token) if token else params)
            if not isinstance(body, dict) or "bars" not in body:
                raise MalformedResponseError("response has no 'bars' field")
            bars = body["bars"] if body["bars"] is not None else {}
            if not isinstance(bars, dict):
                raise MalformedResponseError("'bars' is not an object keyed by symbol")
            other = sorted(k for k in bars if k != symbol)
            if other:
                raise MalformedResponseError(f"unexpected symbol(s) in response: {other} (requested {symbol})")
            page = bars.get(symbol, [])
            if not isinstance(page, list):
                raise MalformedResponseError(f"bars for {symbol} are not a list")
            raw.extend(page)
            token = body.get("next_page_token")
            if token is not None and not isinstance(token, str):
                raise MalformedResponseError("next_page_token must be a string or absent")
            pages.append({"status": info.get("status"), "request_id": info.get("request_id"), "bars": len(page),
                          "attempts": len(info.get("attempts", [])), "next_page_token_present": bool(token)})
            if not token:
                break
            if token in seen_tokens:
                raise PaginationError("next_page_token repeated; pagination does not progress")
            seen_tokens.add(token)
        else:
            raise PaginationError(f"more than {MAX_PAGES} pages for {symbol}")
        if not raw:
            raise EmptyDataError(f"no bars returned for {symbol} in {expected[0]}..{end_session} (unknown symbol, "
                                 f"no data, or not resolvable as of {as_of_day}); no other symbol is substituted")

        snap_bars: list[SnapshotBar] = []
        stamps: list[tuple[date, str]] = []
        prev: date | None = None
        for i, b in enumerate(raw):
            if not isinstance(b, dict) or any(k not in b for k in ("t", "o", "h", "l", "c", "v")):
                raise MalformedResponseError(f"bar {i} is missing required fields t/o/h/l/c/v")
            if not isinstance(b["t"], str) or not all(_num(b[k]) for k in ("o", "h", "l", "c", "v")):
                raise MalformedResponseError(f"bar {i} has a non-string timestamp or non-numeric OHLCV")
            try:
                day, exact = session_of_label(pd.Timestamp(b["t"]))
            except (ValueError, TypeError) as exc:
                raise MalformedResponseError(f"bar {i} timestamp {b['t']!r} is not parseable") from exc
            if not exact:
                raise MalformedResponseError(f"bar {i} timestamp {b['t']} is not a 1Day session label "
                                             f"(00:00 America/New_York)")
            if day > end_session:
                raise PointInTimeError(f"bar for {day} is after the last session closed at as_of ({end_session})")
            if day not in by_day:
                raise BarValidationError(f"bar {i} date {day} is not an XNYS session inside the requested window")
            if prev is not None and day == prev:
                raise BarValidationError(f"duplicate session {day}")
            if prev is not None and day < prev:
                raise BarValidationError(f"bars are not chronological ({day} after {prev})")
            if self.max_as_of is not None and by_day[day].close_utc > self.max_as_of:
                raise DataBoundaryError(f"bar for {day} closes after the hard data boundary")
            prev = day
            snap_bars.append(SnapshotBar(Bar(day, float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"]),
                                             float(b["v"])), by_day[day].close_utc))
            stamps.append((day, b["t"]))
        errs = bar_errors("bars", [x.bar for x in snap_bars])
        if errs:
            raise BarValidationError("; ".join(errs))
        fetched_at = self._clock()
        if fetched_at.tzinfo is None or fetched_at < snap_bars[-1].close_utc:
            raise PointInTimeError("fetched_at is before the last returned bar closed (unfinished bar)")
        price = build_price_series(symbol=symbol, source=cfg.source_label,
                                   adjustment=ADJUSTMENT_TO_SNAPSHOT[cfg.adjustment], fetched_at=fetched_at,
                                   bars=tuple(snap_bars), expected_sessions=expected)
        record = {"url": cfg.url, "params": params, "config": asdict(cfg), "page_count": len(pages), "pages": pages,
                  "as_of": as_of.astimezone(timezone.utc).isoformat(), "end_session": end_session.isoformat(),
                  "fetched_at": fetched_at.astimezone(timezone.utc).isoformat(), "returned_bars": len(snap_bars),
                  "missing_sessions": [d.isoformat() for d in price.missing_sessions]}
        return AlpacaDailyResult(price, tuple(stamps), record)
