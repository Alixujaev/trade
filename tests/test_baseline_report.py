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


def test_largest_win_usd_uses_wins_only() -> None:
    # all trades lose -> no largest win (not the least-negative pnl)
    assert trade_stats(_tr([-1.0, -2.0]))["largest_win_usd"] is None
    # breakeven row (r=0) has the biggest pnl; largest win must come from the winners only
    s = trade_stats(_tr([2.0, 0.0, 1.0], net_r=[1.0, 5.0, 0.5]))
    assert s["largest_win_usd"] == 1000.0
    assert s["largest_loss_usd"] is None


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


# ---------------------------------------------------------------- engine-derived (Task 3)
from datetime import date  # noqa: E402

from backtest.baseline_report import (  # noqa: E402
    build_trade_frame,
    fill_realism,
    reconcile,
    regime_names,
    risk_stats,
    segment_metrics,
    session_frame,
)
from backtest.portfolio import PortfolioConfig, SymbolData, build_candidates, simulate_portfolio  # noqa: E402
from smc.types import StructureState, TradeSetup  # noqa: E402


def _df(rows: list[tuple[float, float, float, float]], start: str = "2024-01-01") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq="D", tz="UTC")
    return pd.DataFrame(
        [{"open": o, "high": h, "low": lo, "close": c, "volume": 1000.0} for o, h, lo, c in rows], index=idx
    )


def _setup(df: pd.DataFrame, pos: int, stop: float, target: float) -> TradeSetup:
    return TradeSetup(
        entry_ts=df.index[pos], entry_price=float(df["close"].iloc[pos]), stop_price=stop, target_price=target,
        direction=StructureState.BULLISH, entry_index_pos=pos, reason="BREAKOUT_RETEST@t", target_source="fallback",
    )


# A: entry close 100 @bar0, stop 95, target 110 hit @bar2 (high 111).
_A = _df([(99, 101, 98, 100), (100, 104, 99, 103), (103, 111, 102, 108), (108, 109, 107, 108)])
# B: entry close 50 @bar1, stop 48; bar2 gaps to open 47 (< stop) -> stop exit @48, gap-through.
_B = _df([(50, 51, 49, 50), (50, 51, 49.5, 50), (47, 48.5, 46, 47.5), (47, 48, 46, 47)])


def _run(commission: float, slippage: float):
    syms = [SymbolData("A", _A, [_setup(_A, 0, 95.0, 110.0)]), SymbolData("B", _B, [_setup(_B, 1, 48.0, 60.0)])]
    cfg = PortfolioConfig(commission_pct=commission, slippage_pct=slippage)
    res = simulate_portfolio(syms, cfg=cfg)
    cands, _ = build_candidates(syms, cfg=cfg)
    regime = pd.Series("NEUTRAL", index=_A.index)
    tr = build_trade_frame(res, cands, regime)
    ses = session_frame(res, tr, {"A": _A["close"], "B": _B["close"]}, regime)
    return syms, res, tr, ses


def test_gross_trade_accounting_and_sizing() -> None:
    _, res, tr, _ = _run(0.0, 0.0)
    a = tr[tr.symbol == "A"].iloc[0]
    assert a.shares == pytest.approx(200.0)            # 1% * 100,000 / (100 - 95)
    assert a.planned_risk == pytest.approx(1000.0)
    assert a.pnl == pytest.approx(2000.0)              # 200 * (110 - 100)
    assert a.r == pytest.approx(2.0) and a.net_r == pytest.approx(2.0)
    assert a.exit_reason == "target" and a.hold_sessions == 2
    assert a.risk_pct_at_entry == pytest.approx(0.01)
    b = tr[tr.symbol == "B"].iloc[0]
    assert b.shares == pytest.approx(500.0)            # 1000 / (50 - 48)
    assert b.r == pytest.approx(-1.0) and b.pnl == pytest.approx(-1000.0)


