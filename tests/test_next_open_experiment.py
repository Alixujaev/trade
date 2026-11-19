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

# =====================================================================================================================
# Task 2: diagnostics, integrity predicates, decision rule
# =====================================================================================================================
import json  # noqa: E402
from datetime import date  # noqa: E402
from pathlib import Path  # noqa: E402

from backtest.next_open_report import (  # noqa: E402
    THRESHOLD,
    adjust_reconciliation,
    all_true,
    annotate_trades,
    cash_constraint,
    comparison,
    decide,
    entry_summary,
    headline,
    provenance_matches,
    same_bar_ambiguous,
    trace_check,
    window_check,
)

ROOT = Path(__file__).resolve().parent.parent
BASELINE_RUN = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
# Signal k=1 at C=104, S=103.5, T=110; fill O=105 -> 1% risk wants 1000/1.5 = 666.67 shares = 70,000 notional.
CASH = [(104, 105, 103.8, 104), (104, 105, 103.8, 104), (105, 105.5, 104, 105), (105, 105.5, 104, 105)]


def _skipped(res) -> pd.DataFrame:
    return pd.DataFrame([{"symbol": s.symbol, "entry_ts": s.entry_ts, "reason": s.reason} for s in res.skipped],
                        columns=["symbol", "entry_ts", "reason"])


def test_annotate_trades_traces_every_trade_to_its_signal() -> None:
    df = _with()
    t, recs = to_next_open(_sym(df))
    _, tr = _run([t], **NET)
    a = annotate_trades(tr, recs)
    row = a.iloc[0]
    assert row["signal_ts"] == df.index[1] and row["signal_close"] == 100.0 and row["entry_class"] == GAP_UP
    assert row["planned_rr_signal"] == pytest.approx(2.0) and row["planned_rr_fill"] == pytest.approx(8 / 7)
    assert not bool(row["cash_resized"])
    with pytest.raises(ValueError):
        annotate_trades(tr, [])


# --- 11 cash constraint: resized vs skipped (spec §7 amendment A1) -------------------------------------------------
def test_cash_constraint_splits_resized_and_skipped() -> None:
    syms = []
    for name in ("AAA", "BBB", "CCC"):
        df = _frame(CASH)
        syms.append(to_next_open(_sym(df, symbol=name, stop=103.5, target=110.0))[0])
    res, tr = _run(syms)
    shares = dict(zip(res.trade_symbols, [x.shares for x in res.trades]))
    assert shares["AAA"] == pytest.approx(1000 / 1.5)
    assert shares["BBB"] == pytest.approx(30_000 / 105)          # shrunk to free cash
    assert [(s.symbol, s.reason) for s in res.skipped] == [("CCC", "insufficient_capital")]
    out = cash_constraint(tr, _skipped(res))
    assert out["cash_resized"] == 1 and out["cash_skipped"] == 1
    assert out["cash_resized_risk_shortfall_usd"] == pytest.approx((1000 / 1.5 - 30_000 / 105) * 1.5)


def test_equity_cap_is_not_counted_as_cash_resize() -> None:
    df = _frame([(105, 105.5, 104.95, 105)] * 4)
    t, _ = to_next_open(_sym(df, stop=104.9, target=110.0))
    res, tr = _run([t])
    assert res.trades[0].shares == pytest.approx(100_000 / 105)  # notional capped at equity
    assert cash_constraint(tr, _skipped(res))["cash_resized"] == 0


def test_same_bar_ambiguous_counts_exit_bars_touching_both_levels() -> None:
    both = _with(bar2=(102, 111, 94, 100))
    t, _ = to_next_open(_sym(both))
    assert same_bar_ambiguous(_run([t])[1], {"AAA": both}) == 1
    t, _ = to_next_open(_sym(_with()))
    assert same_bar_ambiguous(_run([t])[1], {"AAA": _with()}) == 0


def test_entry_summary_reports_attrition_separately() -> None:
    df = _with()
    sym = SymbolData("AAA", df, [_signal(df, 1, 95.0, 110.0), _signal(df, 4, 100.0, 120.0)])
    _, recs = to_next_open(sym)
    s = entry_summary(recs)
    assert s["n_signals"] == 2 and s["n_filled"] == 1 and s["n_dropped_open_vs_levels"] == 0
    assert s["by_class"] == {GAP_UP: 1, FLAT: 0, GAP_DOWN: 0, NO_NEXT_SESSION: 1,
                             OPEN_AT_OR_BELOW_STOP: 0, OPEN_AT_OR_ABOVE_TARGET: 0}
    assert s["attrition"] == {"n": 1, "share_of_signals": 0.5,
                              "signals": [{"symbol": "AAA", "signal_ts": df.index[4].isoformat()}]}
    assert s["fill_gap_bps"]["mean"] == pytest.approx(200.0)


