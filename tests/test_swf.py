"""tests/test_swf.py: SW-F trend timing (backtest/swf.py), synthetic data only.

Prices are synthetic; sessions come from the XNYS calendar rule (acquisition.v2.sessions.stage_r_sessions), no market
data, snapshot or network access.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from acquisition.v2.sessions import stage_r_sessions
from backtest import swf
from backtest.v2 import run as v2run
from backtest.v2.data import MarketData

SESS = tuple(stage_r_sessions())[:520]                    # 2016-01-04 .. ~2018-01


def _path(n=520):
    """Rises for 260 sessions, falls for 120, rises again: the month-end signal must flip at least twice."""
    up1 = 100 * np.cumprod(np.full(260, 1.002))
    down = up1[-1] * np.cumprod(np.full(120, 0.994))
    up2 = down[-1] * np.cumprod(np.full(n - 380, 1.004))
    return np.concatenate([up1, down, up2])


def make_data(close_spy=None, n=520):
    c_spy = _path(n) if close_spy is None else close_spy
    c_aaa = 50 * np.cumprod(np.full(n, 1.001))
    close = np.column_stack([c_aaa, c_spy])
    op = close * 0.999
    return MarketData(SESS[:n], ("AAA", "SPY"), op, close, np.ones((n, 2)), np.zeros((n, 2)))


def setup(data=None, first=date(2016, 11, 1), last=None):
    data = data or make_data()
    return v2run.Setup(data, {"id": "syn", "first": first, "last": last or data.sessions[-1]})


# ------------------------------------------------------------------ signal

def test_sma_and_signal_on_known_closes():
    c = np.arange(1.0, 201.0)                             # SMA of 1..200 = 100.5; close 200 > 100.5
    assert swf.sma(c, 199) == 100.5
    assert swf.swf_signal(c, 199) == swf.LONG
    assert swf.swf_signal(c[::-1].copy(), 199) == swf.CASH  # close 1 < 100.5


def test_boundaries_equal_and_one_tick():
    flat = np.full(200, 100.0)
    assert swf.swf_signal(flat, 199) == swf.CASH           # equal -> CASH
    up, dn = flat.copy(), flat.copy()
    up[-1], dn[-1] = 100.01, 99.99
    assert swf.swf_signal(up, 199) == swf.LONG             # 100.01 > 100.00005
    assert swf.swf_signal(dn, 199) == swf.CASH


def test_insufficient_history_or_missing_close_is_cash():
    c = np.arange(1.0, 201.0)
    assert swf.swf_signal(c, 198) == swf.CASH              # only 199 closes
    c[50] = np.nan
    assert swf.swf_signal(c, 199) == swf.CASH
    assert swf.sma(c, 199) is None


def test_switch_points_only_on_change():
    c = np.concatenate([np.full(199, 100.0), [101.0, 102.0, 99.0, 98.0]])
    assert swf.switch_points(c, [199, 200, 201, 202]) == [199, 201]


# ------------------------------------------------------------------ schedule, execution, look-ahead

def test_month_end_schedule_and_year_boundary():
    st = setup()
    for t in st.month:
        assert st.data.sessions[t].month != st.data.sessions[t + 1].month   # last session of its month
    assert any(st.data.sessions[t] == date(2016, 12, 30) for t in st.month)  # Dec 31 2016 is a Saturday
    assert st.data.sessions[st.seg_first - 1] == date(2016, 10, 31)


def test_fills_only_at_next_open_after_a_month_end_switch():
    st = setup()
    res = swf.simulate_swf(st, 0.0005)
    assert len(res.fills) >= 2
    pos = {s.isoformat(): i for i, s in enumerate(st.data.sessions)}
    switches = set(swf.switch_points(st.data.close[:, 1], st.month))
    for f in res.fills:
        k = pos[f["session"]]
        assert k - 1 in switches                          # decided at the previous (month-end) close
        assert f["price"] == st.data.open[k, 1]            # filled at that session's raw open
    sides = [f["side"] for f in res.fills]
    assert all(a != b for a, b in zip(sides, sides[1:]))  # alternating: never two entries without an exit


def test_no_position_change_within_a_month():
    st = setup()
    res = swf.simulate_swf(st, 0.0)
    held = [n > 0 for n in res.n_held]
    sess = res.sessions
    for i in range(1, len(sess)):
        if held[i] != held[i - 1]:
            assert sess[i][:7] != sess[i - 1][:7]          # position changes only at a month's first session


def test_future_changes_cannot_change_past_signals():
    st = setup()
    close = st.data.close[:, 1]
    for t in st.month:
        c2 = close.copy()
        c2[t + 1:] = c2[t + 1:] * 3.0 + 7.0
        assert swf.swf_signal(c2, t) == swf.swf_signal(close, t)
        assert swf.swf_signal(st.data.truncate(t).close[:, 1], t) == swf.swf_signal(close, t)
    assert swf.pit_checks(st, swf.simulate_swf(st, 0.0005))["all_pass"]


def test_determinism_and_benchmark_compatibility():
    st = setup()
    a, b = swf.simulate_swf(st, 0.001), swf.simulate_swf(st, 0.001)
    assert a.fills == b.fills and a.equity == b.equity and a.decisions == b.decisions
    b2 = v2run.run_family(st, "B2", 0.001)
    assert b2.sessions == a.sessions and len(b2.equity) == len(a.equity)
    assert all(x <= 1.0 + 1e-12 for x in a.exposure)       # never levered


def test_long_is_fully_invested_and_cash_is_flat():
    st = setup()
    res = swf.simulate_swf(st, 0.0)
    for e, n in zip(res.exposure, res.n_held):
        assert (n == 0 and e == 0.0) or (n == 1 and e > 0.99)


# ------------------------------------------------------------------ data splice

def test_splice_identical_overlap_and_mismatch():
    full = make_data()
    r = MarketData(full.sessions[:300], full.tickers, full.open[:300], full.close[:300], full.q[:300], full.d[:300])
    h = MarketData(full.sessions[200:], full.tickers, full.open[200:], full.close[200:], full.q[200:], full.d[200:])
    data, rep = swf.splice(r, h, last_r=full.sessions[299])
    assert rep["identical"] and data.sessions == full.sessions and np.array_equal(data.close, full.close)
    hc = h.close.copy()
    hc[50, 1] += 0.01
    bad, rep2 = swf.splice(r, MarketData(h.sessions, h.tickers, h.open, hc, h.q, h.d), last_r=full.sessions[299])
    assert bad is None and not rep2["identical"] and rep2["differences"]["close_count"] == 1


# ------------------------------------------------------------------ diagnostics and gate

def test_drawdown_episodes_classification():
    levels = np.array([100, 110, 95, 120, 70, 90, 125, 112])
    r = {"X": levels[1:] / levels[:-1] - 1.0}
    eps = swf.drawdown_episodes(levels.astype(float), [str(i) for i in range(8)], r)
    assert [(e["peak"], e["trough"], e["recovered"]) for e in eps] == [("1", "2", "3"), ("3", "4", "6"), ("6", "7", None)]
    assert eps[0]["type"].startswith("correction") and eps[1]["type"].startswith("bear")
    assert eps[1]["X_peak_to_trough"] == pytest.approx(70 / 120 - 1)


def test_quarter_regimes_rule():
    sessions = ["2020-01-02", "2020-03-31", "2020-04-01", "2020-06-30", "2020-07-01", "2020-09-30"]
    levels = np.array([100, 101, 90, 91, 100, 101, 102.0])   # Q1 -10% bear, Q2 +11% bull, Q3 +2% sideways
    r = {"SW-F": np.zeros(6), "B2": levels[1:] / levels[:-1] - 1.0}
    q = swf.quarter_regimes(levels, sessions, r)
    assert [x["regime"] for x in q["quarters"]] == ["bear", "bull", "sideways"]
    assert q["summary"]["bear"]["quarters_swf_ge_b2"] == 1


def test_holding_spells_censoring():
    fills = [{"session": "d1", "side": "buy"}, {"session": "d4", "side": "sell"}, {"session": "d6", "side": "buy"}]
    h = swf.holding_spells(fills, [f"d{i}" for i in range(8)], "d7")
    assert [x["sessions"] for x in h["spells"]] == [3, 2] and h["spells"][1]["censored"]


def _m(sf, sb, df, db):
    return {"SW-F": {"sharpe": sf, "max_drawdown": df}, "B2": {"sharpe": sb, "max_drawdown": db}}


def test_gate_decisions():
    good = _m(1.0, 0.8, 0.15, 0.30)
    assert swf.gate(good, good, {"P1": good, "P2": good})["decision"] == "PROMISING"
    bad = _m(0.5, 0.8, 0.29, 0.30)
    assert swf.gate(bad, bad, {"P1": bad, "P2": bad})["decision"] == "FAIL"
    mixed = _m(0.7, 0.8, 0.15, 0.30)                      # drawdown benefit, worse Sharpe
    assert swf.gate(mixed, mixed, {"P1": mixed, "P2": mixed})["decision"] == "INCONCLUSIVE"
    edge = _m(0.8, 0.8, 0.375, 0.50)                      # exactly 0.75x and equal Sharpe pass
    assert swf.gate(edge, edge, {"P1": edge, "P2": edge})["decision"] == "PROMISING"


def test_chain_preserves_daily_returns_of_each_segment():
    st1 = setup(last=date(2017, 3, 31))
    st2 = setup(first=date(2017, 4, 3))
    a, b = swf.simulate_swf(st1, 0.0005), swf.simulate_swf(st2, 0.0005)
    ch = swf.chain([a, b], "SW-F")
    from backtest.v2 import metrics as mt
    assert np.allclose(mt.returns(ch), np.concatenate([mt.returns(a), mt.returns(b)]), rtol=0, atol=1e-14)
    assert ch.sessions == a.sessions + b.sessions and len(ch.fills) == len(a.fills) + len(b.fills)
