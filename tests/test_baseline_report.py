"""tests/test_baseline_report.py: backtest/baseline_report.py (hand-computed fixtures)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backtest.baseline_report import (
    bootstrap_mean_ci,
    breakdown,
    classify,
    drawdown_stats,
    r_drawdown,
    r_stats,
    streaks,
    trade_stats,
)


def _tr(r: list[float], net_r: list[float] | None = None, **extra) -> pd.DataFrame:
    n = len(r)
    d = {
        "r": r, "net_r": net_r if net_r is not None else r, "pnl": [x * 1000 for x in (net_r or r)],
        "hold_sessions": list(range(1, n + 1)), "hold_days": [1.5 * (i + 1) for i in range(n)],
        "exit_reason": ["target" if x > 0 else "stop" for x in r], "target_source": ["fallback"] * n,
    }
    d.update(extra)
    return pd.DataFrame(d)


def test_trade_stats_counts_and_extremes() -> None:
    s = trade_stats(_tr([2.0, -1.0, 0.0, 1.0, -1.0]))
    assert (s["n_trades"], s["n_wins"], s["n_losses"], s["n_breakeven"]) == (5, 2, 2, 1)
    assert s["win_rate"] == pytest.approx(0.4)
    assert s["avg_win_r"] == pytest.approx(1.5) and s["median_win_r"] == pytest.approx(1.5)
    assert s["avg_loss_r"] == pytest.approx(-1.0)
    assert s["largest_win_r"] == 2.0 and s["largest_loss_r"] == -1.0
    assert s["largest_win_usd"] == 2000.0 and s["largest_loss_usd"] == -1000.0
    assert s["avg_hold_sessions"] == pytest.approx(3.0) and s["max_hold_sessions"] == 5
    assert s["max_hold_days"] == pytest.approx(7.5)
    assert s["exits_by_reason"] == {"stop": 3, "target": 2}
    assert s["n_net_wins"] == 2


def test_trade_stats_empty() -> None:
    s = trade_stats(_tr([]))
    assert s["n_trades"] == 0 and s["win_rate"] is None and s["avg_win_r"] is None


def test_r_stats_expectancy_payoff_pf() -> None:
    s = r_stats(pd.Series([2.0, -1.0, 0.0, 1.0, -1.0]))
    assert s["mean_r"] == pytest.approx(0.2) and s["expectancy_r"] == pytest.approx(0.2)
    assert s["median_r"] == 0.0 and s["total_r"] == pytest.approx(1.0)
    assert s["std_r"] == pytest.approx(np.std([2, -1, 0, 1, -1], ddof=1))
    # win-rate form: 0.4*1.5 + 0.4*(-1.0) = 0.2
    assert s["expectancy_r_winrate_form"] == pytest.approx(0.2)
    assert s["payoff_ratio"] == pytest.approx(1.5)
    assert s["profit_factor_r"] == pytest.approx(1.5)
    lo, hi = s["mean_r_ci95"]
    assert lo < 0.2 < hi


def test_bootstrap_is_deterministic() -> None:
    x = np.array([1.0, -1.0, 2.0, -1.0, 0.5])
    assert bootstrap_mean_ci(x) == bootstrap_mean_ci(x)
    assert bootstrap_mean_ci(np.array([])) == (None, None)


def test_drawdown_duration_and_recovery() -> None:
    idx = pd.date_range("2024-01-01", periods=7, freq="D", tz="UTC")
    eq = pd.Series([100, 110, 99, 88, 95, 110, 120], index=idx, dtype=float)
    d = drawdown_stats(eq)
    assert d["max_drawdown_pct"] == pytest.approx(20.0)
    assert d["peak_session"] == "2024-01-02" and d["trough_session"] == "2024-01-04"
    assert d["recovery_session"] == "2024-01-06"
    assert d["drawdown_sessions"] == 2 and d["recovery_sessions"] == 2
    assert d["longest_underwater_sessions"] == 3


def test_drawdown_not_recovered() -> None:
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    d = drawdown_stats(pd.Series([100.0, 90.0, 95.0], index=idx))
    assert d["recovery_session"] is None and d["recovery_sessions"] is None
    assert d["longest_underwater_sessions"] == 2


def test_streaks_and_r_drawdown() -> None:
    r = pd.Series([1.0, 1.0, -1.0, -1.0, -1.0, 0.0, 2.0])
    assert streaks(r) == {"max_win_streak": 2, "max_loss_streak": 3}
    assert r_drawdown(r) == pytest.approx(3.0)
    assert r_drawdown(pd.Series([], dtype=float)) == 0.0


def test_breakdown_sums_to_total_and_flags_small_samples() -> None:
    tr = _tr([2.0, -1.0, 1.0], symbol=["A", "B", "A"])
    rows = breakdown(tr, "symbol")
    assert [r["symbol"] for r in rows] == ["A", "B"]
    a = rows[0]
    assert a["n"] == 2 and a["win_rate"] == 1.0 and a["expectancy_r"] == pytest.approx(1.5)
    assert a["total_r"] == pytest.approx(3.0) and a["small_sample"] is True
    assert sum(r["n"] for r in rows) == len(tr)


@pytest.mark.parametrize(
    "segs, ok, expected",
    [
        ({"P1": dict(net_trades=29, gross_mean_r=0.5, gross_ci_hi=0.9),
          "P2": dict(net_trades=50, gross_mean_r=0.5, gross_ci_hi=0.9)}, True, "NEEDS_DIAGNOSTIC"),
        ({"P1": dict(net_trades=40, gross_mean_r=0.5, gross_ci_hi=0.9),
          "P2": dict(net_trades=50, gross_mean_r=0.5, gross_ci_hi=0.9)}, False, "NEEDS_DIAGNOSTIC"),
        ({"P1": dict(net_trades=40, gross_mean_r=-0.1, gross_ci_hi=0.04),
          "P2": dict(net_trades=50, gross_mean_r=0.0, gross_ci_hi=0.05)}, True, "REJECT"),
        ({"P1": dict(net_trades=40, gross_mean_r=-0.1, gross_ci_hi=0.04),
          "P2": dict(net_trades=50, gross_mean_r=-0.1, gross_ci_hi=0.06)}, True, "KEEP_FOR_ITERATION"),
        ({"P1": dict(net_trades=40, gross_mean_r=0.1, gross_ci_hi=0.3),
          "P2": dict(net_trades=50, gross_mean_r=-0.2, gross_ci_hi=0.0)}, True, "KEEP_FOR_ITERATION"),
    ],
)
def test_classify_follows_spec_section_8(segs, ok, expected) -> None:
    assert classify(segs, integrity_ok=ok) == expected
