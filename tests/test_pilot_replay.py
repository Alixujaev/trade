"""tests/test_pilot_replay.py: the live pilot command (scripts/pilot_replay_alpaca.py) WITHOUT any real request.

A multi-symbol mocked transport stands in for Alpaca; a mock run is never reported as PASS. No credentials needed.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import math
import socket
from zoneinfo import ZoneInfo

import pytest

from acquisition.v2.sessions import label_for
from data.alpaca_history import AlpacaCredentials, AlpacaDailyBars, ConfigError
from scripts import pilot_replay_alpaca as pilot
from tests.test_alpaca_history import Resp, z
from thesis import xnys_schedule
from thesis.batch import validate_manifest

NY, UTC = ZoneInfo("America/New_York"), timezone.utc
FAKE_KEY, FAKE_SECRET = "PKFAKEPILOTKEY0001", "fake-pilot-secret-0002"
NOW = datetime(2025, 6, 30, 22, 0, tzinfo=UTC)
SCHED = xnys_schedule(pilot.HISTORY_START, date(2025, 6, 30))
MT = (datetime(2024, 5, 1, 17, 0, tzinfo=NY),)


def bars(sym: str, cut: date | None = None, split_on: date | None = None, q: float = 4.0):
    k = sum(map(ord, sym)) % 7
    out = []
    for i, s in enumerate(SCHED):
        if cut and s.session > cut:
            break
        c = round(100 + 5 * math.sin((i + k) / 20) + 0.02 * i, 4)
        if split_on and s.session < split_on:
            c = round(c * q, 4)
        out.append({"t": z(label_for(s.session)), "o": c, "h": c + 1, "l": c - 1, "c": c, "v": 1_000_000 + i})
    return out


class MultiFake:
    """Routes by `symbols`; pages of 1000 bars like the pilot's limit; records requests."""

    def __init__(self, data: dict, fail: dict | None = None):
        self.data, self.fail, self.calls = data, fail or {}, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        sym = params["symbols"]
        self.calls.append(sym)
        if sym in self.fail:
            return self.fail[sym]
        rows = self.data.get(sym, [])
        start = int(params.get("page_token") or 0)
        page = rows[start:start + 1000]
        nxt = start + 1000
        return Resp(200, {"bars": {sym: page} if page else {},
                          "next_page_token": str(nxt) if nxt < len(rows) else None})


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        from datetime import timedelta
        self.t += timedelta(seconds=1)
        return self.t


def adapter(fake):
    return AlpacaDailyBars(AlpacaCredentials(FAKE_KEY, FAKE_SECRET), config=pilot.PILOT_CONFIG, get=fake,
                           sleep=lambda s: None, clock=lambda: NOW)


class FakeSplitFetcher:
    """Stands in for fetch_split_inputs: no split events; counts calls."""

    def __init__(self, events=(), exc=None):
        self.events, self.exc, self.calls = events, exc, []

    def __call__(self, symbols, first, last):
        from thesis.splits import SplitInputs
        self.calls.append((tuple(symbols), first, last))
        if self.exc:
            raise self.exc
        from data.alpaca_corporate_actions import SOURCE
        return (SplitInputs(tuple(self.events), tuple(sorted(symbols)), SOURCE, NOW),
                {"request": {"page_count": 1, "pages": [{"attempts": [{"attempt": 1, "status": 200}]}]},
                 "counts": {"splits": len(self.events)}})


def run(tmp_path, fake, universe=("AAPL", "MSFT"), split_fetcher="default"):
    return pilot.run_pilot(out_dir=tmp_path / "pilot", adapter=adapter(fake), live=False,
                           experiment_id="5b7d9f11-2c3e-4a5b-8c7d-9e0f1a2b3c4d", clock=Clock(),
                           secrets=(FAKE_KEY, FAKE_SECRET), universe=universe, market_times=MT,
                           split_fetcher=FakeSplitFetcher() if split_fetcher == "default" else split_fetcher)


