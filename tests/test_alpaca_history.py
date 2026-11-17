"""tests/test_alpaca_history.py: Alpaca historical 1D adapter (data/alpaca_history.py). Mocked transport only.

No real Alpaca call is made: every test injects a fake `get`; socket connections are additionally refused in
test_20. Sessions come from the local XNYS calendar rules.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import socket

import pytest

from acquisition.v2.sessions import label_for
from data.alpaca_history import (DEFAULT_CONFIG, AlpacaAuthError, AlpacaCredentials, AlpacaDailyBars, AlpacaDailyConfig,
                                 AlpacaForbiddenError, AlpacaHistoryError, AlpacaRateLimitError, BarValidationError,
                                 ConfigError, EmptyDataError, MalformedResponseError, PaginationError,
                                 PointInTimeError)
from thesis import xnys_schedule
from thesis.market_input import (DataQuality, build_market_input, fundamentals_from_edgar_rows, sharia_not_consulted,
                                 validate_market_input)

UTC = timezone.utc
KEY, SECRET = "PKTESTKEY0123456789", "sEcReT-0123456789-abcdef"
CREDS = AlpacaCredentials(KEY, SECRET)
SCHED = xnys_schedule(date(2023, 1, 3), date(2024, 1, 5))
AS_OF = SCHED[-1].close_utc + timedelta(minutes=30)              # after the 2024-01-05 close
NOW = SCHED[-1].close_utc + timedelta(minutes=5)


def z(ts) -> str:
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def raw_bar(d: date, i: int = 0, **over) -> dict:
    c = 100.0 + 0.1 * i
    b = {"t": z(label_for(d)), "o": c - 0.2, "h": c + 1.0, "l": c - 1.0, "c": c, "v": 1_000_000 + i, "n": 5000,
         "vw": c}
    b.update(over)
    return b


class Resp:
    def __init__(self, status=200, body=None, text=""):
        self.status_code, self._body, self.text = status, body, text
        self.headers = {"X-Request-ID": "req-1"}

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class Fake:
    """Serves `bars` for `symbol` in pages of `page_size`; records every request."""

    def __init__(self, bars, symbol="AAPL", page_size=10_000, responses=None):
        self.bars, self.symbol, self.page_size = bars, symbol, page_size
        self.responses = list(responses or [])
        self.calls = []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params), "headers": dict(headers)})
        if self.responses:
            return self.responses.pop(0)
        start = int(params.get("page_token") or 0)
        page = self.bars[start:start + self.page_size]
        nxt = start + self.page_size
        body = {"bars": {self.symbol: page} if page else {}, "next_page_token": str(nxt) if nxt < len(self.bars) else None}
        return Resp(200, body)


def adapter(fake, config=DEFAULT_CONFIG):
    return AlpacaDailyBars(CREDS, config=config, get=fake, sleep=lambda s: None, clock=lambda: NOW)


def all_bars(symbol_days=SCHED, skip=()):
    return [raw_bar(s.session, i) for i, s in enumerate(symbol_days) if s.session not in skip]


def fetch(fake, symbol="AAPL", first=SCHED[0].session, as_of=AS_OF, config=DEFAULT_CONFIG):
    return adapter(fake, config).fetch(symbol, first_session=first, as_of=as_of)


# ------------------------------------------------------------------ 1–2: success and pagination

def test_1_single_page_success():
    fake = Fake(all_bars())
    r = fetch(fake)
    ps = r.price
    assert len(fake.calls) == 1 and len(ps.bars) == len(SCHED) and ps.quality is DataQuality.COMPLETE
    assert ps.symbol == "AAPL" and ps.adjustment == "raw" and ps.timeframe == "1D" and ps.fetched_at == NOW
    assert ps.bars[0].bar.session == SCHED[0].session and ps.bars[-1].close_utc == SCHED[-1].close_utc
    assert ps.source == "alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw"
    assert r.source_timestamps[0] == (SCHED[0].session, z(label_for(SCHED[0].session)))
    assert r.record["page_count"] == 1 and "corporate actions" in " ".join(r.limitations)


def test_2_multi_page_uses_next_page_token():
    fake = Fake(all_bars(), page_size=100)
    r = fetch(fake)
    assert len(fake.calls) == 3 and len(r.price.bars) == len(SCHED)
    assert "page_token" not in fake.calls[0]["params"]
    assert [c["params"]["page_token"] for c in fake.calls[1:]] == ["100", "200"]
    assert all(c["params"]["start"] == fake.calls[0]["params"]["start"] for c in fake.calls)
    assert r.record["page_count"] == 3


# ------------------------------------------------------------------ 3–8: data errors

def test_3_empty_response():
    with pytest.raises(EmptyDataError, match="AAPL"):
        fetch(Fake([]))


def test_3_other_symbol_is_not_substituted():
    fake = Fake([], responses=[Resp(200, {"bars": {"AAPL.X": [raw_bar(SCHED[0].session)]}, "next_page_token": None})])
    with pytest.raises(MalformedResponseError, match="unexpected symbol"):
        fetch(fake)


@pytest.mark.parametrize("body", [
    ValueError("not json"), ["list"], {"next_page_token": None}, {"bars": [], "next_page_token": None},
    {"bars": {"AAPL": [{"t": "2023-01-03T05:00:00Z", "o": 1}]}, "next_page_token": None},
    {"bars": {"AAPL": [raw_bar(date(2023, 1, 3), c="1.0")]}, "next_page_token": None},
    {"bars": {"AAPL": [raw_bar(date(2023, 1, 3), t="2023-01-03T14:30:00Z")]}, "next_page_token": None},
])
def test_4_malformed_response(body):
    with pytest.raises(MalformedResponseError):
        fetch(Fake([], responses=[Resp(200, body)]))


def test_5_duplicate_session_rejected():
    bars = all_bars()
    bars.insert(10, dict(bars[10]))
    with pytest.raises(BarValidationError, match="duplicate"):
        fetch(Fake(bars))


def test_6_non_chronological_rejected():
    bars = all_bars()
    bars[10], bars[11] = bars[11], bars[10]
    with pytest.raises(BarValidationError, match="chronological"):
        fetch(Fake(bars))


@pytest.mark.parametrize("over", [{"h": 50.0}, {"l": 150.0}, {"o": -1.0}, {"v": -5}])
def test_7_invalid_ohlc_rejected(over):
    bars = all_bars()
    bars[5] = {**bars[5], **over}
    with pytest.raises(BarValidationError):
        fetch(Fake(bars))


def test_8_missing_expected_session_is_explicit():
    gap = SCHED[40].session
    r = fetch(Fake(all_bars(skip=(gap,))))
    assert r.price.missing_sessions == (gap,) and r.price.quality is DataQuality.PARTIAL
    assert gap not in {b.bar.session for b in r.price.bars}                 # no filled / zero-volume bar


def test_8_non_session_date_rejected():
    bars = all_bars()
    bars.insert(3, raw_bar(date(2023, 1, 7)))                               # Saturday
    with pytest.raises(BarValidationError, match="not an XNYS session"):
        fetch(Fake(bars))


# ------------------------------------------------------------------ 9–11, 16: request configuration

def test_9_10_11_research_defaults_sip_1day_raw():
    fake = Fake(all_bars())
    fetch(fake)
    p = fake.calls[0]["params"]
    assert (p["feed"], p["timeframe"], p["adjustment"], p["sort"]) == ("sip", "1Day", "raw", "asc")
    assert fake.calls[0]["url"] == "https://data.alpaca.markets/v2/stocks/bars"
    assert (DEFAULT_CONFIG.feed, DEFAULT_CONFIG.timeframe, DEFAULT_CONFIG.adjustment) == ("sip", "1Day", "raw")


def test_config_is_explicit_and_validated():
    with pytest.raises(ConfigError):
        AlpacaDailyConfig(timeframe="1Hour")
    with pytest.raises(ConfigError):
        AlpacaDailyConfig(adjustment="dividend")                            # not representable in the snapshot
    with pytest.raises(ConfigError):
        AlpacaDailyConfig(sort="desc")
    fake = Fake(all_bars())
    r = fetch(fake, config=AlpacaDailyConfig(adjustment="split"))
    assert fake.calls[0]["params"]["adjustment"] == "split" and r.price.adjustment == "split_adjusted"


def test_16_symbol_and_asof_propagation():
    fake = Fake(all_bars(), symbol="BRK.B")
    fetch(fake, symbol="BRK.B")
    p = fake.calls[0]["params"]
    assert p["symbols"] == "BRK.B" and p["asof"] == "2024-01-05"
    assert p["start"] == z(label_for(SCHED[0].session)) and p["end"] == z(label_for(SCHED[-1].session))
    with pytest.raises(ConfigError):
        fetch(Fake([]), symbol="aapl")                                       # not silently upper-cased


# ------------------------------------------------------------------ 12–15: HTTP errors

def test_12_authentication_error():
    with pytest.raises(AlpacaAuthError):
        fetch(Fake([], responses=[Resp(401, None, "unauthorized")]))


def test_13_forbidden_error():
    fake = Fake([], responses=[Resp(403, None, "forbidden: subscription does not permit SIP")])
    with pytest.raises(AlpacaForbiddenError):
        fetch(fake)
    assert len(fake.calls) == 1                                              # never retried


def test_14_rate_limit_is_bounded():
    fake = Fake([], responses=[Resp(429, None, "too many requests")] * 10)
    with pytest.raises(AlpacaRateLimitError):
        fetch(fake)
    assert len(fake.calls) == 4                                              # 1 + 3 bounded retries


def test_15_pagination_failure():
    pages = [Resp(200, {"bars": {"AAPL": [raw_bar(SCHED[0].session)]}, "next_page_token": "abc"}),
             Resp(200, {"bars": {"AAPL": [raw_bar(SCHED[1].session, 1)]}, "next_page_token": "abc"})]
    with pytest.raises(PaginationError, match="repeated"):
        fetch(Fake([], responses=pages))
    bad = [Resp(200, {"bars": {"AAPL": [raw_bar(SCHED[0].session)]}, "next_page_token": 7})]
    with pytest.raises(MalformedResponseError, match="next_page_token"):
        fetch(Fake([], responses=bad))
    fail_mid = [Resp(200, {"bars": {"AAPL": [raw_bar(SCHED[0].session)]}, "next_page_token": "p2"}),
                Resp(500, None, "boom"), Resp(500, None, "boom"), Resp(500, None, "boom"), Resp(500, None, "boom")]
    with pytest.raises(AlpacaHistoryError):
        fetch(Fake([], responses=fail_mid))


# ------------------------------------------------------------------ 17: credentials

def test_17_credentials_are_redacted():
    fake = Fake([], responses=[Resp(400, None, f"bad request for key {KEY} and secret {SECRET}")])
    with pytest.raises(AlpacaHistoryError) as ei:
        fetch(fake)
    msg = str(ei.value) + repr(ei.value)
    assert KEY not in msg and SECRET not in msg and "***" in msg
    a = adapter(Fake(all_bars()))
    assert SECRET not in repr(a) and KEY not in repr(a) and SECRET not in repr(CREDS) and KEY not in repr(CREDS)
    r = a.fetch("AAPL", first_session=SCHED[0].session, as_of=AS_OF)
    assert SECRET not in str(r.record) and KEY not in str(r.record)
    with pytest.raises(ConfigError):
        AlpacaCredentials("", SECRET)


def test_credentials_from_env(monkeypatch):
    from data.alpaca_history import credentials_from_env
    monkeypatch.setenv("ALPACA_API_KEY", KEY)
    monkeypatch.setenv("ALPACA_SECRET_KEY", SECRET)
    c = credentials_from_env(load_dotenv_file=False)
    assert c.api_key == KEY and SECRET not in repr(c)
    monkeypatch.delenv("ALPACA_SECRET_KEY")
    with pytest.raises(ConfigError, match="ALPACA_SECRET_KEY"):
        credentials_from_env(load_dotenv_file=False)


# ------------------------------------------------------------------ 18–19: snapshot integration, point in time

def test_18_snapshot_integration():
    created = AS_OF
    price = fetch(Fake(all_bars())).price
    spy = fetch(Fake(all_bars(), symbol="SPY"), symbol="SPY").price
    s = build_market_input(snapshot_id="7d3c2b1a-0e9f-4a8b-9c7d-6e5f4a3b2c1d", ticker="AAPL", created_at=created,
                           price=price, benchmarks=(spy,),
                           fundamentals=fundamentals_from_edgar_rows([], ticker="AAPL", retrieved_at=NOW,
                                                                     created_at=created, source_ref="none"),
                           sharia=sharia_not_consulted(date(2024, 1, 5), "registry not consulted"))
    validate_market_input(s)
    assert s.price.adjustment == "raw" and s.data_as_of == SCHED[-1].close_utc and s.sharia.status == "UNKNOWN"


def test_19_point_in_time_boundary():
    mid_session = datetime(2024, 1, 5, 18, 0, tzinfo=UTC)                   # 2024-01-05 has not closed yet
    fake = Fake(all_bars(SCHED[:-1]))
    a = AlpacaDailyBars(CREDS, get=fake, sleep=lambda s: None, clock=lambda: mid_session)
    r = a.fetch("AAPL", first_session=SCHED[0].session, as_of=mid_session)
    assert fake.calls[0]["params"]["end"] == z(label_for(date(2024, 1, 4)))   # last CLOSED session only
    assert r.price.coverage_end == date(2024, 1, 4) and r.price.bars[-1].bar.session == date(2024, 1, 4)
    leaky = Fake(all_bars())                                                 # provider also returns 2024-01-05
    a2 = AlpacaDailyBars(CREDS, get=leaky, sleep=lambda s: None, clock=lambda: mid_session)
    with pytest.raises(PointInTimeError, match="after"):
        a2.fetch("AAPL", first_session=SCHED[0].session, as_of=mid_session)
    with pytest.raises(PointInTimeError):
        AlpacaDailyBars(CREDS, get=fake, sleep=lambda s: None, clock=lambda: mid_session).fetch(
            "AAPL", first_session=SCHED[0].session, as_of=datetime(2024, 1, 5, 18, 0))   # naive boundary
    with pytest.raises(PointInTimeError, match="fetched"):
        AlpacaDailyBars(CREDS, get=Fake(all_bars(SCHED[:-1])), sleep=lambda s: None,
                        clock=lambda: datetime(2024, 1, 4, 20, 0, tzinfo=UTC)).fetch(
            "AAPL", first_session=SCHED[0].session, as_of=mid_session)  # clock before the last bar closed


# ------------------------------------------------------------------ 20: no network

def test_20_no_real_network_calls(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("real network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    import requests
    monkeypatch.setattr(requests, "get", refuse)
    r = fetch(Fake(all_bars(), page_size=50))
    assert len(r.price.bars) == len(SCHED)
