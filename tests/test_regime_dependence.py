"""tests/test_regime_dependence.py: time / SPY-regime dependence diagnostic `regime-dependence-v1` (synthetic only)."""

from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import backtest.concentration_robustness as cr
import backtest.regime_dependence as rd
from backtest.baseline_report import bootstrap_mean_ci
from backtest.v2.forward import lf_sha256

ROOT = Path(__file__).resolve().parent.parent


def spy(closes, start="2017-01-02"):
    idx = pd.DatetimeIndex(pd.bdate_range(start, periods=len(closes)), tz="UTC") + pd.Timedelta(hours=5)
    return pd.Series(np.asarray(closes, dtype=float), index=idx, name="close")


# ---------------------------------------------------------------- frozen constants / decision rule

def test_frozen_constants() -> None:
    assert rd.EXPERIMENT_ID == "regime-dependence-v1"
    assert rd.MIN_N == 30 and rd.MATERIAL_R == 0.10
    assert (rd.SMA_FAST, rd.SMA_SLOW) == (50, 200)
    assert rd.EPISODE == cr.EPISODE_2020
    assert rd.VOLATILITY_STATUS == "VOLATILITY_REGIME_NOT_RUN — NO_FROZEN_LEAKAGE_FREE_DEFINITION"
    assert rd.LABELS == ("INTEGRITY_FAILURE", "REGIME_DEPENDENCE_SUPPORTED", "INCONCLUSIVE",
                         "TIME_CONCENTRATION_ONLY", "REGIME_DEPENDENCE_NOT_SUPPORTED")


# ---------------------------------------------------------------- trend label: rule, window, lookahead

def test_bullish_bearish_neutral_and_boundaries() -> None:
    up = spy(np.linspace(100, 300, 260))
    lab = rd.trend_label(up, up.index[-1])
    assert lab["trend_regime"] == "BULLISH"
    down = spy(np.linspace(300, 100, 260))
    assert rd.trend_label(down, down.index[-1])["trend_regime"] == "BEARISH"
    flat = spy([100.0] * 260)                     # close == SMA200 and SMA50 == SMA200 -> neither strict -> NEUTRAL
    assert rd.trend_label(flat, flat.index[-1])["trend_regime"] == "NEUTRAL"
    # close above SMA200 but SMA50 below SMA200 -> NEUTRAL
    mixed = spy(list(np.linspace(300, 100, 255)) + [400.0] * 5)
    m = rd.trend_label(mixed, mixed.index[-1])
    assert m["close_over_sma200"] > 0 and m["sma50_over_sma200"] < 0 and m["trend_regime"] == "NEUTRAL"


def test_label_uses_only_prior_sessions_and_exact_windows() -> None:
    s = spy(np.arange(1, 262, dtype=float))       # 261 sessions
    t = s.index[-1]
    lab = rd.trend_label(s, t)
    prior = s.iloc[:-1]                           # the entry session itself is excluded
    assert lab["asof"] == prior.index[-1]
    assert lab["sma200"] == pytest.approx(prior.iloc[-200:].mean())
    assert lab["sma50"] == pytest.approx(prior.iloc[-50:].mean())
    assert lab["close_over_sma200"] == pytest.approx(prior.iloc[-1] / prior.iloc[-200:].mean() - 1)
    # changing the entry bar or any later bar never changes the label
    s2 = s.copy()
    s2.iloc[-1] = 1e9
    s3 = pd.concat([s2, spy([1e-6] * 5, start="2018-01-01")])
    assert rd.trend_label(s2, t) == lab == rd.trend_label(s3, t)


def test_insufficient_history_and_nan_are_unlabeled() -> None:
    s = spy(np.arange(1, 201, dtype=float))       # 200 sessions -> only 199 before the last
    assert rd.trend_label(s, s.index[-1])["trend_regime"] == "UNLABELED"
    assert rd.trend_label(s, s.index[0] - pd.Timedelta(days=3))["trend_regime"] == "UNLABELED"
    s201 = spy(np.arange(1, 202, dtype=float))    # exactly 200 prior sessions -> labeled
    assert rd.trend_label(s201, s201.index[-1])["trend_regime"] == "BULLISH"
    n = s201.copy()
    n.iloc[-10] = np.nan
    assert rd.trend_label(n, n.index[-1])["trend_regime"] == "UNLABELED"