def test_pilot_manifest_matches_the_pilot_definition():
    m = pilot.pilot_manifest(experiment_id="5b7d9f11-2c3e-4a5b-8c7d-9e0f1a2b3c4d", created_at=NOW)
    validate_manifest(m)
    assert m.universe == ("AAPL", "AMZN", "META", "MSFT", "NVDA") and m.benchmarks == ("SPY",)
    assert len(m.market_times) == 6 and all(t.astimezone(NY).hour == 17 for t in m.market_times)
    sessions = {s.session: s for s in xnys_schedule(date(2020, 1, 2), date(2025, 6, 30))}
    for t in m.market_times:                       # each on a full session, after its close
        s = sessions[t.astimezone(NY).date()]
        assert s.close_utc <= t
    assert m.data_source == "alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw"
    assert (pilot.PILOT_CONFIG.feed, pilot.PILOT_CONFIG.adjustment, pilot.PILOT_CONFIG.limit) == ("sip", "raw", 1000)


def test_main_refuses_without_live_flag(monkeypatch):
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    assert pilot.main([]) == 2


def test_main_blocked_without_credentials(monkeypatch, tmp_path):
    def missing(**k):
        raise ConfigError("environment variables not set: ALPACA_API_KEY")
    monkeypatch.setattr(pilot, "credentials_from_env", missing)
    out = tmp_path / "never"
    assert pilot.main(["--live", "--out", str(out)]) == 3 and not out.exists()


def test_mock_run_completes_but_is_never_pass(tmp_path):
    fake = MultiFake({s: bars(s) for s in ("AAPL", "MSFT", "SPY")})
    r = run(tmp_path, fake)
    assert r["status"] == "FAIL" and r["acceptance"]["mock_transport_not_used"] is False
    assert r["acceptance"]["real_alpaca_sip_data_used"] is False
    others = {k: v for k, v in r["acceptance"].items() if k not in ("mock_transport_not_used",
                                                                      "real_alpaca_sip_data_used")}
    assert all(others.values()), others
    assert r["batch"]["coverage"]["completed"] == 2 and r["batch"]["integrity"]["verification_passed"] == 2
    assert r["alpaca"]["multi_page_symbols"] == ["AAPL", "MSFT", "SPY"]        # pagination exercised
    assert all(c["feed"] == "sip" and c["adjustment"] == "raw" for c in r["coverage"])
    md = (tmp_path / "pilot" / "PILOT_REPORT.md").read_text(encoding="utf-8")
    assert md.startswith("# PIPELINE VALIDATION PILOT") and "NOT STRATEGY PERFORMANCE" in md
    rep = json.loads((tmp_path / "pilot" / "pilot_report.json").read_bytes())
    assert rep["manifest_sha256"] == r["manifest_sha256"] and rep["secret_scan_hits"] == []
    with pytest.raises(FileExistsError):
        run(tmp_path, fake)                                                    # write-once output


def test_symbol_failure_is_recorded_not_replaced(tmp_path):
    fake = MultiFake({s: bars(s) for s in ("AAPL", "SPY")}, fail={"MSFT": Resp(403, None, "forbidden")})
    r = run(tmp_path, fake)
    msft = next(c for c in r["coverage"] if c["symbol"] == "MSFT")
    assert msft["status"] == "ERROR" and "AlpacaForbiddenError" in msft["error"]
    assert r["batch"]["coverage"]["error_categories"] == {"DATA_SOURCE": 1}
    assert r["status"] == "FAIL"


def test_benchmark_failure_fails_the_pilot(tmp_path):
    fake = MultiFake({s: bars(s) for s in ("AAPL", "MSFT")})                 # no SPY data
    r = run(tmp_path, fake)
    assert r["status"] == "FAIL" and "benchmark" in r["reason"]
    assert (tmp_path / "pilot" / "PILOT_REPORT.md").exists()


def test_rejected_credentials_are_blocked_not_fail(tmp_path):
    rejected = {s: Resp(401, None, f"401 Authorization Required {FAKE_SECRET}") for s in ("AAPL", "MSFT", "SPY")}
    r = run(tmp_path, MultiFake({}, fail=rejected))
    assert r["status"] == "BLOCKED" and "credentials not accepted" in r["reason"]
    assert r["secret_scan_hits"] == []                                      # redacted even in the error body
    raw = b"".join(p.read_bytes() for p in (tmp_path / "pilot").rglob("*") if p.is_file())
    assert FAKE_SECRET.encode() not in raw and FAKE_KEY.encode() not in raw


def test_secret_scan_detects_leaks(tmp_path):
    (tmp_path / "x.json").write_text(f'{{"k": "{FAKE_SECRET}"}}', encoding="utf-8")
    assert pilot._secret_leaks(tmp_path, (FAKE_KEY, FAKE_SECRET)) == ["x.json"]
    assert pilot._secret_leaks(tmp_path, (FAKE_KEY,)) == []