def test_net_costs_follow_existing_model() -> None:
    _, _, tr, _ = _run(0.0005, 0.0005)
    a = tr[tr.symbol == "A"].iloc[0]
    eff_in, eff_out = 100 * 1.0005, 110 * (1 - 0.0005)
    expected = 200 * (eff_out - eff_in) - 0.0005 * 200 * (eff_in + eff_out)
    assert a.pnl == pytest.approx(expected)            # 1958.0005
    assert a.r == pytest.approx(2.0)                   # price-only R unchanged by costs
    assert a.net_r == pytest.approx(expected / 1000.0)


def test_session_frame_reconciles_with_engine() -> None:
    _, res, tr, ses = _run(0.0005, 0.0005)
    assert ses["open_positions"].tolist() == res.concurrency_samples
    assert len(ses) == len(res.timeline)
    assert ses["equity"].tolist() == res.equity_curve


def test_reconcile_all_pass_and_exit_after_entry() -> None:
    _, res, tr, ses = _run(0.0005, 0.0005)
    checks = reconcile(res, tr, ses, entry_start=date(2024, 1, 1), entry_end=date(2024, 1, 4))
    assert all(checks.values()), checks
    assert (tr.exit_ts > tr.entry_ts).all()


def test_reconcile_flags_entry_outside_window() -> None:
    _, res, tr, ses = _run(0.0, 0.0)
    checks = reconcile(res, tr, ses, entry_start=date(2024, 1, 2), entry_end=date(2024, 1, 4))
    assert checks["entries_inside_window"] is False


def test_fill_realism_counts_gap_through_stop() -> None:
    _, _, tr, _ = _run(0.0, 0.0)
    fr = fill_realism(tr, {"A": _A, "B": _B})
    assert fr["n_stop_exits"] == 1 and fr["n_gap_through"] == 1
    assert fr["mean_r_if_filled_at_open_gap_trades"] == pytest.approx((47 - 50) / 2)   # -1.5R vs -1.0R booked
    assert fr["total_r_shortfall"] == pytest.approx(-0.5)


def test_risk_stats_and_segment_metrics_shape() -> None:
    syms, res, tr, ses = _run(0.0005, 0.0005)
    rs = risk_stats(tr, ses, res)
    assert rs["max_risk_pct_at_entry"] == pytest.approx(0.01)
    assert rs["max_simultaneous_positions"] == 2
    assert rs["position_sessions_by_ticker"] == {"A": 3, "B": 2}
    m = segment_metrics(res, tr, ses, {"A": _A, "B": _B}, [], entry_start=date(2024, 1, 1), entry_end=date(2024, 1, 4))
    for key in ("engine", "trades", "r", "net_r", "equity", "streaks", "risk", "breakdowns", "fill_realism",
                "benchmarks", "reconciliation"):
        assert key in m
    assert set(m["breakdowns"]) == {"ticker", "year", "quarter", "spy_regime", "direction"}
    assert m["breakdowns"]["direction"][0]["direction"] == "LONG"


def test_regime_names_maps_enum() -> None:
    df = _df([(10, 11, 9, 10)] * 5)
    names = regime_names(df)
    assert set(names.unique()) <= {"BULLISH", "NEUTRAL", "BEARISH"}
    assert (names == "NEUTRAL").all()                  # warmup -> NEUTRAL


def test_open_risk_cap_fails_when_entry_time_cap_exceeded() -> None:
    _, res, tr, ses = _run(0.0, 0.0)
    bad = tr.copy()
    bad.loc[bad.symbol == "B", "planned_risk"] = 20_000.0   # entry-time open risk > 10% of 100k
    checks = reconcile(res, bad, ses, entry_start=date(2024, 1, 1), entry_end=date(2024, 1, 4))
    assert checks["open_risk_within_cap"] is False


def test_open_risk_cap_ignores_later_equity_drop() -> None:
    _, res, tr, ses = _run(0.0, 0.0)
    ok = ses.copy()
    # Equity realized later falls so all-session open risk exceeds 10% of it; entry-time cap still holds.
    ok["realized_equity_before_entries"] = 5_000.0
    assert (ok["open_risk"] > 0.10 * ok["realized_equity_before_entries"]).any()
    checks = reconcile(res, tr, ok, entry_start=date(2024, 1, 1), entry_end=date(2024, 1, 4))
    assert checks["open_risk_within_cap"] is True
