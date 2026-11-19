"""tests/test_next_open_experiment.py: next-open entry experiment (spec docs/next-open-entry-experiment-spec-2026-11-20.md §9)."""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from backtest.baseline_report import build_trade_frame, fill_realism
from backtest.next_open import (
    FLAT,
    GAP_DOWN,
    GAP_UP,
    NO_NEXT_SESSION,
    OPEN_AT_OR_ABOVE_TARGET,
    OPEN_AT_OR_BELOW_STOP,
    NextOpenFixedExit,
    classify_entry,
    to_next_open,
)
from backtest.portfolio import PortfolioConfig, SymbolData, build_candidates, simulate_portfolio
from smc.types import StructureState, TradeSetup

NET = {"commission_pct": 0.0005, "slippage_pct": 0.0005}

# Signal bar k=1 closes at C=100; stop S=95; target T=110. Bar 2 opens at O=102 (normal gap-up fill);
# bar 3 trades through the target (high 111).
BASE = [(99, 100, 98, 99), (99, 101, 98.5, 100), (102, 103, 101, 102), (104, 111, 103, 108), (108, 109, 107, 108)]


def _frame(rows, index=None) -> pd.DataFrame:
    idx = index if index is not None else pd.bdate_range("2024-01-02", periods=len(rows), tz="UTC")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=pd.DatetimeIndex(idx), dtype=float)
    df["volume"] = 1_000_000.0
    return df


def _with(bar2=None, bar3=None) -> pd.DataFrame:
    rows = list(BASE)
    if bar2 is not None:
        rows[2] = bar2
    if bar3 is not None:
        rows[3] = bar3
    return _frame(rows)


def _signal(df: pd.DataFrame, k: int, stop: float, target: float, source: str = "fallback") -> TradeSetup:
    return TradeSetup(
        entry_ts=df.index[k], entry_price=float(df["close"].iloc[k]), stop_price=stop, target_price=target,
        direction=StructureState.BULLISH, entry_index_pos=k, reason="BREAKOUT_RETEST@test",
        breakout_index_pos=max(k - 1, 0), retest_index_pos=k, target_source=source,
    )


def _sym(df: pd.DataFrame, symbol: str = "AAA", k: int = 1, stop: float = 95.0, target: float = 110.0) -> SymbolData:
    return SymbolData(symbol=symbol, df=df, signals=[_signal(df, k, stop, target)])


def _run(syms: list[SymbolData], **costs):
    cfg = PortfolioConfig(exit_model=NextOpenFixedExit(), **costs)
    res = simulate_portfolio(syms, cfg=cfg)
    cands, _ = build_candidates(syms, cfg=cfg)
    return res, build_trade_frame(res, cands, pd.Series(dtype=object))


# --- 1 next-session selection / 3 normal next-open entry ---------------------------------------------------------
def test_next_session_is_next_row_of_the_tickers_frame() -> None:
    df = _with()
    t, recs = to_next_open(_sym(df))
    s = t.signals[0]
    assert (s.entry_ts, s.entry_index_pos, s.entry_price) == (df.index[2], 2, 102.0)
    assert recs[0]["signal_ts"] == df.index[1] and recs[0]["fill_ts"] == df.index[2]
    assert recs[0]["signal_close"] == 100.0 and recs[0]["fill_open"] == 102.0 and recs[0]["entry_class"] == GAP_UP


# --- 2 weekend / holiday boundary ----------------------------------------------------------------------------------
@pytest.mark.parametrize("dates", [
    ["2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09", "2024-01-10"],   # Fri signal -> Mon fill
    ["2024-07-01", "2024-07-03", "2024-07-05", "2024-07-08", "2024-07-09"],   # pre-holiday signal -> next data row
])
def test_weekend_and_holiday_fill_on_next_data_row(dates) -> None:
    df = _frame(BASE, index=pd.to_datetime(dates).tz_localize("UTC"))
    t, _ = to_next_open(_sym(df))
    assert t.signals[0].entry_ts == pd.Timestamp(dates[2], tz="UTC")


@pytest.mark.parametrize("o, expected", [
    (102.0, GAP_UP), (98.0, GAP_DOWN), (100.0, FLAT),
    (95.0, OPEN_AT_OR_BELOW_STOP), (94.0, OPEN_AT_OR_BELOW_STOP),
    (110.0, OPEN_AT_OR_ABOVE_TARGET), (111.0, OPEN_AT_OR_ABOVE_TARGET),
])
def test_classify_entry(o: float, expected: str) -> None:
    assert classify_entry(100.0, o, 95.0, 110.0) == expected


# --- 4 open already at/above target / 5 open already at/below stop -------------------------------------------------
@pytest.mark.parametrize("o", [110.0, 115.0])
def test_open_at_or_above_target_is_dropped_without_fill(o: float) -> None:
    t, recs = to_next_open(_sym(_with(bar2=(o, o + 1, o - 0.5, o))))
    assert t.signals == [] and recs[0]["entry_class"] == OPEN_AT_OR_ABOVE_TARGET and recs[0]["fill_open"] == o
    assert recs[0]["planned_rr_fill"] is None
    assert _run([t])[0].trades == []


@pytest.mark.parametrize("o", [95.0, 90.0])
def test_open_at_or_below_stop_is_dropped_without_fill(o: float) -> None:
    t, recs = to_next_open(_sym(_with(bar2=(o, o + 1, o - 1, o))))
    assert t.signals == [] and recs[0]["entry_class"] == OPEN_AT_OR_BELOW_STOP and recs[0]["fill_open"] == o
    assert _run([t])[0].trades == []


