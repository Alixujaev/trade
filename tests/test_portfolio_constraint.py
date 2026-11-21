"""tests/test_portfolio_constraint.py: portfolio-constraint diagnostic `portfolio-constraint-v1`.

Spec: docs/portfolio-constraint-diagnostic-v1-spec-2026-11-22.md (frozen at 174f746). Every test uses synthetic
symbols, synthetic candidates or stubs. No test loads a pinned snapshot, calls the real baseline runner or touches
the network; the runner's two-pass test monkeypatches the segment loader with synthetic data.
"""

from __future__ import annotations

from datetime import date
import hashlib
import importlib.util
import json
from pathlib import Path
import socket

import numpy as np
import pandas as pd
import pytest

import backtest.portfolio_constraint as pc
from backtest.baseline_report import build_trade_frame, r_stats, segment_metrics, session_frame
from backtest.portfolio import (
    PortfolioConfig,
    SymbolData,
    build_candidates,
    build_timeline,
    simulate_portfolio,
)
from smc.types import StructureState, TradeSetup

ROOT = Path(__file__).resolve().parent.parent
NET = (0.0005, 0.0005)


# ---------------------------------------------------------------- synthetic fixtures

def _dates(start: str, n: int) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.bdate_range(start, periods=n), tz="UTC") + pd.Timedelta(hours=5)


def make_symbol(sym: str, *, start: str = "2017-03-01", n: int = 12, signals=(), lows=None, highs=None,
                price: float = 100.0) -> SymbolData:
    """Flat synthetic ticker at `price`. `lows`/`highs` override single bars ({index: value}).
    `signals` = [(entry_index_pos, stop, target)] with entry at `price`."""
    idx = _dates(start, n)
    df = pd.DataFrame({"open": price, "high": price, "low": price, "close": price, "volume": 1e6}, index=idx)
    for i, v in (lows or {}).items():
        df.iloc[i, df.columns.get_loc("low")] = v
    for i, v in (highs or {}).items():
        df.iloc[i, df.columns.get_loc("high")] = v
    sigs = [TradeSetup(entry_ts=idx[i], entry_price=price, stop_price=stop, target_price=target,
                       direction=StructureState.BULLISH, entry_index_pos=i, reason="BREAKOUT_RETEST@test",
                       target_source="fallback")
            for i, stop, target in signals]
    return SymbolData(symbol=sym, df=df, signals=sigs)


def a_frames(symbols, *, cost=NET):
    """The baseline runner's A composition on synthetic symbols (same calls as scripts/breakout_retest_baseline)."""
    cfg = PortfolioConfig(commission_pct=cost[0], slippage_pct=cost[1])
    result = simulate_portfolio(symbols, cfg=cfg)
    cands, degen = build_candidates(symbols, cfg=cfg)
    trades = build_trade_frame(result, cands, pd.Series(dtype=object))
    sessions = session_frame(result, trades, {s.symbol: s.df["close"] for s in symbols}, pd.Series(dtype=object))
    skipped = pd.DataFrame([{"symbol": s.symbol, "entry_ts": s.entry_ts, "reason": s.reason}
                            for s in result.skipped], columns=["symbol", "entry_ts", "reason"])
    return result, cands, degen, trades, sessions, skipped


def disp_for(symbols, *, cost=NET):
    result, cands, degen, trades, sessions, skipped = a_frames(symbols, cost=cost)
    ts_to_k = {ts: k for k, ts in enumerate(build_timeline(symbols))}
    d = pc.build_dispositions(cands, degen, trades, skipped, ts_to_k, commission=cost[0], slippage=cost[1])
    return d, (result, cands, degen, trades, sessions, skipped)


def row(d: pd.DataFrame, sym: str) -> pd.Series:
    r = d[d["symbol"] == sym]
    assert len(r) == 1
    return r.iloc[0]


# ---------------------------------------------------------------- frozen constants

def test_frozen_constants() -> None:
    assert pc.EXPERIMENT_ID == "portfolio-constraint-v1"
    assert pc.M == 0.10
    assert pc.NET_R_TOL == 1e-9
    assert pc.N_BOOT_DELTA == 10_000
    assert pc.RISK_RULE == 0.01 and pc.RISK_RULE_TOL == 1e-9
    assert pc.NOTIONAL_CAPITAL == 100_000.0
    assert pc.LABELS == ("INVALID_CONSTRAINT_DIAGNOSTIC", "EDGE_SIGN_DEPENDS_ON_CONSTRAINTS",
                         "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS", "CONSTRAINTS_NOT_MATERIAL")
    assert pc.A_DISPOSITIONS == ("executed", "symbol_already_open", "max_concurrent", "portfolio_risk_cap",
                                 "insufficient_capital", "equity<=0", "degenerate_setup")
    assert pc.C_DISPOSITIONS == ("executed", "symbol_lock", "degenerate_setup")
    assert pc.CAPACITY_REASONS == ("max_concurrent", "portfolio_risk_cap", "insufficient_capital", "equity<=0")
    assert pc.DISPOSITION_COLUMNS == [
        "symbol", "entry_ts", "A_disposition", "C_disposition", "A_capacity_skip", "A_size_reduced",
        "entry_index_pos", "exit_index_pos", "entry_k", "exit_k", "exit_reason", "r", "net_r"]