# ---------------------------------------------------------------- attribution and reconciliation

def trades(rows):
    df = pd.DataFrame(rows, columns=["symbol", "entry_ts", "net_r"])
    df["entry_ts"] = pd.to_datetime(df["entry_ts"], utc=True) + pd.Timedelta(hours=5)
    df["exit_ts"] = df["entry_ts"] + pd.Timedelta(days=3)
    return df


def test_label_trades_one_label_each_and_reconciles() -> None:
    s = spy(np.linspace(100, 300, 400))
    tr = trades([("A", "2017-03-01", 1.0), ("B", "2017-12-01", -1.0), ("C", "2018-06-01", 2.0),
                 ("C", "2018-06-04", -1.0)])
    lab = rd.label_trades(tr, s)
    assert len(lab) == len(tr) and not lab.duplicated(["symbol", "entry_ts"]).any()
    assert set(lab["trend_regime"]) <= {"BULLISH", "BEARISH", "NEUTRAL", "UNLABELED"}
    assert (lab.loc[lab.entry_ts < s.index[200], "trend_regime"] == "UNLABELED").all()
    assert lab["net_r"].sum() == pytest.approx(tr["net_r"].sum())


def test_regime_table_partition_and_removal() -> None:
    lab = pd.DataFrame({"symbol": list("abcdefg"), "entry_ts": pd.date_range("2018-01-01", periods=7, tz="UTC"),
                        "net_r": [2.0, -1.0, 2.0, -1.0, -1.0, 1.5, 0.5],
                        "trend_regime": ["BULLISH", "BULLISH", "BULLISH", "NEUTRAL", "NEUTRAL", "BEARISH",
                                         "UNLABELED"]})
    t = rd.regime_table(lab, "trend_regime")
    assert sum(r["n"] for r in t.values()) == 7
    assert t["BULLISH"]["mean"] == pytest.approx(1.0) and t["BULLISH"]["win_rate"] == pytest.approx(2 / 3)
    assert t["NEUTRAL"]["profit_factor_r"] == 0.0 and t["BULLISH"]["profit_factor_r"] == pytest.approx(4.0)
    assert t["BEARISH"]["profit_factor_r"] is None              # no losses -> undefined (baseline r_stats rule)
    assert (t["BULLISH"]["ci_lo"], t["BULLISH"]["ci_hi"]) == bootstrap_mean_ci(np.array([2.0, -1.0, 2.0]))
    rem = rd.regime_removal(lab, "trend_regime")
    assert rem["removed"]["NEUTRAL"]["n"] == 5
    assert rem["removed"]["NEUTRAL"]["mean"] == pytest.approx(np.mean([2.0, -1.0, 2.0, 1.5, 0.5]))
    assert rem["best_regime_posthoc"] == "BEARISH"   # highest mean among labeled regimes (post-hoc)


def test_annual_table() -> None:
    tr = trades([("A", "2017-03-01", 1.0), ("B", "2017-12-01", -1.0), ("C", "2018-06-01", 2.0)])
    a = {r["period"]: r for r in rd.annual_table(tr)}
    assert a["2017"]["n"] == 2 and a["2017"]["median"] == 0.0 and a["2017"]["win_rate"] == 0.5
    assert a["2018"]["total"] == 2.0
    assert sum(r["n"] for r in a.values()) == 3


# ---------------------------------------------------------------- decision rule (frozen before the run)

def tab(**means_n):
    return {k: {"n": n, "mean": m} for k, (m, n) in means_n.items()}