def test_signal_on_last_row_has_no_next_session() -> None:
    df = _with()
    t, recs = to_next_open(_sym(df, k=4, stop=100.0, target=120.0))
    assert t.signals == [] and recs[0]["entry_class"] == NO_NEXT_SESSION
    assert recs[0]["fill_ts"] is None and recs[0]["fill_open"] is None


def test_signal_entry_must_be_the_confirmation_close() -> None:
    df = _with()
    bad = dataclasses.replace(_signal(df, 1, 95.0, 110.0), entry_price=100.5)
    with pytest.raises(ValueError):
        to_next_open(SymbolData("AAA", df, [bad]))


# --- entry bar (k+1) evaluated with its full range (N6) -------------------------------------------------------------
@pytest.mark.parametrize("bar2, price, reason", [
    ((102, 103, 94, 96), 95.0, "stop"),
    ((102, 111, 101, 109), 110.0, "target"),
    ((102, 111, 94, 100), 95.0, "stop"),          # both hit -> stop wins
])
def test_entry_bar_exits(bar2, price: float, reason: str) -> None:
    df = _with(bar2=bar2)
    t, _ = to_next_open(_sym(df))
    res, tr = _run([t])
    tr0 = res.trades[0]
    assert (tr0.exit_price, tr0.exit_reason, tr0.exit_ts) == (price, reason, df.index[2])
    assert tr0.entry_ts == tr0.exit_ts and tr.loc[0, "hold_sessions"] == 0


# --- 6 gap through stop / 7 gap through target on a later bar (N7, engine convention) ------------------------------
def test_later_bar_gap_through_stop_fills_at_stop_level_and_is_diagnosed() -> None:
    df = _with(bar3=(90, 92, 89, 91))
    t, _ = to_next_open(_sym(df))
    res, tr = _run([t])
    tr0 = res.trades[0]
    assert (tr0.exit_price, tr0.exit_reason, tr0.exit_ts) == (95.0, "stop", df.index[3])
    assert tr0.r_multiple == pytest.approx(-1.0)
    assert fill_realism(tr, {"AAA": df})["n_gap_through"] == 1


def test_later_bar_gap_through_target_fills_at_target_level() -> None:
    df = _with(bar3=(115, 116, 114, 115))
    t, _ = to_next_open(_sym(df))
    tr0 = _run([t])[0].trades[0]
    assert (tr0.exit_price, tr0.exit_reason, tr0.exit_ts) == (110.0, "target", df.index[3])


# --- 8 R from the new entry / 9 sizing / 10 costs ---------------------------------------------------------------------
def test_r_is_measured_from_the_next_open_not_the_confirmation_close() -> None:
    t, _ = to_next_open(_sym(_with()))
    res, tr = _run([t])
    tr0 = res.trades[0]
    assert tr0.entry_price == 102.0 and tr0.entry_price != 100.0
    assert tr0.r_multiple == pytest.approx((110 - 102) / (102 - 95))
    assert tr0.r_multiple != pytest.approx((110 - 100) / (100 - 95))


def test_sizing_uses_next_open_minus_stop() -> None:
    t, _ = to_next_open(_sym(_with()))
    res, tr = _run([t])
    assert res.trades[0].shares == pytest.approx(0.01 * 100_000 / (102 - 95))
    assert tr.loc[0, "planned_risk"] == pytest.approx(1_000.0)
    assert tr.loc[0, "risk_pct_at_entry"] == pytest.approx(0.01)


def test_costs_apply_to_the_next_open_fill() -> None:
    t, _ = to_next_open(_sym(_with()))
    sh = 1_000.0 / 7.0
    gross = _run([t])[0].trades[0]
    assert gross.pnl == pytest.approx(sh * (110 - 102))
    net = _run([t], **NET)[0].trades[0]
    eff_in, eff_out = 102 * 1.0005, 110 * 0.9995
    assert net.pnl == pytest.approx(sh * (eff_out - eff_in) - 0.0005 * sh * (eff_in + eff_out))


# --- 12 unchanged signal fields / 13 deterministic replay / 14 no future data -------------------------------------
def test_transform_changes_only_entry_ts_index_and_price() -> None:
    sym = _sym(_with())
    t, _ = to_next_open(sym)
    a, b = dataclasses.asdict(sym.signals[0]), dataclasses.asdict(t.signals[0])
    changed = {k for k in a if a[k] != b[k]}
    assert changed == {"entry_ts", "entry_index_pos", "entry_price"}
    assert (b["stop_price"], b["target_price"], b["target_source"]) == (95.0, 110.0, "fallback")


def test_deterministic_replay() -> None:
    sym = _sym(_with())
    (t1, r1), (t2, r2) = to_next_open(sym), to_next_open(sym)
    assert r1 == r2 and t1.signals == t2.signals
    pd.testing.assert_frame_equal(_run([t1], **NET)[1], _run([t2], **NET)[1])


def test_no_future_data_in_entry_decision_or_exit() -> None:
    df = _with()
    _, full = to_next_open(_sym(df))
    _, cut = to_next_open(_sym(df.iloc[:3]))                      # data only through the fill bar
    altered = df.copy()
    altered.iloc[2, altered.columns.get_loc("high")] = 104.0       # change everything except open[k+1]
    altered.iloc[3:, :4] = 1.0
    _, alt = to_next_open(_sym(altered))
    assert cut == full == alt
    t, _ = to_next_open(_sym(df))
    model, s = NextOpenFixedExit(), t.signals[0]

    def run(d: pd.DataFrame):
        return model.find_exit(s, d, closes=d["close"].to_numpy(), highs=d["high"].to_numpy(),
                               lows=d["low"].to_numpy(), atr=pd.Series(dtype=float))

    assert run(df) == run(df.iloc[:4])                            # truncated right after the exit bar
    assert run(df).exit_index_pos == 3 and run(df).min_low == 101.0 and run(df).running_high == 111.0