# ---------------------------------------------------------------- 9. net R

@pytest.mark.parametrize("shares", [1.0, 37.5, 1234.0])
def test_net_r_is_share_independent(shares: float) -> None:
    entry, stop, exit_, c, s = 100.0, 97.0, 106.0, 0.0005, 0.0005
    eff_in, eff_out = entry * (1 + s), exit_ * (1 - s)
    pnl = shares * (eff_out - eff_in) - c * shares * (eff_in + eff_out)
    assert pc.net_r(entry, stop, exit_, commission=c, slippage=s) == pytest.approx(
        pnl / (shares * (entry - stop)), abs=1e-12)


def test_net_r_gross_equals_r_multiple() -> None:
    assert pc.net_r(100.0, 98.0, 104.0, commission=0.0, slippage=0.0) == pytest.approx(2.0, abs=1e-15)
    assert pc.gross_r(100.0, 98.0, 98.0) == -1.0


def test_net_r_matches_baseline_trade_frame_within_tolerance() -> None:
    syms = [make_symbol("AAA", signals=[(1, 98.0, 104.0)], highs={4: 105.0}),
            make_symbol("BBB", signals=[(2, 95.0, 110.0)], lows={6: 94.0}),
            make_symbol("CCC", signals=[(1, 99.5, 101.0)])]  # end_of_data exit
    d, (_, _, _, trades, _, _) = disp_for(syms)
    assert pc.net_r_matches(d, trades)
    got = d.set_index("symbol")["net_r"]
    for t in trades.itertuples():
        assert abs(got[t.symbol] - t.net_r) <= 1e-9


def test_net_r_tolerance_is_enforced() -> None:
    syms = [make_symbol("AAA", signals=[(1, 98.0, 104.0)], highs={4: 105.0})]
    d, (_, _, _, trades, _, _) = disp_for(syms)
    bad = trades.copy()
    bad.loc[0, "net_r"] = bad.loc[0, "net_r"] + 2e-9
    assert not pc.net_r_matches(d, bad)
    ok = trades.copy()
    ok.loc[0, "net_r"] = ok.loc[0, "net_r"] + 5e-10
    assert pc.net_r_matches(d, ok)


# ---------------------------------------------------------------- 4. per-symbol lock (C)

def _cand_list(symbols):
    cands, _ = build_candidates(symbols, cfg=PortfolioConfig(commission_pct=NET[0], slippage_pct=NET[1]))
    return cands


def test_c_lock_blocks_overlap_and_exit_session_but_not_next_session() -> None:
    # sig0 enters 1, stops at 4; sig1 enters 3 (overlap); sig2 enters 4 (= exit session); sig3 enters 5
    sym = make_symbol("AAA", n=14, signals=[(1, 98.0, 120.0), (3, 98.0, 120.0), (4, 98.0, 120.0),
                                            (5, 90.0, 120.0)], lows={4: 97.0})
    cands = _cand_list([sym])
    assert [c.exit_index_pos for c in cands][:2] == [4, 4]  # sig2's own exit search starts after bar 4
    disp = pc.c_dispositions(cands)
    keys = [(c.symbol, c.entry_ts) for c in cands]
    assert [disp[k] for k in keys] == ["executed", "symbol_lock", "symbol_lock", "executed"]


def test_c_lock_is_per_symbol_only() -> None:
    a = make_symbol("AAA", signals=[(1, 98.0, 120.0)])
    b = make_symbol("BBB", signals=[(1, 98.0, 120.0), (2, 98.0, 120.0)])
    disp = pc.c_dispositions(_cand_list([a, b]))
    assert sorted(disp.values()) == ["executed", "executed", "symbol_lock"]


def test_c_lock_matches_portfolio_lock_when_no_capacity_binds() -> None:
    sym = make_symbol("AAA", n=14, signals=[(1, 50.0, 120.0), (3, 50.0, 120.0), (4, 50.0, 120.0),
                                            (5, 50.0, 120.0)], lows={4: 49.0})
    d, _ = disp_for([sym])
    assert d["A_disposition"].tolist() == ["executed", "symbol_already_open", "symbol_already_open", "executed"]
    assert d["C_disposition"].tolist() == ["executed", "symbol_lock", "symbol_lock", "executed"]
    assert pc.c_rule_ok(d) == {"lock_respected": True, "unlocked_all_executed": True, "dispositions_valid": True}
    assert pc.a_lock_consistent(d)


def test_c_rule_ok_detects_violations() -> None:
    sym = make_symbol("AAA", n=14, signals=[(1, 50.0, 120.0), (3, 50.0, 120.0)], lows={6: 49.0})
    d, _ = disp_for([sym])
    bad = d.copy()
    bad.loc[1, "C_disposition"] = "executed"
    assert pc.c_rule_ok(bad)["lock_respected"] is False
    bad2 = d.copy()
    bad2.loc[0, "C_disposition"] = "symbol_lock"
    assert pc.c_rule_ok(bad2)["unlocked_all_executed"] is False
    bad3 = d.copy()
    bad3.loc[0, "C_disposition"] = "max_concurrent"
    assert pc.c_rule_ok(bad3)["dispositions_valid"] is False