def test_adjust_reconciliation_allows_same_bar_exit_only() -> None:
    df = _with(bar2=(102, 103, 94, 96))
    t, _ = to_next_open(_sym(df))
    _, tr = _run([t])
    out = adjust_reconciliation({"exits_after_entries": False, "pnl_sum_equals_final_minus_initial": True}, tr)
    assert out == {"pnl_sum_equals_final_minus_initial": True, "exits_not_before_entries": True}
    bad = tr.copy()
    bad.loc[0, "exit_ts"] = df.index[0]
    assert adjust_reconciliation({}, bad) == {"exits_not_before_entries": False}


def test_trace_and_window_checks() -> None:
    df = _with()
    t, recs = to_next_open(_sym(df))
    a = annotate_trades(_run([t])[1], recs)
    assert trace_check(a, {"AAA": df}) == {
        "entry_price_is_fill_open": True, "fill_is_next_row_after_signal": True,
        "entry_ts_differs_from_signal_ts": True, "no_fill_at_signal_close_unless_flat": True,
    }
    forged = a.copy()
    forged.loc[0, "entry_price"] = 100.0                          # a confirmation-close fill must be caught
    assert trace_check(forged, {"AAA": df})["entry_price_is_fill_open"] is False
    assert trace_check(forged, {"AAA": df})["no_fill_at_signal_close_unless_flat"] is False
    assert window_check(a, date(2024, 1, 2), date(2024, 1, 8)) is True
    assert window_check(a, date(2024, 1, 5), date(2024, 1, 8)) is False


def test_provenance_matches_and_all_true() -> None:
    base = json.loads((BASELINE_RUN / "config.json").read_text(encoding="utf-8"))["data"]["P1"]
    sub = dict(base, bars_all_sha256={"bars_all/AAPL.parquet": base["bars_all_sha256"]["bars_all/AAPL.parquet"]},
               n_signals={"AAPL": base["n_signals"]["AAPL"]})
    assert all_true(provenance_matches(sub, base))
    assert not all_true(provenance_matches(dict(sub, manifest_sha256="x"), base))
    assert all_true({"a": True, "b": [True, {"c": True}]})
    assert not all_true({"a": True, "b": None}) and not all_true({"a": 1})


def test_headline_reads_baseline_metrics() -> None:
    m = json.loads((BASELINE_RUN / "P1" / "NET" / "metrics.json").read_text(encoding="utf-8"))
    h = headline(m)
    assert h["n_trades"] == 214 and h["longest_loss_streak"] == 26
    assert h["mean_net_r"] == m["net_r"]["mean_r"] and h["net_r_ci95"] == m["net_r"]["mean_r_ci95"]
    assert h["total_cost_r"] == pytest.approx(m["r"]["total_r"] - m["net_r"]["total_r"])
    c = comparison({"P1": m}, {"P1": m}, {"P1": {"x": 1}}, {"P1": {"x": 2}})
    assert c["P1"]["baseline"]["x"] == 1 and c["P1"]["experiment"]["x"] == 2
    assert c["P1"]["baseline"]["n_trades"] == c["P1"]["experiment"]["n_trades"] == 214


@pytest.mark.parametrize("net, ok, expected", [
    ({"P1": 0.06, "P2": 0.051}, True, "PASS"),
    ({"P1": 0.05, "P2": 0.40}, True, "FAIL"),
    ({"P1": 0.30, "P2": -0.10}, True, "FAIL"),
    ({"P1": None, "P2": 0.30}, True, "FAIL"),
    ({"P1": 0.30, "P2": 0.30}, False, "INVALID"),
])
def test_decision_rule_is_frozen(net, ok, expected) -> None:
    assert THRESHOLD == 0.05
    assert decide(net, integrity_ok=ok) == expected

# =====================================================================================================================
# Task 3: runner (identity, frozen files, unchanged signals, subset run, replay)
# =====================================================================================================================
import importlib.util  # noqa: E402
import subprocess  # noqa: E402

