"""tests/test_pead_price.py: frozen price-based PEAD (backtest/pead_price.py), synthetic data only.

Sessions come from the XNYS calendar rule (acquisition.v2.sessions.stage_r_sessions); prices are synthetic. No market
data, no snapshot, no network access.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pytest

from acquisition.v2.sessions import stage_r_sessions
from backtest import pead_price as pp
from backtest.v2.data import MarketData, tr_index

SESS = tuple(stage_r_sessions())


# ------------------------------------------------------------------ event timing (spec §4)

@pytest.mark.parametrize("ts,cls,sstar", [
    (datetime(2019, 1, 4, 9, 29, 59), "BMO", date(2019, 1, 4)),
    (datetime(2019, 1, 4, 6, 0, 0), "BMO", date(2019, 1, 4)),
    (datetime(2019, 1, 4, 16, 0, 0), "AMC", date(2019, 1, 7)),
    (datetime(2019, 1, 4, 21, 15, 0), "AMC", date(2019, 1, 7)),
    (datetime(2019, 1, 5, 10, 0, 0), "NON_SESSION", date(2019, 1, 7)),      # Saturday
    (datetime(2019, 12, 25, 8, 0, 0), "NON_SESSION", date(2019, 12, 26)),   # holiday
])
def test_reaction_session_rules(ts, cls, sstar):
    assert pp.classify_timing(ts, SESS) == (cls, sstar)


@pytest.mark.parametrize("ts", [datetime(2019, 1, 4, 9, 30, 0), datetime(2019, 1, 4, 12, 0, 0),
                                datetime(2019, 1, 4, 15, 59, 59)])
def test_intraday_filing_is_excluded(ts):
    assert pp.classify_timing(ts, SESS) == ("INTRADAY", None)


# ------------------------------------------------------------------ classification and CLOSE_PAIR (spec §3)

def test_f1_earnings_classification():
    assert pp.is_earnings("Fourth quarter results: net income $1.2B, or $0.45 per diluted share")
    assert not pp.is_earnings("Tesla Q4 2019 Vehicle Production & Deliveries. We delivered 112,000 vehicles")
    assert not pp.is_earnings("ExxonMobil replaces 154 percent of production with proved reserves additions")
    assert not pp.is_earnings("")


def _ev(i, t, day):
    return {"id": i, "ticker": t, "t_acc": datetime(2020, 1, 1, 16, 5) + timedelta(days=day)}


def test_close_pair_keeps_earlier_and_compares_with_last_retained():
    evs = [_ev(1, "A", 0), _ev(2, "A", 30), _ev(3, "A", 50), _ev(4, "A", 94), _ev(5, "A", 95), _ev(6, "B", 10)]
    # 2: 30 < 45 after 1 -> excluded; 3: 50 days after last RETAINED (1) -> kept (would be 20 after 2)
    # 4: 44 after 3 -> excluded; 5: 45 after 3 -> kept; B is independent
    assert pp.close_pair_excluded(evs) == {2, 4}


# ------------------------------------------------------------------ snapshot boundary (spec §13)

def test_stage_r_stage_h_boundary():
    assert pp.snapshot_for(date(2022, 12, 30)) == "R"
    assert pp.snapshot_for(date(2023, 1, 3)) == "H"


# ------------------------------------------------------------------ volatility window and z (spec §6, §7)

def _tr_from_ar(ar_stock, n=150):
    """TR for stock (col 0) and SPY (col 1) such that the daily AR equals ar_stock (SPY flat 0.1%/day)."""
    rs = np.full(n, 0.001)
    tr = np.ones((n, 2))
    for k in range(1, n):
        tr[k, 1] = tr[k - 1, 1] * (1 + rs[k])
        tr[k, 0] = tr[k - 1, 0] * (1 + rs[k] + ar_stock[k])
    return tr


def test_sigma_window_bounds_and_hand_z():
    n, k = 150, 120
    rng = np.random.default_rng(0)
    ar = rng.normal(0, 0.01, n)
    ar[k - 1], ar[k - 62] = 0.5, 0.5                           # outside [k-61, k-2]: must not affect sigma
    ar[k] = 0.04
    tr = _tr_from_ar(ar, n)
    sig, nv, ar_star = pp.sigma_z(tr, 0, 1, k, [])
    exp = np.std(ar[k - 61:k - 1], ddof=1)
    assert nv == 60 and sig == pytest.approx(exp, rel=1e-9) and ar_star == pytest.approx(0.04, rel=1e-9)
    assert pp.zscore(ar_star, sig) == pytest.approx(0.04 / exp, rel=1e-9)


def test_sigma_excludes_other_events_and_min_50():
    n, k = 150, 120
    ar = np.random.default_rng(1).normal(0, 0.01, n)
    tr = _tr_from_ar(ar, n)
    others = [k - 50, k - 40, k - 30]                          # each removes 3 sessions -> 51 valid
    sig, nv, _ = pp.sigma_z(tr, 0, 1, k, others)
    keep = [x for x in range(k - 61, k - 1) if not any(abs(x - o) <= 1 for o in others)]
    assert nv == 51 and sig == pytest.approx(np.std(ar[keep], ddof=1), rel=1e-9)
    tr2 = tr.copy()
    tr2[k - 2, 0] = np.nan                                     # kills AR(k-2) (AR(k-1) is outside): 50 -> valid
    assert pp.sigma_z(tr2, 0, 1, k, others)[1] == 50 and pp.sigma_z(tr2, 0, 1, k, others)[0] is not None
    tr3 = tr.copy()
    tr3[k - 10, 0] = np.nan                                    # kills AR(k-10), AR(k-9): 49 -> rejected
    sig3, nv3, _ = pp.sigma_z(tr3, 0, 1, k, others)
    assert nv3 == 49 and sig3 is None


def test_threshold_is_inclusive_at_2():
    assert pp.is_signal(2.0) and not pp.is_signal(1.999) and pp.is_signal(5.0) and not pp.is_signal(-3.0)


# ------------------------------------------------------------------ share accounting (spec §6)

def _arrays(n=8):
    return np.full(n, 100.0), np.ones(n), np.zeros(n)


def test_dividend_then_split():
    o, q, d = _arrays()
    d[2], q[4], o[5] = 1.0, 2.0, 55.0
    assert pp.window_return(o, q, d, 0, 5) == pytest.approx((55 * 2 + 1) / 100 - 1)


def test_split_then_dividend():
    o, q, d = _arrays()
    q[2], d[4], o[5] = 2.0, 0.5, 55.0                          # dividend per post-split share, 2 shares held
    assert pp.window_return(o, q, d, 0, 5) == pytest.approx((55 * 2 + 2 * 0.5) / 100 - 1)


def test_ex_date_at_entry_excluded_at_exit_included():
    o, q, d = _arrays()
    d[0], d[5] = 5.0, 1.0
    assert pp.window_return(o, q, d, 0, 5) == pytest.approx(1 / 100)


def test_net_ar20_costs():
    assert pp.ar20(0.10, 0.02, 0.0) == pytest.approx(0.08)
    assert pp.ar20(0.10, 0.02, 0.0005) == pytest.approx(1.10 * 0.9995 / 1.0005 - 1 - 0.02)


# ------------------------------------------------------------------ price stage on synthetic MarketData

def _market(n=400, jump_at=(), seed=3):
    rng = np.random.default_rng(seed)
    r_spy = rng.normal(0.0003, 0.008, n)
    r_a = r_spy + rng.normal(0.0002, 0.01, n)
    for k, j in jump_at:
        r_a[k] += j
    c_spy, c_a = 100 * np.cumprod(1 + r_spy), 50 * np.cumprod(1 + r_a)
    o_spy, o_a = c_spy * (1 + rng.normal(0, 0.002, n)), c_a * (1 + rng.normal(0, 0.002, n))
    close, opn = np.column_stack([c_a, c_spy]), np.column_stack([o_a, o_spy])
    return MarketData(SESS[:n], ("AAA", "SPY"), opn, close, np.ones((n, 2)), np.zeros((n, 2)))


def _events(data, ks):
    return [{"id": f"e{i}", "ticker": "AAA", "s_star": data.sessions[k]} for i, k in enumerate(ks)]


def test_signal_entry_next_open_exit_20_sessions():
    data = _market(jump_at=[(150, 0.08), (250, 0.001)])
    evs = _events(data, [150, 250])
    react = {"AAA": [(e["id"], e["s_star"]) for e in evs]}
    sig = pp.signals(evs, react, {"R": data}, list(data.sessions))
    s1 = sig[0]
    assert s1["reason"] is None and s1["eplus"] and s1["z"] >= 2.0
    assert s1["entry_session"] == data.sessions[151].isoformat() and s1["exit_session"] == data.sessions[171].isoformat()
    assert sig[1]["reason"] is None and not sig[1]["eplus"]
    out = pp.outcomes(sig, react, {"R": data}, list(data.sessions))
    o1 = next(o for o in out["events"] if o["id"] == "e0")
    o, j, spy = data.open, 0, 1
    assert o1["R_stock"] == pytest.approx(o[171, j] / o[151, j] - 1)
    assert o1["R_spy"] == pytest.approx(o[171, spy] / o[151, spy] - 1)


def test_no_history_and_past_end():
    data = _market()
    sig = pp.signals(_events(data, [40, 390]), {"AAA": []}, {"R": data}, list(data.sessions))
    assert [s["reason"] for s in sig] == ["NO_HISTORY", "PAST_END"]


def test_no_look_ahead_truncation_and_perturbation():
    data = _market(jump_at=[(200, 0.07)])
    k = 200
    evs = _events(data, [k])
    react = {"AAA": [(evs[0]["id"], evs[0]["s_star"])]}
    full = pp.signal_core(data, tr_index(data), 0, 1, k, [])
    trunc = data.truncate(k)
    t = pp.signal_core(trunc, tr_index(trunc), 0, 1, k, [])
    pert = MarketData(data.sessions, data.tickers, data.open.copy(), data.close.copy(), data.q.copy(), data.d.copy())
    pert.open[k + 1:] *= 3.0
    pert.close[k + 1:] *= 0.3
    pert.d[k + 5, 0] = 7.0
    p = pp.signal_core(pert, tr_index(pert), 0, 1, k, [])
    for key in ("sigma", "n_sigma", "ar_star", "z", "eplus"):
        assert full[key] == pytest.approx(t[key]) and full[key] == pytest.approx(p[key])
    a = pp.signals(evs, react, {"R": data}, list(data.sessions))[0]
    b = pp.signals(evs, react, {"R": pert}, list(data.sessions))[0]
    assert (a["z"], a["eplus"], a["entry_session"]) == (b["z"], b["eplus"], b["entry_session"])


def test_baseline_windows_exclude_event_windows():
    starts = pp.baseline_starts(first=100, last=300, reactions=[150], n=400)
    assert all(not (t - 1 <= 150 + 21 and 150 - 1 <= t + 20) for t in starts)
    assert 128 in starts and 129 not in starts and 172 not in starts and 173 in starts
    assert min(starts) == 100 and max(starts) == 300


def test_determinism_of_price_stage():
    data = _market(jump_at=[(150, 0.08), (250, 0.06)])
    evs = _events(data, [150, 250])
    react = {"AAA": [(e["id"], e["s_star"]) for e in evs]}
    runs = []
    for _ in range(2):
        sig = pp.signals(evs, react, {"R": data}, list(data.sessions))
        runs.append(pp.canonical({"s": sig, "o": pp.outcomes(sig, react, {"R": data}, list(data.sessions))}))
    assert runs[0] == runs[1]


def test_portfolio_diagnostic_holds_10pct_for_20_sessions():
    data = _market(jump_at=[(150, 0.08), (250, 0.06)])
    evs = _events(data, [150, 250])
    react = {"AAA": [(e["id"], e["s_star"]) for e in evs]}
    sig = pp.signals(evs, react, {"R": data}, list(data.sessions))
    port = pp.portfolio(sig, {"R": data}, {"5bps": 0.0005})
    st = port["R"]["results"]["5bps"]["strategy"]
    assert port["R"]["events"] == 2 and st["trades"] == 4                 # one buy and one sell per event
    assert st["exposure"]["max"] == pytest.approx(0.10, abs=0.02)


# ------------------------------------------------------------------ statistics and decision (spec §15, §16)

def test_t_quantile_table_values():
    assert pp.t_ppf(0.95, 20) == pytest.approx(1.7247, abs=1e-4)
    assert pp.t_ppf(0.95, 40) == pytest.approx(1.6839, abs=1e-4)
    assert pp.t_ppf(0.95, 1) == pytest.approx(6.3138, abs=1e-3)


def test_cr1_cluster_se_by_hand():
    m, se, g = pp.cr1_mean([1.0, 2.0, 3.0, 4.0], ["a", "a", "b", "b"])
    assert (m, g) == (2.5, 2) and se == pytest.approx(1.0)


def test_quarter_label():
    assert pp.quarter(date(2020, 3, 31)) == "2020Q1" and pp.quarter(date(2020, 10, 1)) == "2020Q4"


GOOD = dict(G=30, mean5=0.01, lb5=0.002, mean10=0.009, mean_ex5=0.004, mean_ex_ticker=0.006, mean_R=0.01, mean_H=0.01)


def test_decision_table():
    assert pp.decide(**GOOD)["decision"] == "PASS"
    assert pp.decide(**{**GOOD, "G": 19})["decision"] == "INCONCLUSIVE"
    for k, v, c in [("lb5", 0.0, "C1"), ("mean5", 0.0049, "C2"), ("mean10", -1e-6, "C3"), ("mean_ex5", 0.0, "C4"),
                    ("mean_ex_ticker", -0.001, "C5"), ("mean_H", 0.0, "C6")]:
        r = pp.decide(**{**GOOD, k: v})
        assert r["decision"] == "FAIL" and r[c] is False
    assert pp.decide(**{**GOOD, "mean_R": None})["decision"] == "INCONCLUSIVE"