# ---------------------------------------------------------------- 5 / 8. max_concurrent removed in C

def test_max_concurrent_skips_in_a_are_executed_in_c() -> None:
    syms = [make_symbol(f"S{i:02d}", signals=[(1, 50.0, 200.0)]) for i in range(12)]
    d, _ = disp_for(syms)
    a = d["A_disposition"].value_counts().to_dict()
    assert a == {"executed": 10, "max_concurrent": 2}
    assert (d["C_disposition"] == "executed").all()
    assert d.loc[d["A_disposition"] == "max_concurrent", "A_capacity_skip"].all()
    open_a = pc.open_positions(d, "A", 12)
    open_c = pc.open_positions(d, "C", 12)
    assert open_a.max() == 10 and open_c.max() == 12


# ---------------------------------------------------------------- 6. cash constraint / resizing

def test_insufficient_capital_and_size_reduction_in_a_absent_in_c() -> None:
    # stop 0.5 % below entry: 1 % risk wants 200k notional -> equity-capped at 100k; the second same-day entry has
    # no free cash -> insufficient_capital.
    syms = [make_symbol("AAA", signals=[(1, 99.5, 101.0)]), make_symbol("BBB", signals=[(1, 99.5, 101.0)])]
    d, _ = disp_for(syms)
    assert row(d, "AAA")["A_disposition"] == "executed"
    assert row(d, "AAA")["A_size_reduced"] is True
    assert row(d, "BBB")["A_disposition"] == "insufficient_capital"
    assert pd.isna(row(d, "BBB")["A_size_reduced"])
    assert (d["C_disposition"] == "executed").all()
    # C's net R does not depend on the A size: both C trades have the same R
    assert row(d, "AAA")["net_r"] == row(d, "BBB")["net_r"]


def test_size_reduced_flag_uses_existing_rule() -> None:
    syms = [make_symbol("AAA", signals=[(1, 50.0, 200.0)])]
    d, _ = disp_for(syms)
    assert row(d, "AAA")["A_size_reduced"] is False


# ---------------------------------------------------------------- 7. portfolio_risk_cap

def test_portfolio_risk_cap_skip_in_a_is_executed_in_c() -> None:
    # 9 long-held positions (risk 1 % each) + one that stops at bar 3; equity falls, so a new 1 % entry at bar 4
    # pushes open risk above 10 % of equity.
    syms = [make_symbol(f"H{i}", signals=[(1, 50.0, 300.0)]) for i in range(9)]
    syms.append(make_symbol("LOSS", signals=[(1, 90.0, 300.0)], lows={3: 89.0}))
    syms.append(make_symbol("NEW", signals=[(4, 50.0, 300.0)]))
    d, _ = disp_for(syms)
    assert row(d, "NEW")["A_disposition"] == "portfolio_risk_cap"
    assert row(d, "NEW")["C_disposition"] == "executed"
    assert bool(row(d, "NEW")["A_capacity_skip"]) is True


def test_mapping_level_capacity_reasons_all_become_executed_in_c() -> None:
    syms = [make_symbol(f"S{i}", signals=[(1, 50.0, 200.0)]) for i in range(4)]
    _, cands, degen, trades, _, skipped = a_frames(syms)
    keep = trades.iloc[:0]
    reasons = ["max_concurrent", "portfolio_risk_cap", "insufficient_capital", "equity<=0"]
    sk = pd.DataFrame([{"symbol": c.symbol, "entry_ts": c.entry_ts, "reason": r} for c, r in zip(cands, reasons)])
    ts_to_k = {ts: k for k, ts in enumerate(build_timeline(syms))}
    d = pc.build_dispositions(cands, degen, keep, sk, ts_to_k, commission=NET[0], slippage=NET[1])
    assert d["A_disposition"].tolist() == reasons
    assert d["A_capacity_skip"].all()
    assert (d["C_disposition"] == "executed").all()


# ---------------------------------------------------------------- 2 / 3. candidate set and mapping

def _with_degenerate():
    return [make_symbol("AAA", signals=[(1, 98.0, 104.0)], highs={4: 105.0}),
            make_symbol("BAD", signals=[(2, 100.0, 104.0)]),  # entry - stop = 0 -> degenerate
            make_symbol("CCC", signals=[(1, 50.0, 200.0), (2, 50.0, 200.0)])]


def test_mapping_covers_every_signal_exactly_once_and_degenerate_rows() -> None:
    syms = _with_degenerate()
    d, (_, cands, degen, trades, _, skipped) = disp_for(syms)
    assert list(d.columns) == pc.DISPOSITION_COLUMNS
    assert len(d) == sum(len(s.signals) for s in syms) == 4
    assert not d.duplicated(["symbol", "entry_ts"]).any()
    bad = row(d, "BAD")
    assert bad["A_disposition"] == "degenerate_setup" and bad["C_disposition"] == "degenerate_setup"
    assert pd.isna(bad["net_r"]) and pd.isna(bad["entry_index_pos"])
    assert list(d.sort_values(["entry_ts", "symbol"]).index) == list(d.index)
    ok = pc.universe_ok(cands, degen, trades, skipped, n_signals=4)
    assert ok == {"keys_equal": True, "unique": True, "count_equals_n_signals": True}