import backtest.portfolio as portfolio  # noqa: E402
import strategy.breakout_retest as br  # noqa: E402
from backtest.baseline_data import PINS  # noqa: E402

_nspec = importlib.util.spec_from_file_location("nox", ROOT / "scripts" / "next_open_experiment.py")
nox = importlib.util.module_from_spec(_nspec)
_nspec.loader.exec_module(nox)

_HAVE_SNAPSHOTS = all((p.snapshot_dir / "manifest.json").exists() for p in PINS.values())
needs_data = pytest.mark.skipif(not _HAVE_SNAPSHOTS, reason="pinned snapshots not present locally")


def test_runner_identity_and_frozen_configuration() -> None:
    assert nox.generate_breakout_retest_signals is br.generate_breakout_retest_signals
    assert nox.simulate_portfolio is portfolio.simulate_portfolio
    assert nox.COSTS == {"GROSS": (0.0, 0.0), "NET": (0.0005, 0.0005)}
    assert set(nox.brb.FROZEN_FILES) <= set(nox.FROZEN_FILES)
    assert {"backtest/exits.py", "backtest/baseline_data.py", "backtest/baseline_report.py",
            "scripts/breakout_retest_baseline.py"} <= set(nox.FROZEN_FILES)
    assert nox.SPEC_PATH == "docs/next-open-entry-experiment-spec-2026-11-20.md" and nox.SPEC_COMMIT == "cb3b0b8"
    assert nox.EXPERIMENT_ID == "next-open-v1"


@pytest.mark.parametrize("rel", nox.FROZEN_FILES)
def test_frozen_files_identical_to_spec_commit(rel: str) -> None:
    spec_blob = subprocess.run(["git", "show", f"{nox.SPEC_COMMIT}:{rel}"], cwd=ROOT, capture_output=True,
                               check=True).stdout
    assert (ROOT / rel).read_bytes().replace(b"\r\n", b"\n") == spec_blob.replace(b"\r\n", b"\n"), rel


def test_csv_text_matches_baseline_writer(tmp_path: Path) -> None:
    df = pd.DataFrame({"a": [1.0 / 3.0, 2.0], "b": ["x", "y"]})
    nox.brb._csv(df, tmp_path / "x.csv")
    assert nox.csv_text(df).encode("utf-8") == (tmp_path / "x.csv").read_bytes()


@needs_data
def test_signal_generation_unchanged_vs_baseline_path() -> None:
    tickers = ("AAPL", "XOM")
    out, prov, records, base = nox.run_segment("P1", tickers)
    base_out, base_prov = nox.brb.run_segment("P1", tickers)
    assert prov["n_signals"] == base_prov["n_signals"]
    assert [(r["symbol"], r["signal_ts"]) for r in records] == [(s.symbol, x.entry_ts) for s in base for x in s.signals]
    committed = json.loads((BASELINE_RUN / "config.json").read_text(encoding="utf-8"))["data"]["P1"]["n_signals"]
    assert {t: committed[t] for t in tickers} == prov["n_signals"]
    for cost in ("GROSS", "NET"):
        tr = out[cost]["trades"]
        assert len(tr) and (tr["entry_ts"] != tr["signal_ts"]).all()
        assert ((tr["entry_price"] != tr["signal_close"]) | (tr["entry_class"] == FLAT)).all()


@needs_data
def test_subset_run_is_deterministic_and_can_never_pass(tmp_path: Path) -> None:
    out = nox.run_experiment(tmp_path, tickers=("AAPL", "MSFT", "NVDA"), run_id="t", replay=True)
    assert out["decision"] == "INVALID"                       # subset: baseline byte-check not possible
    cfg = json.loads((tmp_path / "t" / "config.json").read_text(encoding="utf-8"))
    for seg in ("P1", "P2"):
        integ = cfg["integrity"]["segments"][seg]
        assert integ["deterministic_replay"] is True and integ["baseline_reproduced"] is None
        for cost in ("GROSS", "NET"):
            assert all_true(integ[cost]), (seg, cost, integ[cost])
            d = tmp_path / "t" / seg / cost
            for name in ("trades.csv", "equity.csv", "skipped.csv", "metrics.json"):
                assert (d / name).exists(), (seg, cost, name)
        assert (tmp_path / "t" / seg / "entry_transform.csv").exists()
    assert cfg["spec"]["path"] == nox.SPEC_PATH and cfg["experiment_id"] == "next-open-v1"
    assert cfg["plan_rulings"]["R1"].startswith("exits_after_entries")
