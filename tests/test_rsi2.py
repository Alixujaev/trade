"""tests/test_rsi2.py: RSI(2) mean reversion (backtest/rsi2.py), synthetic data only.

Prices are synthetic; sessions come from the XNYS calendar rule (acquisition.v2.sessions.stage_r_sessions), no market
data, snapshot or network access.
"""

from __future__ import annotations

from datetime import date
import math

import numpy as np
import pytest

from acquisition.v2.sessions import stage_r_sessions
from backtest import rsi2, swf
from backtest.v2 import metrics as mt
from backtest.v2 import run as v2run
from backtest.v2.data import MarketData

SESS = tuple(stage_r_sessions())[:520]


def _path(n=520):
    """Steady uptrend with a two-session dip every 15 sessions, then a rebound: RSI(2) < 10 above SMA200."""
    r = np.full(n, 0.003)
    for k in range(n):
        if k % 15 in (0, 1):
            r[k] = -0.015
        elif k % 15 == 2:
            r[k] = 0.02
    return 100 * np.cumprod(1 + r)


def make_data(n=520):
    c_spy = _path(n)
    close = np.column_stack([50 * np.cumprod(np.full(n, 1.001)), c_spy])
    return MarketData(SESS[:n], ("AAA", "SPY"), close * 0.999, close, np.ones((n, 2)), np.zeros((n, 2)))


def setup(data=None, first=date(2016, 11, 1), last=None):
    data = data or make_data()
    return v2run.Setup(data, {"id": "syn", "first": first, "last": last or data.sessions[-1]})


# ------------------------------------------------------------------ indicators

def test_rsi_wilder_hand_computed():
    r = rsi2.rsi_wilder(np.array([10.0, 11.0, 10.0, 12.0, 11.0]))
    assert math.isnan(r[0]) and math.isnan(r[1])
    assert r[2] == 50.0                                   # seed: AG = AL = 0.5
    assert r[3] == pytest.approx(100 - 100 / 6)           # AG 1.25, AL 0.25
    assert r[4] == 50.0                                   # AG = AL = 0.625


def test_rsi_edge_cases_and_missing_close():
    assert rsi2.rsi_wilder(np.array([1.0, 2.0, 3.0]))[2] == 100.0   # no losses
    assert rsi2.rsi_wilder(np.array([5.0, 5.0, 5.0]))[2] == 50.0    # no change
    r = rsi2.rsi_wilder(np.array([1.0, 2.0, 3.0, np.nan, 5.0, 6.0]))
    assert np.isnan(r[3:]).all()


def test_rsi_reads_only_the_past():
    c = _path(300)
    full = rsi2.rsi_wilder(c)
    for t in (2, 50, 299):
        assert rsi2.rsi_wilder(c[:t + 1])[t] == full[t]


def test_sma5_and_sma200():
    c = np.arange(1.0, 301.0)
    assert rsi2.sma(c, 4, 5) == 3.0
    assert rsi2.sma(c, 299, 5) == 298.0
    assert rsi2.sma(c, 199, 200) == 100.5
    assert rsi2.sma(c, 198, 200) is None                  # warm-up
    c[150] = np.nan
    assert rsi2.sma(c, 199, 200) is None


# ------------------------------------------------------------------ state machine

def test_entry_requires_both_conditions_and_strict_thresholds():
    s = rsi2.step
    assert s(rsi2.FLAT, 101.0, 100.0, 105.0, 9.99) == rsi2.ENTER
    assert s(rsi2.FLAT, 100.0, 100.0, 105.0, 5.0) is None  # C == SMA200
    assert s(rsi2.FLAT, 99.0, 100.0, 105.0, 5.0) is None   # below trend filter
    assert s(rsi2.FLAT, 101.0, 100.0, 105.0, 10.0) is None  # RSI == 10
    assert s(rsi2.FLAT, 101.0, None, 105.0, 5.0) is None   # SMA200 unavailable (warm-up)
    assert s(rsi2.FLAT, 101.0, 100.0, 105.0, float("nan")) is None


def test_exit_requires_either_condition_and_strict_thresholds():
    s = rsi2.step
    assert s(rsi2.LONG, 101.0, 100.0, 100.5, 40.0) == rsi2.EXIT   # C > SMA5
    assert s(rsi2.LONG, 100.0, 100.0, 105.0, 70.01) == rsi2.EXIT  # RSI > 70
    assert s(rsi2.LONG, 106.0, 100.0, 105.0, 90.0) == rsi2.EXIT   # both: one exit
    assert s(rsi2.LONG, 105.0, 100.0, 105.0, 70.0) is None        # C == SMA5 and RSI == 70
    assert s(rsi2.LONG, 99.0, 100.0, 105.0, 50.0) is None         # below SMA200 is not an exit


def test_one_evaluation_per_close_by_state():
    # entry conditions true while LONG -> no re-entry; exit-like conditions while FLAT -> nothing
    assert rsi2.step(rsi2.LONG, 101.0, 100.0, 102.0, 5.0) is None
    assert rsi2.step(rsi2.FLAT, 106.0, 100.0, 105.0, 90.0) is None
    st = setup()
    _, trace = rsi2.rsi2_actions(st.data.close[:, 1], st.seg_first, st.seg_last)
    for a, b in zip(trace, trace[1:]):
        if a["action"] == rsi2.EXIT:
            assert b["state"] == rsi2.FLAT                  # an entry can be evaluated at the very next close
        if a["action"] == rsi2.ENTER:
            assert b["state"] == rsi2.LONG                  # the entry fill session's close is evaluated for exit