def test_universe_ok_detects_missing_duplicate_and_count() -> None:
    syms = _with_degenerate()
    _, cands, degen, trades, _, skipped = a_frames(syms)
    assert pc.universe_ok(cands, degen, trades, skipped.iloc[:-1], n_signals=4)["keys_equal"] is False
    dup = pd.concat([skipped, skipped.iloc[:1]], ignore_index=True)
    assert pc.universe_ok(cands, degen, trades, dup, n_signals=4)["unique"] is False
    assert pc.universe_ok(cands, degen, trades, skipped, n_signals=5)["count_equals_n_signals"] is False


def test_build_dispositions_rejects_unmapped_or_conflicting_keys() -> None:
    syms = _with_degenerate()
    _, cands, degen, trades, _, skipped = a_frames(syms)
    ts_to_k = {ts: k for k, ts in enumerate(build_timeline(syms))}
    with pytest.raises(ValueError):
        pc.build_dispositions(cands, degen, trades, skipped.iloc[:0], ts_to_k, commission=0.0, slippage=0.0)
    both = pd.concat([skipped, pd.DataFrame([{"symbol": trades.symbol[0], "entry_ts": trades.entry_ts[0],
                                              "reason": "max_concurrent"}])], ignore_index=True)
    with pytest.raises(ValueError):
        pc.build_dispositions(cands, degen, trades, both, ts_to_k, commission=0.0, slippage=0.0)


def test_mapping_is_deterministic_and_never_lists_non_signals() -> None:
    syms = _with_degenerate()
    d1, _ = disp_for(syms)
    d2, _ = disp_for(syms)
    assert pc.csv_bytes(d1) == pc.csv_bytes(d2)
    sig_keys = {(s.symbol, x.entry_ts) for s in syms for x in s.signals}
    assert set(zip(d1["symbol"], d1["entry_ts"])) == sig_keys


def test_cascade_case_capacity_skip_in_a_lock_blocked_in_c() -> None:
    # X's first signal is cash-skipped in A (no lock in A) -> its second signal executes in A. In C the first
    # signal executes and locks X, so the second is symbol_lock: executed only in A.
    # BIG takes all cash on bar 1 and stops out on bar 2; XXX's first signal never exits before the data ends.
    big = make_symbol("BIG", signals=[(1, 99.5, 300.0)], n=14, lows={2: 99.0})
    x = make_symbol("XXX", signals=[(1, 99.5, 300.0), (3, 50.0, 300.0)], n=14)
    d, _ = disp_for([big, x])
    first = d[(d.symbol == "XXX") & (d.entry_index_pos == 1)].iloc[0]
    second = d[(d.symbol == "XXX") & (d.entry_index_pos == 3)].iloc[0]
    assert first["A_disposition"] == "insufficient_capital" and first["C_disposition"] == "executed"
    assert second["A_disposition"] == "executed" and second["C_disposition"] == "symbol_lock"
    g = pc.group_stats(d)
    assert g["capacity_skip_C_executed"]["n"] == 1
    assert g["executed_A_only"]["n"] == 1 and g["executed_C_only"]["n"] == 1
    tab = pc.cross_tab(d)
    assert set(tab) == set(pc.A_DISPOSITIONS)
    assert all(set(v) == set(pc.C_DISPOSITIONS) for v in tab.values())
    assert sum(sum(v.values()) for v in tab.values()) == len(d)
    assert tab["executed"]["symbol_lock"] == 1 and tab["insufficient_capital"]["executed"] == 1


def test_group_stats_partition() -> None:
    d = pd.DataFrame({
        "symbol": list("abcdef"), "entry_ts": pd.date_range("2017-01-02", periods=6, tz="UTC"),
        "A_disposition": ["executed", "executed", "insufficient_capital", "symbol_already_open", "max_concurrent",
                          "degenerate_setup"],
        "C_disposition": ["executed", "symbol_lock", "executed", "executed", "symbol_lock", "degenerate_setup"],
        "A_capacity_skip": [False, False, True, False, True, False],
        "A_size_reduced": [False, True, None, None, None, None],
        "entry_index_pos": [1, 2, 3, 4, 5, np.nan], "exit_index_pos": [2, 3, 4, 5, 6, np.nan],
        "entry_k": [1, 2, 3, 4, 5, np.nan], "exit_k": [2, 3, 4, 5, 6, np.nan],
        "exit_reason": ["target", "stop", "target", "stop", "target", None],
        "r": [2.0, -1.0, 2.0, -1.0, 2.0, np.nan], "net_r": [1.9, -1.1, 1.8, -1.2, 1.7, np.nan]})
    g = pc.group_stats(d)
    assert g["executed_both"] == {"n": 1, "mean_net_r": 1.9, "median_net_r": 1.9}
    assert g["executed_A_only"]["n"] == 1 and g["executed_A_only"]["mean_net_r"] == -1.1
    assert g["executed_C_only"]["n"] == 2 and g["executed_C_only"]["mean_net_r"] == pytest.approx(0.3)
    assert g["capacity_skip_C_executed"]["n"] == 1
    assert g["capacity_skip_C_symbol_lock"]["n"] == 1
    assert g["capacity_skipped_candidates"] == {"n": 2, "mean_net_r": pytest.approx(1.75),
                                                "median_net_r": pytest.approx(1.75)}
    assert g["symbol_lock_A"] == 1 and g["symbol_lock_C"] == 2 and g["symbol_lock_both"] == 0
    assert g["degenerate"] == 1