def test_no_network_in_unit_tests(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    import requests
    monkeypatch.setattr(requests, "get", refuse)
    r = run(tmp_path, MultiFake({s: bars(s) for s in ("AAPL", "SPY")}), universe=("AAPL",))
    assert r["batch"]["coverage"]["completed"] == 1


# ------------------------------------------------------------------ split-normalization wiring

def test_split_inputs_fetched_once_and_reach_batch_inputs(tmp_path, monkeypatch):
    seen = []
    real_run_batch = pilot.run_batch

    def spy(**kw):
        seen.append(kw["inputs"].splits)
        return real_run_batch(**kw)

    monkeypatch.setattr(pilot, "run_batch", spy)
    sf = FakeSplitFetcher()
    r = run(tmp_path, MultiFake({s: bars(s) for s in ("AAPL", "SPY")}), universe=("AAPL",), split_fetcher=sf)
    assert len(sf.calls) == 1 and sf.calls[0][0] == ("AAPL", "SPY") and sf.calls[0][1] == pilot.HISTORY_START
    assert len(seen) == 1 and seen[0] is not None and seen[0].source == "alpaca:v1/corporate-actions;data_quality=complete"
    sp = r["splits"]
    assert sp["enabled"] and sp["replays_with_full_provenance"] == 1 and sp["guard_pass_records"] == 2
    assert r["acceptance"]["split_inputs_fetched"] and r["acceptance"]["split_guard_all_pass"]


@pytest.mark.parametrize("exc,status", [("auth", "BLOCKED"), ("invalid", "FAIL")])
def test_split_fetch_failure_is_not_bypassed(tmp_path, exc, status):
    from acquisition.v2.http import AlpacaRequestError
    from thesis.splits import SplitInputError
    e = (AlpacaRequestError(f"HTTP 401: denied {FAKE_SECRET}", status=401, fatal=True) if exc == "auth"
         else SplitInputError("blocking corporate-action findings"))
    r = run(tmp_path, MultiFake({s: bars(s) for s in ("AAPL", "SPY")}), universe=("AAPL",),
            split_fetcher=FakeSplitFetcher(exc=e))
    assert r["status"] == status and "does not fall back to raw prices" in r["reason"]
    assert FAKE_SECRET not in r["reason"] and r["secret_scan_hits"] == []
    assert not (tmp_path / "pilot" / "batch").exists()                     # no replay ran


def test_end_to_end_with_existing_ca_pipeline_and_real_split_jump(tmp_path, capsys):
    from acquisition.v2.http import HttpClient
    from data.alpaca_corporate_actions import fetch_split_inputs
    split_day = date(2022, 6, 6)
    ca_body = {"corporate_actions": {"forward_splits": [
        {"id": "fs-aapl", "symbol": "AAPL", "cusip": "037833100", "new_rate": 4, "old_rate": 1,
         "ex_date": split_day.isoformat(), "process_date": split_day.isoformat(), "record_date": "2022-05-27",
         "payable_date": "2022-06-03"}]}, "next_page_token": None}
    ca_calls = []

    def ca_get(url, params=None, headers=None, timeout=None):
        ca_calls.append(dict(params))
        return Resp(200, ca_body)

    http = HttpClient(FAKE_KEY, FAKE_SECRET, get=ca_get, sleep=lambda s: None)
    fetcher = lambda syms, first, last: fetch_split_inputs(http, syms, first=first, last=last, clock=lambda: NOW)
    fake = MultiFake({"AAPL": bars("AAPL", split_on=split_day), "SPY": bars("SPY")})
    r = run(tmp_path, fake, universe=("AAPL",), split_fetcher=fetcher)
    assert len(ca_calls) == 1 and ca_calls[0]["data_quality"] == "complete" and "FB" in ca_calls[0]["symbols"]
    sp = r["splits"]
    assert [(e["symbol"], e["q"]) for e in sp["events"]] == [("AAPL", 4.0)] and sp["ca_http_requests"] == 1
    aapl = next(x for x in sp["records"] if x["symbol"] == "AAPL")
    assert aapl["guard"] == "PASS" and aapl["observed"][0]["status"] == "MATCHED"
    assert r["batch"]["coverage"]["completed"] == 1 and not sp["split_related_errors"]
    out = capsys.readouterr().out
    assert FAKE_KEY not in out and FAKE_SECRET not in out                   # nothing printed with credentials
