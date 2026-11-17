"""tests/test_protocol_boundary.py: the hard protocol data boundary cannot be bypassed (mocked transport only).

Every bypass attempt fails closed BEFORE any request / output: adapter as_of past the cap, naive timestamps, a returned
bar after the cap, corporate-action window past the cap, an uncapped adapter or an expiry past fetch_as_of in
run_pilot, a design without a boundary. The robustness-v1 CLI path wires the 2026-06-02 close into every request;
legacy stays unchanged. No network, no credentials.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import socket

import pytest

from data.alpaca_corporate_actions import DataBoundaryError as CABoundaryError
from data.alpaca_corporate_actions import fetch_split_inputs
from data.alpaca_history import (AlpacaCredentials, AlpacaDailyBars, AlpacaHistoryError, ConfigError,
                                 DataBoundaryError, PointInTimeError)
from scripts import pilot_replay_alpaca as pilot
from tests.test_alpaca_history import Resp
from tests.test_pilot_replay import FAKE_KEY, FAKE_SECRET, NOW, Clock, FakeSplitFetcher, bars
from thesis.batch import MANIFEST_SCHEMA_VERSION_V11
from thesis.experiment_design import build_design, protocol_boundary_close

UTC = timezone.utc
CAP_DAY = date(2025, 6, 2)                          # synthetic boundary for mocked runs (fake data ends 2025-06-30)
CAP = protocol_boundary_close(CAP_DAY)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    import requests
    monkeypatch.setattr(requests, "get", refuse)


class Fake:
    """Serves bars up to the requested `end` (or everything with honest=False); records every request."""

    def __init__(self, syms=("AAPL", "SPY"), honest=True):
        self.data = {s: bars(s) for s in syms}
        self.honest, self.params = honest, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.params.append(dict(params))
        rows = [r for r in self.data.get(params["symbols"], [])
                if not self.honest or params["start"][:10] <= r["t"][:10] <= params["end"][:10]]
        start = int(params.get("page_token") or 0)
        page, nxt = rows[start:start + 1000], start + 1000
        return Resp(200, {"bars": {params["symbols"]: page} if page else {},
                          "next_page_token": str(nxt) if nxt < len(rows) else None})


def adapter(fake, cap=CAP):
    return AlpacaDailyBars(AlpacaCredentials(FAKE_KEY, FAKE_SECRET), config=pilot.PILOT_CONFIG, get=fake,
                           sleep=lambda s: None, max_as_of=cap, clock=lambda: NOW)


# ------------------------------------------------------------------ adapter

def test_as_of_after_cap_refused_before_any_request():
    f = Fake()
    with pytest.raises(DataBoundaryError, match="hard data boundary"):
        adapter(f).fetch("AAPL", first_session=date(2024, 1, 2), as_of=CAP + timedelta(microseconds=1))
    assert f.params == []


def test_naive_timestamps_refused():
    f = Fake()
    with pytest.raises(PointInTimeError):
        adapter(f).fetch("AAPL", first_session=date(2024, 1, 2), as_of=datetime(2025, 1, 2, 22))
    with pytest.raises(ConfigError, match="max_as_of"):
        adapter(f, cap=datetime(2025, 6, 2, 20))
    assert f.params == []


def test_returned_bar_after_cap_fails_closed():
    f = Fake(honest=False)                                                 # provider returns too much
    with pytest.raises(AlpacaHistoryError):                                # PointInTime / DataBoundary, never kept
        adapter(f).fetch("AAPL", first_session=date(2024, 1, 2), as_of=CAP)


def test_request_at_cap_stays_within_boundary():
    f = Fake()
    r = adapter(f).fetch("AAPL", first_session=date(2024, 1, 2), as_of=CAP)
    assert r.price.bars[-1].bar.session == CAP_DAY and r.price.bars[-1].close_utc <= CAP
    assert all(p["asof"] <= CAP_DAY.isoformat() and p["end"][:10] <= CAP_DAY.isoformat() for p in f.params)


def test_uncapped_adapter_is_legacy_unchanged():
    a = AlpacaDailyBars(AlpacaCredentials(FAKE_KEY, FAKE_SECRET), config=pilot.PILOT_CONFIG, get=Fake(),
                        sleep=lambda s: None)
    assert a.max_as_of is None
    a.fetch("AAPL", first_session=date(2024, 1, 2), as_of=datetime(2025, 6, 30, 22, tzinfo=UTC))


# ------------------------------------------------------------------ corporate actions

def test_ca_window_past_cap_refused_before_any_request():
    class NoHttp:
        def __getattr__(self, name):
            raise AssertionError("request attempted")
    with pytest.raises(CABoundaryError, match="hard data boundary"):
        fetch_split_inputs(NoHttp(), ("AAPL",), first=date(2018, 1, 2), last=date(2026, 6, 3),
                           max_last=date(2026, 6, 2))


# ------------------------------------------------------------------ run_pilot

def small_design(boundary=CAP_DAY):
    return build_design(name="robustness-v1-test", seed="boundary-test", universe=("AAPL",), benchmarks=("SPY",),
                        first_quarter=(2024, 1), last_quarter=(2024, 2), horizon=10,
                        history_start=pilot.HISTORY_START, boundary_session=boundary)


def run(tmp_path, fake, **kw):
    d = small_design()
    args = dict(out_dir=tmp_path / "pilot", adapter=adapter(fake), live=False,
                experiment_id=pilot.design_experiment_id(d), clock=Clock(), secrets=(FAKE_KEY, FAKE_SECRET),
                universe=d.universe, market_times=d.market_times, split_fetcher=FakeSplitFetcher(),
                fetch_as_of=CAP, design=d)
    args.update(kw)
    return pilot.run_pilot(**args)


@pytest.mark.parametrize("case", ["uncapped_adapter", "adapter_cap_later", "expiry_after_cap", "design_no_cap",
                                  "naive_cap"])
def test_run_pilot_bypass_attempts_fail_closed(tmp_path, case):
    f = Fake()
    late_mt = (datetime(2025, 5, 28, 17, tzinfo=pilot.NY),)                 # expiry 2025-06-11 > CAP
    kw = {"uncapped_adapter": dict(adapter=adapter(f, cap=None)),
          "adapter_cap_later": dict(adapter=adapter(f, cap=CAP + timedelta(days=1))),
          "expiry_after_cap": dict(market_times=late_mt),
          "design_no_cap": dict(fetch_as_of=None),
          "naive_cap": dict(fetch_as_of=datetime(2025, 6, 2, 20))}[case]
    with pytest.raises(DataBoundaryError):
        run(tmp_path, f, **kw)
    assert f.params == [] and not (tmp_path / "pilot").exists()            # nothing requested, nothing written


def test_design_run_is_capped_end_to_end(tmp_path):
    f, sf = Fake(), FakeSplitFetcher()
    r = run(tmp_path, f, split_fetcher=sf)
    assert r["status"] == "FAIL" and r["acceptance"]["mock_transport_not_used"] is False   # mock never PASS
    assert r["acceptance"]["design_replay_count_matches"] and r["acceptance"]["fetch_boundary_respected"]
    assert r["design"]["n_replay_keys"] == 2 and r["design"]["boundary_session"] == CAP_DAY
    assert r["batch"]["coverage"]["completed"] == 2
    assert f.params and all(p["asof"] <= CAP_DAY.isoformat() and p["end"][:10] <= CAP_DAY.isoformat()
                            for p in f.params)
    assert sf.calls[0][2] == CAP_DAY                                       # CA window ends at the boundary
    import json
    m = json.loads((tmp_path / "pilot" / "manifest.json").read_bytes())
    assert m["schema_version"] == MANIFEST_SCHEMA_VERSION_V11 and m["adjustment_basis"] == \
        "split_adjusted_as_of_market_time"


# ------------------------------------------------------------------ CLI wiring

def test_cli_wiring(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(pilot, "credentials_from_env", lambda: AlpacaCredentials(FAKE_KEY, FAKE_SECRET))
    monkeypatch.setattr(pilot, "run_pilot", lambda **kw: calls.append(kw) or {"status": "FAIL"})
    assert pilot.main(["--live", "--design", "robustness-v1", "--out", str(tmp_path / "r")]) == 1
    kw = calls[-1]
    cap = datetime(2026, 6, 2, 20, 0, tzinfo=UTC)
    assert kw["fetch_as_of"] == cap and kw["adapter"].max_as_of == cap
    assert len(kw["universe"]) == 25 and len(kw["market_times"]) == 28 and kw["design"].name == "robustness-v1"
    assert kw["experiment_id"] == pilot.design_experiment_id(kw["design"])
    with pytest.raises(CABoundaryError):                                   # CA fetcher capped too (no request)
        kw["split_fetcher"](("AAPL",), date(2018, 1, 2), date(2026, 6, 3))
    assert pilot.main(["--live", "--out", str(tmp_path / "l")]) == 1       # legacy: unchanged wiring
    kw = calls[-1]
    assert "fetch_as_of" not in kw and "design" not in kw and kw["adapter"].max_as_of is None
    assert pilot.main(["--design", "robustness-v1"]) == 2                  # still requires --live