# ---------------------------------------------------------------- concurrency / exposure / A consistency

def test_open_positions_a_equals_baseline_session_frame() -> None:
    syms = [make_symbol(f"S{i:02d}", signals=[(1 + i % 3, 50.0, 200.0)], highs={6 + i % 4: 201.0})
            for i in range(12)]
    d, (_, _, _, _, sessions, _) = disp_for(syms)
    assert pc.open_positions(d, "A", len(sessions)).tolist() == sessions["open_positions"].tolist()


def test_implied_exposure_is_fixed_notional_over_entry_to_exit_minus_one() -> None:
    syms = [make_symbol("AAA", signals=[(1, 98.0, 104.0)], highs={4: 105.0})]
    d, (_, cands, *_ ) = disp_for(syms)
    e = pc.implied_exposure(d, cands, 12)
    want = 0.01 * 100.0 / 2.0  # (0.01 * 100,000 / 2) * 100 / 100,000
    assert e.tolist() == [0.0] + [want] * 3 + [0.0] * 8


def test_a_lock_consistency_detects_unexplained_symbol_skip() -> None:
    sym = make_symbol("AAA", n=14, signals=[(1, 50.0, 120.0), (3, 50.0, 120.0)], lows={6: 49.0})
    d, _ = disp_for([sym])
    assert pc.a_lock_consistent(d)
    bad = d.copy()
    bad.loc[0, "A_disposition"] = "max_concurrent"
    assert not pc.a_lock_consistent(bad)


# ---------------------------------------------------------------- 10. P1/P2 boundaries

def test_window_ok_accepts_inside_and_rejects_outside() -> None:
    syms = [make_symbol("AAA", start="2017-03-01", signals=[(1, 98.0, 104.0)], highs={4: 105.0})]
    d, (_, cands, *_) = disp_for(syms)
    exits = [c.exit_ts for c in cands]
    ok = pc.window_ok(d, exits, entry_start=date(2016, 1, 4), entry_end=date(2022, 12, 30),
                      boundary=date(2026, 6, 2))
    assert ok == {"entries_inside_window": True, "exits_not_after_boundary": True}
    late = pc.window_ok(d, exits, entry_start=date(2023, 1, 3), entry_end=date(2026, 6, 2),
                        boundary=date(2026, 6, 2))
    assert late["entries_inside_window"] is False
    after = pc.window_ok(d, [pd.Timestamp("2026-06-03 04:00", tz="UTC")], entry_start=date(2016, 1, 4),
                         entry_end=date(2022, 12, 30), boundary=date(2026, 6, 2))
    assert after["exits_not_after_boundary"] is False


def test_periods_disjoint() -> None:
    a, _ = disp_for([make_symbol("AAA", start="2017-03-01", signals=[(1, 98.0, 104.0)])])
    b, _ = disp_for([make_symbol("AAA", start="2024-03-01", signals=[(1, 98.0, 104.0)])])
    assert pc.keys_disjoint(a, b)
    assert not pc.keys_disjoint(a, a)


# ---------------------------------------------------------------- 11 / 15. Δ and its descriptive interval

def test_condition_stats_reuse_r_stats_and_add_net_win_rate() -> None:
    x = pd.Series([1.5, -1.0, 2.0, -1.0, 0.0])
    s = pc.condition_stats(x)
    assert {k: s[k] for k in r_stats(x)} == r_stats(x)
    assert s["net_win_rate"] == 0.4 and s["n"] == 5
    assert not any(w in k for k in s for w in ("cagr", "equity", "return", "drawdown"))


def test_delta_seed_and_interval_contract() -> None:
    assert pc.delta_seed("P1") == "portfolio-constraint-v1:P1:delta"
    a = np.array([0.5, -1.0, 2.0, -1.0, 1.5])
    c = np.array([0.4, -1.0, 2.0, 2.0, -1.0, 1.0])
    lo, hi = pc.delta_interval(a, c, "P1", n_boot=500)
    seed = int.from_bytes(hashlib.sha256(b"portfolio-constraint-v1:P1:delta").digest()[:8], "big")
    rng = np.random.default_rng(seed)
    ia = rng.integers(0, len(a), size=(500, len(a)))
    ic = rng.integers(0, len(c), size=(500, len(c)))
    dd = c[ic].mean(axis=1) - a[ia].mean(axis=1)
    assert (lo, hi) == (float(np.quantile(dd, 0.025)), float(np.quantile(dd, 0.975)))
    assert pc.delta_interval(a, c, "P1", n_boot=500) == (lo, hi)
    assert pc.delta_interval(a, c, "P2", n_boot=500) != (lo, hi)