def test_dimension_supports_only_if_material_consistent_and_not_episode() -> None:
    p1 = tab(BULLISH=(0.6, 140), NEUTRAL=(-0.3, 50), BEARISH=(0.3, 15))
    p2 = tab(BULLISH=(0.5, 120), NEUTRAL=(0.2, 30), BEARISH=(0.0, 1))
    p1x = tab(BULLISH=(0.6, 130), NEUTRAL=(0.1, 35), BEARISH=(0.3, 10))
    a = rd.assess_dimension(p1, p2, p1x)
    assert a["evaluable"] and a["supports"]
    assert rd.assess_dimension(p1, tab(BULLISH=(0.5, 120), NEUTRAL=(0.6, 30)), p1x)["supports"] is False  # order flips
    assert rd.assess_dimension(p1, tab(BULLISH=(0.5, 120), NEUTRAL=(0.45, 30)), p1x)["supports"] is False  # < 0.10
    assert rd.assess_dimension(p1, p2, tab(BULLISH=(0.6, 130), NEUTRAL=(0.55, 35)))["supports"] is False  # episode
    assert rd.assess_dimension(p1, p2, tab(BULLISH=(0.6, 130), NEUTRAL=(0.1, 29)))["supports"] is False  # n<30 ex-ep
    ne = rd.assess_dimension(p1, tab(BULLISH=(0.5, 120), NEUTRAL=(0.2, 29)), p1x)
    assert ne["evaluable"] is False and ne["supports"] is False


def test_time_variation_clear() -> None:
    assert rd.time_variation_clear([[{"n": 30, "mean": 0.1}, {"n": 40, "mean": 0.2}]]) is True
    assert rd.time_variation_clear([[{"n": 30, "mean": 0.1}, {"n": 40, "mean": 0.19}]]) is False
    assert rd.time_variation_clear([[{"n": 29, "mean": 0.1}, {"n": 40, "mean": 0.9}]]) is False


@pytest.mark.parametrize("ok,dims,time_clear,stable,label", [
    (False, [{"evaluable": True, "supports": True}], True, True, "INTEGRITY_FAILURE"),
    (True, [{"evaluable": True, "supports": True}], True, True, "REGIME_DEPENDENCE_SUPPORTED"),
    (True, [{"evaluable": False, "supports": False}], True, True, "INCONCLUSIVE"),
    (True, [{"evaluable": True, "supports": False}], True, True, "TIME_CONCENTRATION_ONLY"),
    (True, [{"evaluable": True, "supports": False}], False, True, "REGIME_DEPENDENCE_NOT_SUPPORTED"),
    (True, [{"evaluable": True, "supports": False}], False, False, "INCONCLUSIVE"),
])
def test_decide_order(ok, dims, time_clear, stable, label) -> None:
    assert rd.decide(integrity_ok=ok, dimensions=dims, time_clear=time_clear, removal_stable=stable) == label


# ---------------------------------------------------------------- integrity

def test_pins_and_baseline_artifacts_unchanged() -> None:
    from backtest.baseline_data import BOUNDARY, PINS
    assert (PINS["P1"].entry_start, PINS["P1"].entry_end) == (date(2016, 1, 4), date(2022, 12, 30))
    assert (PINS["P2"].entry_start, PINS["P2"].entry_end) == (date(2023, 1, 3), date(2026, 6, 2))
    assert BOUNDARY == date(2026, 6, 2)
    spec = importlib.util.spec_from_file_location("pcd_pins", ROOT / "scripts" / "portfolio_constraint_diagnostic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    base = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
    for rel, h in m.BASELINE_PINNED_SHA256.items():
        assert lf_sha256(base / rel) == h, rel


def test_module_has_no_data_or_network_access() -> None:
    src = (ROOT / "backtest" / "regime_dependence.py").read_text(encoding="utf-8")
    for banned in ("yfinance", "alpaca", "requests", "load_segment", "read_parquet", "socket"):
        assert banned not in src, banned


def test_analysis_deterministic() -> None:
    s = spy(np.linspace(100, 300, 400))
    tr = trades([("A", "2017-11-01", 1.0), ("B", "2017-12-01", -1.0), ("C", "2018-06-01", 2.0)])
    a = rd.json_bytes(rd.analyze_period(tr, s))
    b = rd.json_bytes(rd.analyze_period(tr.sample(frac=1.0, random_state=1), s))
    assert a == b