def test_warmup_no_entry_before_sma200():
    st = setup(first=date(2016, 3, 1))                     # first decision close long before 200 sessions
    actions, trace = rsi2.rsi2_actions(st.data.close[:, 1], st.seg_first, st.seg_last)
    assert all(t >= 199 for t, a in actions if a == rsi2.ENTER)
    assert any(r["sma200"] is None for r in trace)


# ------------------------------------------------------------------ execution through the engine

def test_fills_next_open_alternate_and_full_or_flat():
    st = setup()
    res = rsi2.simulate_rsi2(st, 0.0005)
    actions, _ = rsi2.rsi2_actions(st.data.close[:, 1], st.seg_first, st.seg_last)
    act = dict(actions)
    pos = {s.isoformat(): i for i, s in enumerate(st.data.sessions)}
    assert len(res.fills) >= 10
    for f in res.fills:
        k = pos[f["session"]]
        assert k - 1 in act                                 # decided at the previous close
        assert (act[k - 1] == rsi2.ENTER) == (f["side"] == "buy")
        assert f["price"] == st.data.open[k, 1]             # next-session raw open; never the signal close
    sides = [f["side"] for f in res.fills]
    assert all(a != b for a, b in zip(sides, sides[1:]))  # no overlapping positions
    for e, n in zip(res.exposure, res.n_held):
        assert (n == 0 and e == 0.0) or (n == 1 and 0.99 < e <= 1.0 + 1e-12)


def test_one_session_round_trip_is_possible():
    st = setup()
    res = rsi2.simulate_rsi2(st, 0.0)
    trades = rsi2.trades_from(res, res.sessions)
    assert any(t["sessions"] == 1 for t in trades)        # exit decided at the entry session's close


def test_future_changes_cannot_change_past_actions_and_pit_checks_pass():
    st = setup()
    c = st.data.close[:, 1]
    base, _ = rsi2.rsi2_actions(c, st.seg_first, st.seg_last)
    t_cut = st.seg_first + 120
    c2 = c.copy()
    c2[t_cut + 1:] = c2[t_cut + 1:] * 0.5 + 11.0
    alt, _ = rsi2.rsi2_actions(c2, st.seg_first, st.seg_last)
    assert [x for x in alt if x[0] <= t_cut] == [x for x in base if x[0] <= t_cut]
    assert rsi2.pit_checks(st, rsi2.simulate_rsi2(st, 0.0005))["all_pass"]


def test_determinism_benchmark_and_chain_compatibility():
    st = setup()
    a, b = rsi2.simulate_rsi2(st, 0.001), rsi2.simulate_rsi2(st, 0.001)
    assert a.fills == b.fills and a.equity == b.equity and a.decisions == b.decisions
    b2 = v2run.run_family(st, "B2", 0.001)
    assert b2.sessions == a.sessions
    p1, p2 = setup(last=date(2017, 3, 31)), setup(first=date(2017, 4, 3))
    x, y = rsi2.simulate_rsi2(p1, 0.0005), rsi2.simulate_rsi2(p2, 0.0005)
    ch = swf.chain([x, y], "RSI2")
    assert np.allclose(mt.returns(ch), np.concatenate([mt.returns(x), mt.returns(y)]), rtol=0, atol=1e-14)


# ------------------------------------------------------------------ trade statistics and gate

def test_trade_stats_exclusions_and_streak():
    tr = [{"entry_open": f"d{i}", "sessions": s, "net_return": r, "pnl": r}
          for i, (s, r) in enumerate([(1, 0.05), (2, -0.01), (3, -0.02), (1, 0.01), (6, 0.03)])]
    s = rsi2.trade_stats(tr)
    assert s["n"] == 5 and s["win_rate"] == 0.6 and s["longest_losing_streak"] == 2
    assert s["compounded_excluding_best"]["1"] == pytest.approx(0.99 * 0.98 * 1.01 * 1.03 - 1)
    assert s["profit_factor_on_returns"] == pytest.approx(0.09 / 0.03)
    assert s["holding_buckets"] == {"1": 2, "2": 1, "3": 1, "4-5": 0, "6-10": 1, ">10": 0}
    assert s["best_10"][0]["net_return"] == 0.05 and s["worst_10"][0]["net_return"] == -0.02


def _m(sr, sb, dr, db):
    return {"RSI2": {"sharpe": sr, "max_drawdown": dr}, "B2": {"sharpe": sb, "max_drawdown": db}}


def test_gate_decision_table():
    good = _m(1.0, 0.9, 0.10, 0.30)
    sub = {"P1": good, "P2": good}
    assert rsi2.gate(good, good, sub, 40, 0.004, 0.2)["decision"] == "PROMISING"
    worse = _m(0.8, 0.9, 0.10, 0.30)
    assert rsi2.gate(worse, worse, {"P1": worse, "P2": worse}, 40, 0.004, 0.2)["decision"] == "FAIL"
    assert rsi2.gate(good, good, sub, 40, -0.001, 0.2)["decision"] == "FAIL"     # costs destroy the trade edge
    assert rsi2.gate(good, good, sub, 40, 0.004, -0.01)["decision"] == "FAIL"    # depends on the best 5 trades
    assert rsi2.gate(worse, worse, sub, 20, 0.004, 0.2)["decision"] == "INCONCLUSIVE"  # too few trades
    mixed = _m(1.0, 0.9, 0.29, 0.30)                                             # G2 fails
    assert rsi2.gate(mixed, mixed, {"P1": mixed, "P2": mixed}, 40, 0.004, 0.2)["decision"] == "INCONCLUSIVE"
    edge = _m(0.9, 0.9, 0.375, 0.50)                                             # equality passes G1 and G2
    assert rsi2.gate(edge, edge, {"P1": edge, "P2": edge}, 30, 0.004, 0.2)["decision"] == "PROMISING"