def test_delta_interval_default_n_boot_is_frozen() -> None:
    a = np.array([1.0, -1.0, 0.5])
    c = np.array([1.0, -1.0])
    assert pc.delta_interval(a, c, "P2") == pc.delta_interval(a, c, "P2", n_boot=10_000)


def test_comparison_period_primary_and_prohibited_c_metrics() -> None:
    syms = [make_symbol(f"S{i:02d}", signals=[(1, 50.0, 200.0)], highs={5 + i % 3: 201.0}) for i in range(12)]
    d, (_, cands, *_) = disp_for(syms)
    a_dollar = {"total_return_pct": 1.0, "cagr_pct": 2.0, "max_drawdown_pct": 3.0, "n_trades_risk_below_rule": 0}
    comp = pc.comparison_period(d, "P1", n_sessions=12, exposure=pc.implied_exposure(d, cands, 12),
                                a_dollar=a_dollar, n_boot=200)
    a_mean = d.loc[d.A_disposition == "executed", "net_r"].mean()
    c_mean = d.loc[d.C_disposition == "executed", "net_r"].mean()
    assert comp["A"]["mean_r"] == a_mean and comp["C"]["mean_r"] == c_mean
    assert comp["delta"] == c_mean - a_mean
    assert comp["A"]["dollar_metrics_from_baseline"] == a_dollar
    c_keys = json.dumps(comp["C"])
    for word in ("cagr", "total_return", "drawdown", "final_capital", "\"equity"):
        assert word not in c_keys
    assert "implied_gross_exposure_NON_TRADABLE" in comp["C"]
    assert comp["delta_interval95_descriptive"]["decision_use"] is False
    assert comp["A"]["n_executed"] == 10 and comp["C"]["n_executed"] == 12
    assert comp["A"]["skipped_by_reason"] == {"max_concurrent": 2}
    assert comp["C"]["skipped_by_reason"] == {}


# ---------------------------------------------------------------- 12 / 13 / 14. decision rule

def _inp(a1, c1, a2, c2, n=10):
    return {"P1": {"mean_A": a1, "mean_C": c1, "n_A": n, "n_C": n},
            "P2": {"mean_A": a2, "mean_C": c2, "n_A": n, "n_C": n}}


def test_threshold_exactly_point_one_is_material() -> None:
    assert pc.decide(_inp(0.0, 0.1, 0.3, 0.3), integrity_ok=True) == "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS"
    just_below = float(np.nextafter(0.1, 0.0))
    assert pc.decide(_inp(0.0, just_below, 0.3, 0.3), integrity_ok=True) == "CONSTRAINTS_NOT_MATERIAL"
    # full float precision, no rounding: 1.1 - 1.0 = 0.10000000000000009 >= 0.1; 0.6 - 0.5 = 0.0999... < 0.1
    assert pc.decide(_inp(1.0, 1.1, 0.3, 0.3), integrity_ok=True) == "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS"
    assert pc.decide(_inp(0.5, 0.6, 0.3, 0.3), integrity_ok=True) == "CONSTRAINTS_NOT_MATERIAL"


def test_material_in_either_period() -> None:
    assert pc.decide(_inp(0.35, 0.36, 0.48, 0.20), integrity_ok=True) == "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS"
    assert pc.decide(_inp(0.35, 0.36, 0.48, 0.50), integrity_ok=True) == "CONSTRAINTS_NOT_MATERIAL"


def test_sign_flip_precedes_materiality_and_zero_is_not_a_flip() -> None:
    assert pc.decide(_inp(0.01, -0.01, 0.4, 0.4), integrity_ok=True) == "EDGE_SIGN_DEPENDS_ON_CONSTRAINTS"
    assert pc.decide(_inp(0.4, 0.4, -0.5, 0.5), integrity_ok=True) == "EDGE_SIGN_DEPENDS_ON_CONSTRAINTS"
    assert pc.decide(_inp(0.0, -0.05, 0.4, 0.4), integrity_ok=True) == "CONSTRAINTS_NOT_MATERIAL"
    assert pc.decide(_inp(0.0, 0.5, 0.4, 0.4), integrity_ok=True) == "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS"
    assert pc.sign_flip(0.0, -1.0) is False and pc.sign_flip(-0.2, 0.1) is True


def test_integrity_failure_precedes_everything() -> None:
    assert pc.decide(_inp(0.01, -0.01, 0.4, 0.9), integrity_ok=False) == "INVALID_CONSTRAINT_DIAGNOSTIC"
    assert pc.decide(_inp(0.4, 0.4, 0.4, 0.4, n=0), integrity_ok=True) == "INVALID_CONSTRAINT_DIAGNOSTIC"
    assert pc.decide({"P1": _inp(0.4, 0.4, 0.4, 0.4)["P1"]}, integrity_ok=True) == "INVALID_CONSTRAINT_DIAGNOSTIC"
    assert pc.decide(_inp(None, 0.4, 0.4, 0.4), integrity_ok=True) == "INVALID_CONSTRAINT_DIAGNOSTIC"


def test_decision_inputs_and_recompute_from_comparison_json() -> None:
    comp = {"P1": {"A": {"mean_r": 0.35, "n_executed": 214}, "C": {"mean_r": 0.30, "n_executed": 240}},
            "P2": {"A": {"mean_r": 0.48, "n_executed": 142}, "C": {"mean_r": 0.47, "n_executed": 170}}}
    inp = pc.decision_inputs(comp)
    assert inp["P1"] == {"mean_A": 0.35, "mean_C": 0.30, "n_A": 214, "n_C": 240}
    raw = pc.json_bytes(comp)
    assert pc.recompute_label(raw, integrity_ok=True) == pc.decide(inp, integrity_ok=True) \
        == "CONSTRAINTS_NOT_MATERIAL"
    assert pc.recompute_label(raw, integrity_ok=False) == "INVALID_CONSTRAINT_DIAGNOSTIC"


def test_all_true_requires_literal_true() -> None:
    assert pc.all_true({"a": True, "b": [True, {"c": True}]})
    assert not pc.all_true({"a": True, "b": None})
    assert not pc.all_true({"a": 1})
    assert not pc.all_true({})


# ================================================================ runner (stubbed, synthetic)

_spec = importlib.util.spec_from_file_location("pcd_run", ROOT / "scripts" / "portfolio_constraint_diagnostic.py")
run_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_mod)


def test_runner_pins() -> None:
    assert run_mod.EXPERIMENT_ID == "portfolio-constraint-v1"
    assert run_mod.SPEC_PATH == "docs/portfolio-constraint-diagnostic-v1-spec-2026-11-22.md"
    assert run_mod.SPEC_COMMIT == "174f746a02b30d78769ae1cec2a99a75d4b3e620"
    assert run_mod.SPEC_SHA256_LF == "48eb64449958aca492714b7e16314dd1be60253296d7a29f3c85bb5a52beb0d0"
    assert len(run_mod.BASELINE_PINNED_SHA256) == 18
    assert run_mod.BASELINE_PINNED_SHA256["P1/NET/trades.csv"] == \
        "c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2"
    extra = ("backtest/exits.py", "backtest/types.py", "backtest/window.py", "strategy/scoring.py",
             "backtest/baseline_data.py", "backtest/baseline_report.py", "scripts/breakout_retest_baseline.py",
             "config/day_universe.py")
    assert run_mod.FROZEN_FILES == run_mod.brb.FROZEN_FILES + extra
    assert run_mod.COST == "NET" and run_mod.brb.COSTS["NET"] == (0.0005, 0.0005)
    assert sorted(a.dest for a in run_mod.build_parser()._actions if a.dest != "help") == ["out", "run_id"]


def test_spec_hash_unchanged() -> None:
    assert run_mod.verify_spec(ROOT) is True


def test_no_network_blocks_sockets() -> None:
    with run_mod.no_network():
        with pytest.raises(run_mod.NetworkBlocked):
            socket.socket()
        with pytest.raises(run_mod.NetworkBlocked):
            socket.create_connection(("example.invalid", 80))
    s = socket.socket()
    s.close()


# ---- synthetic A outputs in the exact shape of brb.run_segment, written as a fake committed baseline

_STARTS = {"P1": "2017-03-01", "P2": "2024-03-01"}


def _synthetic_symbols(seg: str):
    st = _STARTS[seg]
    syms = [make_symbol(f"S{i:02d}", start=st, n=16, signals=[(1, 50.0, 200.0), (3 + i % 2, 50.0, 200.0)],
                        highs={6 + i % 5: 201.0}, lows={9 + i % 3: 49.0}) for i in range(12)]
    syms.append(make_symbol("CASH", start=st, n=16, signals=[(2, 99.5, 101.0)], highs={5: 101.5}))
    return syms


def _synthetic_a_out(syms, seg: str) -> dict:
    out = {}
    pin = run_mod.PINS[seg]
    for cost, (c, s) in run_mod.brb.COSTS.items():
        cfg = PortfolioConfig(commission_pct=c, slippage_pct=s)
        result = simulate_portfolio(syms, cfg=cfg)
        cands, _ = build_candidates(syms, cfg=cfg)
        reg = pd.Series(dtype=object)
        trades = build_trade_frame(result, cands, reg)
        sessions = session_frame(result, trades, {x.symbol: x.df["close"] for x in syms}, reg)
        metrics = segment_metrics(result, trades, sessions, {x.symbol: x.df for x in syms}, [],
                                  entry_start=pin.entry_start, entry_end=pin.entry_end)
        skipped = pd.DataFrame([{"symbol": k.symbol, "entry_ts": k.entry_ts, "reason": k.reason}
                                for k in result.skipped], columns=["symbol", "entry_ts", "reason"])
        out[cost] = {"trades": trades, "sessions": sessions, "skipped": skipped, "metrics": metrics}
    return out


@pytest.fixture
def stubbed(monkeypatch, tmp_path):
    base_dir = tmp_path / "baseline"
    for seg in ("P1", "P2"):
        a_out = _synthetic_a_out(_synthetic_symbols(seg), seg)
        for cost, files in run_mod.serialized_outputs(a_out).items():
            d = base_dir / seg / cost
            d.mkdir(parents=True)
            for name, text in files.items():
                (d / name).write_bytes(text.replace(b"\n", b"\r\n"))  # CRLF on disk: LF normalisation applies

    def fake_segment_inputs(seg, tickers):
        syms = _synthetic_symbols(seg)
        prov = {"manifest_sha256": run_mod.PINS[seg].manifest_sha256,
                "n_signals": {s.symbol: len(s.signals) for s in syms}}
        return _synthetic_a_out(syms, seg), prov, syms

    monkeypatch.setattr(run_mod, "segment_inputs", fake_segment_inputs)
    monkeypatch.setattr(run_mod, "BASELINE_RUN_DIR", base_dir)
    monkeypatch.setattr(run_mod, "pre_checks", lambda root: {"J1": {"stub": True}, "J2": {"stub": True}})
    return tmp_path


def test_baseline_reproduction_check_lf_and_byte_exact(stubbed) -> None:
    syms = _synthetic_symbols("P1")
    a_out = _synthetic_a_out(syms, "P1")
    res = run_mod.baseline_reproduced("P1", a_out)
    assert len(res) == 8 and all(v is True for v in res.values())
    tampered = _synthetic_a_out(syms, "P1")
    tampered["NET"]["trades"].loc[0, "net_r"] += 1e-6
    res2 = run_mod.baseline_reproduced("P1", tampered)
    assert res2["NET/trades.csv"] is False and res2["GROSS/trades.csv"] is True


def test_runner_two_pass_byte_identical_and_decision_recomputed(stubbed) -> None:
    out = run_mod.run(stubbed / "out", run_id="t1")
    run_dir = Path(out["run_dir"])
    names = sorted(p.name for p in run_dir.iterdir())
    assert names == sorted(["config.json", "dispositions_P1.csv", "dispositions_P2.csv", "concurrency_P1.csv",
                            "concurrency_P2.csv", "comparison.json", "integrity.json", "decision.json"])
    integ = json.loads((run_dir / "integrity.json").read_text(encoding="utf-8"))
    for j in ("J3", "J4", "J5", "J6", "J7", "J8", "J9", "J10"):
        assert pc.all_true(integ[j]), j
    assert out["integrity_ok"] is True
    dec = json.loads((run_dir / "decision.json").read_text(encoding="utf-8"))
    comp_raw = (run_dir / "comparison.json").read_bytes()
    assert dec["label"] == out["label"] == pc.recompute_label(comp_raw, integrity_ok=True)
    assert dec["label"] in pc.LABELS[1:]
    # a second, independent run gives byte-identical artifacts (config.json carries only the run time)
    out2 = run_mod.run(stubbed / "out", run_id="t2")
    for n in names:
        if n == "config.json":
            continue
        a = (run_dir / n).read_bytes()
        b = (Path(out2["run_dir"]) / n).read_bytes()
        assert a == b, n


def test_runner_never_overwrites(stubbed) -> None:
    run_mod.run(stubbed / "out", run_id="same")
    with pytest.raises(FileExistsError):
        run_mod.run(stubbed / "out", run_id="same")


def test_runner_integrity_failure_gives_invalid(stubbed, monkeypatch) -> None:
    monkeypatch.setattr(run_mod, "pre_checks", lambda root: {"J1": {"stub": False}, "J2": {"stub": True}})
    out = run_mod.run(stubbed / "out", run_id="bad")
    assert out["label"] == "INVALID_CONSTRAINT_DIAGNOSTIC" and out["integrity_ok"] is False


def test_runner_detects_baseline_mismatch(stubbed) -> None:
    p = run_mod.BASELINE_RUN_DIR / "P2" / "NET" / "skipped.csv"
    p.write_bytes(p.read_bytes() + b"x")
    out = run_mod.run(stubbed / "out", run_id="mm")
    integ = json.loads((Path(out["run_dir"]) / "integrity.json").read_text(encoding="utf-8"))
    assert integ["J3"]["P2"]["NET/skipped.csv"] is False
    assert out["label"] == "INVALID_CONSTRAINT_DIAGNOSTIC"


def test_runner_c_artifacts_have_no_dollar_metrics(stubbed) -> None:
    out = run_mod.run(stubbed / "out", run_id="c")
    comp = json.loads((Path(out["run_dir"]) / "comparison.json").read_text(encoding="utf-8"))
    for seg in ("P1", "P2"):
        text = json.dumps(comp[seg]["C"])
        for word in ("cagr", "total_return", "drawdown", "final_capital"):
            assert word not in text
    conc = pd.read_csv(Path(out["run_dir"]) / "concurrency_P1.csv")
    assert list(conc.columns) == ["session", "A_open_positions", "C_open_positions",
                                  "C_implied_gross_exposure_NON_TRADABLE"]
