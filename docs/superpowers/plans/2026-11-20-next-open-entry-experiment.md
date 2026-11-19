# Next-Open Entry Experiment (next-open-v1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the V1 breakout-retest baseline again with exactly one change, which is that entries fill at the next session's open. Compare it with the baseline, P1 and P2 separately, under the frozen PASS/FAIL/INVALID rule.

**Architecture:**
- A harness adapter (`backtest/next_open.py`) moves each unchanged baseline signal's entry to the open of the ticker's next data row. A small `ExitModel` reuses the unchanged engine exit `_simulate_fixed_exit`, with the entry bar included in its scan. It plugs into the existing `PortfolioConfig.exit_model` hook.
- A pure diagnostics module (`backtest/next_open_report.py`) adds the experiment's extra measurements, integrity predicates and the decision rule.
- A runner (`scripts/next_open_experiment.py`) does three things:
  - re-runs the unchanged baseline in-process and checks it byte-for-byte against the committed baseline artifacts;
  - runs the experiment twice, to check deterministic replay;
  - writes the artifacts.
- No strategy, engine, portfolio, exits, baseline-data, baseline-report or baseline-runner file is modified.

**Tech Stack:** Python 3, pandas 3.0.5, numpy 2.5.2, pytest. Synchronous only (no pytest-asyncio).

**Spec:** `docs/next-open-entry-experiment-spec-2026-11-20.md` (commit `cb3b0b8`, LF SHA-256 `cb7df95308f2688c017aff4388cbfb4c49d34d6c13957d8d1f3508af0d00a6d0`). Read §3 (rules N1–N9), §4 (target/R), §7 (decision) and §8 (integrity) before any task.

## Global Constraints

- Experiment ID: `next-open-v1`. Spec path: `docs/next-open-entry-experiment-spec-2026-11-20.md`. Spec commit: `cb3b0b8`.
- Exactly one change: entry = `open[k+1]` of the same ticker's segment frame. Stop and target **price levels** are the signal's `stop_price` / `target_price`, copied unchanged and never recomputed.
- **Must not be modified:**
  - `strategy/`, `backtest/engine.py`, `backtest/portfolio.py`, `backtest/exits.py`, `backtest/metrics.py`;
  - `backtest/baseline_data.py`, `backtest/baseline_report.py`, `scripts/breakout_retest_baseline.py`;
  - `config/`, `smc/`, `levels/`, `indicators/`;
  - any snapshot, and anything under `artifacts/breakout_retest_baseline/`.
- **Costs** are exactly the baseline's `COSTS`: GROSS `(0.0, 0.0)`; NET `(0.0005, 0.0005)` (commission, slippage per side).
- **Portfolio:** `PortfolioConfig` defaults (100,000; 1% risk; 10 positions; 10% open risk; existing cash rule). The only non-default fields are `commission_pct`, `slippage_pct` and `exit_model=NextOpenFixedExit()`.
- **Data:** the 25 tickers of `FROZEN_DAY_UNIVERSE`, P1 and P2 from `backtest.baseline_data.PINS`, nothing after 2026-06-02, no network.
- **Decision:** PASS iff NET `metrics["net_r"]["mean_r"] > 0.05` in BOTH P1 and P2. FAIL otherwise. INVALID iff any integrity check is not `True`. The threshold `0.05` is a constant and is never changed.
- **Never run the whole pytest suite.** Legacy tests download live data. Run only the files named in each task.
- Do not stage the pre-existing unrelated changes:
  - modified: `scripts/analyze_replay_experiment.py`, `thesis/experiment_analysis.py`;
  - untracked: `artifacts/pilot_replay/`, `artifacts/replay_analysis/`, `scripts/analyze_date_clusters.py`, `scripts/sample_design_feasibility.py`, `tests/test_date_cluster_analysis.py`, `tests/test_experiment_breakdowns.py`, `thesis/date_cluster_analysis.py`.
  - Stage only the files a task names.
- End every commit message with: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Plan ruling (spec conflict found while planning)

**R1:** The existing `baseline_report.reconcile` asserts `exits_after_entries` (`exit_ts > entry_ts`, strict). Spec N6 makes a same-bar exit on the fill bar a valid closed trade, and spec §8.8 requires the existing reconciliation to be all-true. Both cannot hold as written.

Ruling: `baseline_report.py` stays frozen. The runner post-processes each experiment `metrics["reconciliation"]`, replacing that single key with `exits_not_before_entries` (`exit_ts >= entry_ts`). Every other key is kept unchanged. This is recorded in `config.json` and in the report's integrity section.

Cost if wrong: one reconciliation key is weaker than the baseline's. The other ten are unchanged.

## File structure

| File | Responsibility |
|---|---|
| `backtest/next_open.py` (new) | N1–N9: `classify_entry`, `to_next_open`, `NextOpenFixedExit`; the class constants; `RECORD_COLUMNS` |
| `backtest/next_open_report.py` (new) | trade annotation, cash split, same-bar ambiguity, entry summary/attrition, reconciliation adjustment (R1), integrity predicates, headline/comparison, `decide` |
| `scripts/next_open_experiment.py` (new) | runner: baseline re-run + byte check, experiment run ×2 (replay), integrity, artifacts, `report.md` |
| `tests/test_next_open_experiment.py` (new) | all tests; Tasks 1–3 each append a section |
| `artifacts/next_open_experiment/<run_id>/` (new) | run outputs |
| `docs/next-open-entry-experiment-report-2026-11-20.md` (new) | interpreted report, 9 fixed sections |

---

### Task 1: Next-open adapter and exit model

**Files:**
- Create: `backtest/next_open.py`
- Create: `tests/test_next_open_experiment.py`

**Interfaces:**
- Consumes:
  - `backtest.engine._simulate_fixed_exit(df, signal, closes, highs, lows, n) -> (exit_index_pos, exit_price, exit_reason, min_low, running_high)`. It scans `range(signal.entry_index_pos + 1, n)`; min_low and running_high start at `signal.entry_price`; the stop is checked before the target.
  - `backtest.exits.ExitResult`.
  - `backtest.portfolio.SymbolData(symbol, df, signals)`.
  - `smc.types.TradeSetup` (frozen dataclass).
- Produces:
  - class constants: `NO_NEXT_SESSION = "no_next_session"`, `OPEN_AT_OR_BELOW_STOP = "open_at_or_below_stop"`, `OPEN_AT_OR_ABOVE_TARGET = "open_at_or_above_target"`, `GAP_UP = "gap_up"`, `FLAT = "flat"`, `GAP_DOWN = "gap_down"`;
  - class groups: `DROP_CLASSES`, `FILL_CLASSES`, `RECORD_COLUMNS` (list[str]);
  - `classify_entry(signal_close: float, fill_open: float, stop: float, target: float) -> str`;
  - `to_next_open(sym: SymbolData) -> tuple[SymbolData, list[dict]]`. It returns one record per input signal, with keys = `RECORD_COLUMNS`;
  - `NextOpenFixedExit` (frozen dataclass, `name="next_open_fixed"`, method `find_exit(setup, df, *, closes, highs, lows, atr) -> ExitResult`).

- [ ] **Step 1: Write the failing tests** (create `tests/test_next_open_experiment.py`)

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_next_open_experiment.py -q`
Expected: collection ERROR `ModuleNotFoundError: No module named 'backtest.next_open'`

- [ ] **Step 3: Write `backtest/next_open.py`**

```python
"""backtest/next_open.py: next-open entry adapter (spec docs/next-open-entry-experiment-spec-2026-11-20.md §3-§5).

Harness only. `to_next_open` moves each already-segmented baseline signal's entry to the OPEN of the ticker's next
data row (N1-N9); stop and target levels are copied unchanged. `NextOpenFixedExit` plugs into the existing
`PortfolioConfig.exit_model` hook and reuses the unchanged engine exit `_simulate_fixed_exit`, starting its scan at
the fill bar itself (N6). Strategy, engine and portfolio code are not modified. Pure functions, no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from backtest.engine import _simulate_fixed_exit
from backtest.exits import ExitResult
from backtest.portfolio import SymbolData
from smc.types import TradeSetup

NO_NEXT_SESSION = "no_next_session"
OPEN_AT_OR_BELOW_STOP = "open_at_or_below_stop"
OPEN_AT_OR_ABOVE_TARGET = "open_at_or_above_target"
GAP_UP = "gap_up"
FLAT = "flat"
GAP_DOWN = "gap_down"
DROP_CLASSES: tuple[str, ...] = (NO_NEXT_SESSION, OPEN_AT_OR_BELOW_STOP, OPEN_AT_OR_ABOVE_TARGET)
FILL_CLASSES: tuple[str, ...] = (GAP_UP, FLAT, GAP_DOWN)
RECORD_COLUMNS: list[str] = [
    "symbol", "signal_ts", "signal_index_pos", "signal_close", "fill_ts", "fill_index_pos", "fill_open",
    "stop_price", "target_price", "target_source", "entry_class", "planned_rr_signal", "planned_rr_fill",
]


def classify_entry(signal_close: float, fill_open: float, stop: float, target: float) -> str:
    """N3/N4 drops first (no synthetic fill), then the gap direction of the fill vs the confirmation close."""
    if fill_open <= stop:
        return OPEN_AT_OR_BELOW_STOP
    if fill_open >= target:
        return OPEN_AT_OR_ABOVE_TARGET
    if fill_open > signal_close:
        return GAP_UP
    if fill_open < signal_close:
        return GAP_DOWN
    return FLAT


def _rr(entry: float, stop: float, target: float) -> float:
    return (target - entry) / (entry - stop)


def to_next_open(sym: SymbolData) -> tuple[SymbolData, list[dict]]:
    """(SymbolData with next-open setups, one record per input signal). Only entry_ts/entry_index_pos/entry_price
    change; signals that cannot fill (N2-N4) are dropped from the SymbolData and kept as records."""
    df = sym.df
    opens = df["open"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    n = len(df)
    kept: list[TradeSetup] = []
    records: list[dict] = []
    for s in sym.signals:
        k = s.entry_index_pos
        if not (0 <= k < n) or df.index[k] != s.entry_ts:
            raise ValueError(f"{sym.symbol}: signal at {s.entry_ts} does not map onto its frame")
        if s.entry_price != closes[k]:
            raise ValueError(f"{sym.symbol}: signal at {s.entry_ts} entry {s.entry_price} != confirmation close {closes[k]}")
        rec = {
            "symbol": sym.symbol, "signal_ts": s.entry_ts, "signal_index_pos": k, "signal_close": s.entry_price,
            "fill_ts": None, "fill_index_pos": None, "fill_open": None,
            "stop_price": s.stop_price, "target_price": s.target_price, "target_source": s.target_source,
            "entry_class": NO_NEXT_SESSION,
            "planned_rr_signal": _rr(s.entry_price, s.stop_price, s.target_price), "planned_rr_fill": None,
        }
        if k + 1 < n:
            o = float(opens[k + 1])
            cls = classify_entry(s.entry_price, o, s.stop_price, s.target_price)
            rec.update(fill_ts=df.index[k + 1], fill_index_pos=k + 1, fill_open=o, entry_class=cls)
            if cls in FILL_CLASSES:
                rec["planned_rr_fill"] = _rr(o, s.stop_price, s.target_price)
                kept.append(replace(s, entry_ts=df.index[k + 1], entry_index_pos=k + 1, entry_price=o))
        records.append(rec)
    return SymbolData(symbol=sym.symbol, df=df, signals=kept), records


@dataclass(frozen=True)
class NextOpenFixedExit:
    """Unchanged engine fixed exit, scanning from the fill bar k+1 inclusive (stop before target on every bar)."""

    name: str = "next_open_fixed"

    def find_exit(
        self,
        setup: TradeSetup,
        df: pd.DataFrame,
        *,
        closes: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        atr: pd.Series,
    ) -> ExitResult:
        if setup.entry_index_pos < 1:
            raise ValueError("next-open setup must have a signal bar before its fill bar")
        scan = replace(setup, entry_index_pos=setup.entry_index_pos - 1)   # engine scans from k+1 = the fill bar
        pos, price, reason, min_low, running_high = _simulate_fixed_exit(df, scan, closes, highs, lows, len(df))
        return ExitResult(pos, price, reason, min_low, running_high)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_next_open_experiment.py -q`
Expected: all PASS (≈30 tests).

Run: `python -m pytest tests/test_backtest_portfolio.py tests/test_backtest_engine.py -q`
Expected: PASS (unchanged engine).

- [ ] **Step 5: Commit**

```bash
git add backtest/next_open.py tests/test_next_open_experiment.py
git commit -m "next-open-v1: entry adapter and next-open fixed exit model (spec N1-N9)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Diagnostics, integrity predicates and decision rule

**Files:**
- Create: `backtest/next_open_report.py`
- Modify: `tests/test_next_open_experiment.py` (append a section; keep Task 1 tests unchanged)

**Interfaces:**
- Consumes:
  - from Task 1: `RECORD_COLUMNS`, `FILL_CLASSES`, `DROP_CLASSES`, `FLAT`, `NO_NEXT_SESSION`, `OPEN_AT_OR_BELOW_STOP`, `OPEN_AT_OR_ABOVE_TARGET`;
  - `backtest.baseline_report._f`, `sanitize`;
  - trade frames from `build_trade_frame`, which have columns `symbol, entry_ts, exit_ts, entry_price, exit_price, stop_price, target_price, shares, realized_equity_at_entry, …`.
- Produces:
  - `THRESHOLD = 0.05`
  - `annotate_trades(trades, records, *, risk_pct=0.01) -> DataFrame`. It adds `signal_ts, signal_close, entry_class, planned_rr_signal, planned_rr_fill, cash_resized` and raises `ValueError` if a trade has no record.
  - `cash_resized_mask(trades, *, risk_pct=0.01) -> Series[bool]`
  - `cash_constraint(trades, skipped, *, risk_pct=0.01) -> {"cash_resized": int, "cash_resized_risk_shortfall_usd": float, "cash_skipped": int}`
  - `same_bar_ambiguous(trades, frames) -> int`
  - `entry_summary(records) -> dict`, with keys `n_signals, by_class, n_filled, n_dropped_open_vs_levels, fill_gap_bps, attrition`
  - `adjust_reconciliation(recon, trades) -> dict` (ruling R1)
  - `trace_check(trades, frames) -> dict[str, bool]`
  - `window_check(trades, entry_start, entry_end) -> bool`
  - `provenance_matches(prov, base_prov) -> dict[str, bool]`
  - `all_true(obj) -> bool`
  - `headline(metrics) -> dict`
  - `comparison(base_metrics, exp_metrics, base_diag, exp_diag) -> dict`
  - `decide(net_mean_r: dict[str, float | None], *, integrity_ok: bool) -> str`, returning `"PASS"`, `"FAIL"` or `"INVALID"`

- [ ] **Step 1: Append the failing tests** to `tests/test_next_open_experiment.py`

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_next_open_experiment.py -q`
Expected: collection ERROR `ModuleNotFoundError: No module named 'backtest.next_open_report'`

- [ ] **Step 3: Write `backtest/next_open_report.py`**

```python
"""backtest/next_open_report.py: next-open experiment diagnostics, integrity predicates, comparison and the frozen
decision rule (spec docs/next-open-entry-experiment-spec-2026-11-20.md §6-§8). Pure functions over the frames
produced by backtest.baseline_report (which is not modified)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from backtest.baseline_report import _f, sanitize
from backtest.next_open import (
    DROP_CLASSES,
    FILL_CLASSES,
    FLAT,
    NO_NEXT_SESSION,
    OPEN_AT_OR_ABOVE_TARGET,
    OPEN_AT_OR_BELOW_STOP,
    RECORD_COLUMNS,
)

THRESHOLD = 0.05          # spec §7: PASS iff NET mean net R > 0.05 R in BOTH P1 and P2. Never changed.
RESIZE_TOL = 1e-9
ALL_CLASSES: tuple[str, ...] = FILL_CLASSES + DROP_CLASSES
_ANNOT = ["signal_ts", "signal_close", "entry_class", "planned_rr_signal", "planned_rr_fill"]


def _intended_shares(trades: pd.DataFrame, risk_pct: float) -> pd.Series:
    """Engine sizing before the cash rule: min(risk_pct * E / (entry - stop), E / entry), E = realized equity."""
    e = trades["realized_equity_at_entry"].astype(float)
    o = trades["entry_price"].astype(float)
    s = trades["stop_price"].astype(float)
    return pd.concat([risk_pct * e / (o - s), e / o], axis=1).min(axis=1)


def cash_resized_mask(trades: pd.DataFrame, *, risk_pct: float = 0.01) -> pd.Series:
    if trades.empty:
        return pd.Series([], dtype=bool)
    return (trades["shares"].astype(float) < _intended_shares(trades, risk_pct) * (1.0 - RESIZE_TOL)).astype(bool)


def annotate_trades(trades: pd.DataFrame, records: list[dict], *, risk_pct: float = 0.01) -> pd.DataFrame:
    """Trades + their originating signal (joined on (symbol, fill_ts == entry_ts)); raises if any trade is untraceable."""
    by_fill: dict[tuple, dict] = {}
    for r in records:
        if r["entry_class"] in FILL_CLASSES:
            key = (r["symbol"], r["fill_ts"])
            if key in by_fill:
                raise ValueError(f"two signals fill at {key}")
            by_fill[key] = r
    extra = []
    for t in trades.itertuples(index=False):
        r = by_fill.get((t.symbol, t.entry_ts))
        if r is None:
            raise ValueError(f"trade {t.symbol} {t.entry_ts} has no next-open signal record")
        extra.append({c: r[c] for c in _ANNOT})
    out = pd.concat([trades.reset_index(drop=True), pd.DataFrame(extra, columns=_ANNOT)], axis=1)
    out["cash_resized"] = cash_resized_mask(out, risk_pct=risk_pct).to_numpy()
    return out


def cash_constraint(trades: pd.DataFrame, skipped: pd.DataFrame, *, risk_pct: float = 0.01) -> dict:
    """Spec §7 (A1): (a) entries opened but shrunk to free cash, with their planned-risk shortfall; (b) cash skips."""
    mask = cash_resized_mask(trades, risk_pct=risk_pct)
    shortfall = 0.0
    if mask.any():
        risk_ps = trades["entry_price"].astype(float) - trades["stop_price"].astype(float)
        shortfall = float(((_intended_shares(trades, risk_pct) - trades["shares"].astype(float)) * risk_ps)[mask].sum())
    return {
        "cash_resized": int(mask.sum()),
        "cash_resized_risk_shortfall_usd": shortfall,
        "cash_skipped": int((skipped["reason"] == "insufficient_capital").sum()) if len(skipped) else 0,
    }


def same_bar_ambiguous(trades: pd.DataFrame, frames: dict[str, pd.DataFrame]) -> int:
    """Exits whose exit bar's range contains both the stop and the target (resolved stop-first by the engine)."""
    n = 0
    for t in trades.itertuples(index=False):
        bar = frames[t.symbol].loc[t.exit_ts]
        if float(bar["low"]) <= t.stop_price and float(bar["high"]) >= t.target_price:
            n += 1
    return n


def entry_summary(records: list[dict]) -> dict:
    """N9 classes; sample attrition (no_next_session) on its own line, never merged with N3/N4 drops."""
    rec = pd.DataFrame(records, columns=RECORD_COLUMNS)
    n = len(rec)
    by_class = {c: int((rec["entry_class"] == c).sum()) for c in ALL_CLASSES}
    fills = rec[rec["entry_class"].isin(FILL_CLASSES)]
    gap = (fills["fill_open"].astype(float) / fills["signal_close"].astype(float) - 1.0) * 1e4
    attr = rec[rec["entry_class"] == NO_NEXT_SESSION]
    return sanitize({
        "n_signals": n,
        "by_class": by_class,
        "n_filled": len(fills),
        "n_dropped_open_vs_levels": by_class[OPEN_AT_OR_BELOW_STOP] + by_class[OPEN_AT_OR_ABOVE_TARGET],
        "fill_gap_bps": {
            "mean": _f(gap.mean()) if len(gap) else None, "median": _f(gap.median()) if len(gap) else None,
            "min": _f(gap.min()) if len(gap) else None, "max": _f(gap.max()) if len(gap) else None,
        },
        "attrition": {
            "n": len(attr),
            "share_of_signals": _f(len(attr) / n) if n else None,
            "signals": [{"symbol": r.symbol, "signal_ts": r.signal_ts.isoformat()} for r in attr.itertuples(index=False)],
        },
    })


def adjust_reconciliation(recon: dict, trades: pd.DataFrame) -> dict:
    """Plan ruling R1: a same-bar exit on the fill bar is valid (N6), so the strict exits_after_entries key is replaced
    by exits_not_before_entries; every other key is kept unchanged."""
    out = {k: v for k, v in recon.items() if k != "exits_after_entries"}
    out["exits_not_before_entries"] = bool((trades["exit_ts"] >= trades["entry_ts"]).all())
    return out


def trace_check(trades: pd.DataFrame, frames: dict[str, pd.DataFrame]) -> dict[str, bool]:
    """Spec §8.6 on annotated trades: entry = open of the fill bar = next row after the signal bar, never the close."""
    if trades.empty:
        return {"entry_price_is_fill_open": True, "fill_is_next_row_after_signal": True,
                "entry_ts_differs_from_signal_ts": True, "no_fill_at_signal_close_unless_flat": True}
    opens = np.array([float(frames[t.symbol].loc[t.entry_ts, "open"]) for t in trades.itertuples(index=False)])
    next_row = [frames[t.symbol].index.get_loc(t.entry_ts) == frames[t.symbol].index.get_loc(t.signal_ts) + 1
                for t in trades.itertuples(index=False)]
    return {
        "entry_price_is_fill_open": bool((trades["entry_price"].astype(float).to_numpy() == opens).all()),
        "fill_is_next_row_after_signal": bool(all(next_row)),
        "entry_ts_differs_from_signal_ts": bool((trades["entry_ts"] != trades["signal_ts"]).all()),
        "no_fill_at_signal_close_unless_flat": bool(
            ((trades["entry_price"] != trades["signal_close"]) | (trades["entry_class"] == FLAT)).all()),
    }


def window_check(trades: pd.DataFrame, entry_start: date, entry_end: date) -> bool:
    """Every entry and exit session lies inside the segment (spec §8.4)."""
    days = pd.concat([trades["entry_ts"], trades["exit_ts"]]).map(lambda t: t.date())
    return bool(((days >= entry_start) & (days <= entry_end)).all())


def provenance_matches(prov: dict, base_prov: dict) -> dict[str, bool]:
    """Spec §8.2/§8.5: snapshot identity, ranges, per-ticker bar hashes and per-ticker signal counts equal the baseline."""
    out = {k: prov.get(k) == base_prov.get(k) for k in (
        "snapshot_id", "manifest_sha256", "tree_sha256", "entry_start", "entry_end", "first_session", "last_session")}
    out["bars_all_sha256"] = all(base_prov["bars_all_sha256"].get(f) == h for f, h in prov["bars_all_sha256"].items())
    out["n_signals"] = all(base_prov["n_signals"].get(t) == n for t, n in prov["n_signals"].items())
    return out


def all_true(obj) -> bool:
    """True only if every leaf is the bool True (None, numbers and False all fail)."""
    if isinstance(obj, dict):
        return all(all_true(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return all(all_true(v) for v in obj)
    return obj is True


def headline(m: dict) -> dict:
    """Spec §7 comparison metrics from one segment x cost metrics.json."""
    return {
        "n_trades": m["trades"]["n_trades"],
        "win_rate": m["trades"]["win_rate"],
        "mean_gross_r": m["r"]["mean_r"],
        "mean_net_r": m["net_r"]["mean_r"],
        "net_r_ci95": m["net_r"]["mean_r_ci95"],
        "profit_factor_r": m["r"]["profit_factor_r"],
        "profit_factor_net_r": m["net_r"]["profit_factor_r"],
        "profit_factor_usd": m["profit_factor_usd"],
        "total_return_pct": m["equity"]["total_return_pct"],
        "cagr_pct": m["equity"]["cagr_pct"],
        "max_drawdown_pct": m["equity"]["max_drawdown_pct"],
        "longest_loss_streak": m["streaks"]["max_loss_streak"],
        "longest_underwater_sessions": m["equity"]["longest_underwater_sessions"],
        "total_cost_r": _f(m["r"]["total_r"] - m["net_r"]["total_r"]),
        "exits_by_reason": m["trades"]["exits_by_reason"],
        "skipped_by_reason": m["risk"]["skipped_by_reason"],
        "gap_through_stops": m["fill_realism"]["n_gap_through"],
        "stop_exits": m["fill_realism"]["n_stop_exits"],
    }


def comparison(base_metrics: dict, exp_metrics: dict, base_diag: dict, exp_diag: dict) -> dict:
    """{segment: {"baseline": headline+diag, "experiment": headline+diag}} — segments never pooled."""
    return {
        seg: {"baseline": {**headline(base_metrics[seg]), **base_diag[seg]},
              "experiment": {**headline(exp_metrics[seg]), **exp_diag[seg]}}
        for seg in exp_metrics
    }


def decide(net_mean_r: dict[str, float | None], *, integrity_ok: bool) -> str:
    """Spec §7, frozen: INVALID if integrity failed; PASS iff mean net R > THRESHOLD in both P1 and P2; else FAIL."""
    if not integrity_ok:
        return "INVALID"
    if set(net_mean_r) != {"P1", "P2"}:
        raise ValueError(f"decision needs exactly P1 and P2, got {sorted(net_mean_r)}")
    return "PASS" if all(v is not None and v > THRESHOLD for v in net_mean_r.values()) else "FAIL"
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_next_open_experiment.py -q`
Expected: all PASS (Task 1 + Task 2, ≈45 tests).

- [ ] **Step 5: Commit**

```bash
git add backtest/next_open_report.py tests/test_next_open_experiment.py
git commit -m "next-open-v1: diagnostics, integrity predicates and frozen decision rule

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Runner with baseline reproduction, replay and integrity

**Files:**
- Create: `scripts/next_open_experiment.py`
- Modify: `tests/test_next_open_experiment.py` (append a section)

**Interfaces:**
- Consumes:
  - Task 1 and Task 2 exports.
  - The baseline runner, loaded with `importlib` because `scripts/` is not a package. From it: `brb.run_segment(segment, tickers) -> (out, provenance)`, where `out[cost]` has keys `trades, sessions, skipped, metrics`; plus `brb.COSTS`, `brb.FROZEN_FILES`, `brb.PARAMETERS`, `brb._json`, `brb._csv`, `brb._git`.
  - `load_segment`, `segment_symbol_data`, `PINS`; and from `baseline_report`: `regime_names`, `build_trade_frame`, `session_frame`, `segment_metrics`, `sanitize`.
- Produces:
  - Module constants: `EXPERIMENT_ID`, `SPEC_PATH`, `SPEC_COMMIT`, `BASELINE_RUN_DIR`, `COSTS`, `FROZEN_FILES`.
  - Functions:
    - `csv_text(df) -> str`
    - `run_segment(segment, tickers) -> (out, provenance, records, base_symbols)`
    - `baseline_check(segment, base_out) -> dict[str, bool]`
    - `run_experiment(out_dir, *, tickers=FROZEN_DAY_UNIVERSE, run_id, replay=True) -> {"decision", "integrity_ok", "run_dir", "summary"}`
  - CLI: `python scripts/next_open_experiment.py [--out DIR] [--run-id ID] [--no-replay]`.

- [ ] **Step 1: Append the failing tests** to `tests/test_next_open_experiment.py`

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_next_open_experiment.py -q`
Expected: collection ERROR because the file `scripts/next_open_experiment.py` is missing (FileNotFoundError from `spec_from_file_location`/`exec_module`).

- [ ] **Step 3: Write `scripts/next_open_experiment.py`**

```python
"""scripts/next_open_experiment.py: V1 breakout-retest next-open entry experiment `next-open-v1`
(spec docs/next-open-entry-experiment-spec-2026-11-20.md).

Same signals, data, portfolio and costs as the baseline (scripts/breakout_retest_baseline.py, unchanged); the only
change is the entry: open of the ticker's next data row (backtest/next_open.py). The unchanged baseline is re-run
in-process and must match the committed baseline artifacts byte-for-byte (LF); the experiment is run twice and
must replay identically. No network; nothing after 2026-06-02.

Usage:
    python scripts/next_open_experiment.py [--out artifacts/next_open_experiment] [--run-id ID] [--no-replay]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backtest.baseline_data import PINS, load_segment, segment_symbol_data  # noqa: E402
from backtest.baseline_report import (  # noqa: E402
    build_trade_frame,
    regime_names,
    sanitize,
    segment_metrics,
    session_frame,
)
from backtest.next_open import RECORD_COLUMNS, NextOpenFixedExit, to_next_open  # noqa: E402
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
from backtest.portfolio import (  # noqa: E402
    PortfolioConfig,
    build_candidates,
    make_buy_hold_benchmarks,
    simulate_portfolio,
)
from backtest.v2.forward import lf_sha256  # noqa: E402
import config.settings as S  # noqa: E402
from config.day_universe import FROZEN_DAY_UNIVERSE  # noqa: E402
from strategy.breakout_retest import generate_breakout_retest_signals  # noqa: E402

_bspec = importlib.util.spec_from_file_location("breakout_retest_baseline", ROOT / "scripts" / "breakout_retest_baseline.py")
brb = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(brb)

EXPERIMENT_ID = "next-open-v1"
SPEC_PATH = "docs/next-open-entry-experiment-spec-2026-11-20.md"
SPEC_COMMIT = "cb3b0b8"
BASELINE_RUN_DIR = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
COSTS = brb.COSTS
FROZEN_FILES: tuple[str, ...] = brb.FROZEN_FILES + (
    "backtest/exits.py", "backtest/baseline_data.py", "backtest/baseline_report.py",
    "scripts/breakout_retest_baseline.py",
)
PLAN_RULINGS = {
    "R1": "exits_after_entries (strict exit_ts > entry_ts) replaced by exits_not_before_entries (exit_ts >= entry_ts) "
          "in the experiment's reconciliation: spec N6 makes a same-bar exit on the fill bar valid; all other "
          "reconciliation keys unchanged; baseline_report.py not modified",
}
FILL_REALISM_NOTE = ("entries fill at the next session's open (next-open-v1); stops gapped through on later bars still "
                     "fill at the stop level (spec N7)")
OUTPUT_FILES = ("trades.csv", "equity.csv", "skipped.csv", "metrics.json")


def csv_text(df: pd.DataFrame) -> str:
    """Exactly what brb._csv writes, as text."""
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n")


def _lf(path: Path) -> bytes:
    return Path(path).read_bytes().replace(b"\r\n", b"\n")


def _git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def _serialized(r: dict) -> dict[str, str]:
    return {"trades.csv": csv_text(r["trades"]), "equity.csv": csv_text(r["sessions"]),
            "skipped.csv": csv_text(r["skipped"]), "metrics.json": brb._json(r["metrics"])}


def run_segment(segment: str, tickers: tuple[str, ...]) -> tuple[dict, dict, list[dict], list]:
    """Experiment for one segment: baseline signals (same generation as the baseline runner) -> next-open setups."""
    pin = PINS[segment]
    frames, spy, provenance = load_segment(segment, tickers=tickers)
    regime = regime_names(spy)
    base = [
        segment_symbol_data(t, frames[t], generate_breakout_retest_signals(frames[t]), entry_start=pin.entry_start)
        for t in sorted(frames)
    ]
    spy_seg = spy[spy.index >= pd.Timestamp(pin.entry_start, tz="UTC")]
    provenance["n_signals"] = {s.symbol: len(s.signals) for s in base}
    transformed, records = [], []
    for s in base:
        t, r = to_next_open(s)
        transformed.append(t)
        records.extend(r)
    seg_frames = {s.symbol: s.df for s in transformed}
    out: dict = {}
    for cost, (commission, slippage) in COSTS.items():
        cfg = PortfolioConfig(commission_pct=commission, slippage_pct=slippage, exit_model=NextOpenFixedExit())
        result = simulate_portfolio(transformed, cfg=cfg)
        candidates, _ = build_candidates(transformed, cfg=cfg)
        trades = build_trade_frame(result, candidates, regime)
        sessions = session_frame(result, trades, {s.symbol: s.df["close"] for s in transformed}, regime)
        benches = make_buy_hold_benchmarks(transformed, result.timeline, cfg=cfg, benchmark_df=spy_seg,
                                           benchmark_ticker="SPY")
        metrics = segment_metrics(result, trades, sessions, seg_frames, benches,
                                  entry_start=pin.entry_start, entry_end=pin.entry_end)
        metrics["reconciliation"] = adjust_reconciliation(metrics["reconciliation"], trades)
        metrics["fill_realism"]["note"] = FILL_REALISM_NOTE
        skipped = pd.DataFrame([{"symbol": s.symbol, "entry_ts": s.entry_ts, "reason": s.reason}
                                for s in result.skipped], columns=["symbol", "entry_ts", "reason"])
        annotated = annotate_trades(trades, records)
        metrics["next_open"] = sanitize({
            "entries": entry_summary(records),
            "cash": cash_constraint(annotated, skipped),
            "same_bar_ambiguous_exits": same_bar_ambiguous(trades, seg_frames),
        })
        out[cost] = {"trades": annotated, "sessions": sessions, "skipped": skipped, "metrics": metrics,
                     "frames": seg_frames}
    return out, provenance, records, base


def baseline_check(segment: str, base_out: dict) -> dict[str, bool]:
    """Spec §8.1: the re-run baseline equals the committed baseline artifacts (LF-normalised bytes)."""
    res: dict[str, bool] = {}
    for cost, r in base_out.items():
        ser = _serialized(r)
        for name in OUTPUT_FILES:
            res[f"{cost}/{name}"] = ser[name].encode("utf-8") == _lf(BASELINE_RUN_DIR / segment / cost / name)
    return res


def _report_md(run_id: str, comp: dict, net: dict, decision: str, integrity_ok: bool) -> str:
    fmt = lambda x, p=3: "—" if x is None else f"{x:.{p}f}"  # noqa: E731
    L = [f"# Next-open entry experiment run `{run_id}` ({EXPERIMENT_ID})", "",
         f"Spec: `{SPEC_PATH}`. Machine summary; the interpreted report is "
         "`docs/next-open-entry-experiment-report-2026-11-20.md`.", "",
         f"**Decision (spec §7): `{decision}`** — integrity_ok={integrity_ok}; threshold mean net R > {THRESHOLD} "
         f"in both segments; P1 = {fmt(net.get('P1'), 4)}, P2 = {fmt(net.get('P2'), 4)}", "",
         "| Segment | Side | Trades | Win % | Mean gross R | Mean net R | Net R CI95 | Return % | CAGR % | Max DD % |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for seg, sides in comp.items():
        for side in ("baseline", "experiment"):
            h = sides[side]
            ci = h["net_r_ci95"] or [None, None]
            L.append(f"| {seg} | {side} | {h['n_trades']} | {fmt((h['win_rate'] or 0) * 100, 2)} "
                     f"| {fmt(h['mean_gross_r'])} | {fmt(h['mean_net_r'])} | [{fmt(ci[0])}, {fmt(ci[1])}] "
                     f"| {fmt(h['total_return_pct'], 2)} | {fmt(h['cagr_pct'], 2)} | {fmt(h['max_drawdown_pct'], 2)} |")
    return "\n".join(L) + "\n"


def run_experiment(out_dir: Path, *, tickers: tuple[str, ...] = FROZEN_DAY_UNIVERSE, run_id: str,
                   replay: bool = True) -> dict:
    tickers = tuple(tickers)
    full = tickers == tuple(FROZEN_DAY_UNIVERSE)
    base_cfg = json.loads((BASELINE_RUN_DIR / "config.json").read_text(encoding="utf-8"))
    run_dir = Path(out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    integrity: dict = {"global": {
        "parameters_equal_baseline": {p: getattr(S, p) for p in brb.PARAMETERS} == base_cfg["parameters"],
        "universe_equals_baseline": list(tickers) == base_cfg["universe"],
        "strategy_engine_hashes_equal_baseline":
            {p: lf_sha256(ROOT / p) for p in brb.FROZEN_FILES} == base_cfg["frozen_files_sha256_lf"],
        "frozen_files_unchanged_since_spec": _git_ok("diff", "--quiet", SPEC_COMMIT, "--", *FROZEN_FILES),
        "baseline_artifacts_unchanged":
            _git_ok("diff", "--quiet", SPEC_COMMIT, "--", "artifacts/breakout_retest_baseline")
            and brb._git("ls-files", "--others", "--exclude-standard", "--", "artifacts/breakout_retest_baseline") == "",
    }, "segments": {}}
    summary: dict = {}
    provenance: dict = {}
    base_metrics: dict = {}
    exp_metrics: dict = {}
    base_diag: dict = {}
    exp_diag: dict = {}
    for seg in ("P1", "P2"):
        pin = PINS[seg]
        out, provenance[seg], records, base = run_segment(seg, tickers)
        seg_int: dict = {
            "data_and_signals_equal_baseline": provenance_matches(provenance[seg], base_cfg["data"][seg]),
            "signal_set_is_baseline_signal_set": [(r["symbol"], r["signal_ts"]) for r in records]
            == [(s.symbol, x.entry_ts) for s in base for x in s.signals],
        }
        if replay:
            out2, *_ = run_segment(seg, tickers)
            seg_int["deterministic_replay"] = all(_serialized(out[c]) == _serialized(out2[c]) for c in COSTS)
        else:
            seg_int["deterministic_replay"] = None
        base_out = None
        if full:
            base_out, _ = brb.run_segment(seg, tickers)
            seg_int["baseline_reproduced"] = baseline_check(seg, base_out)
        else:
            seg_int["baseline_reproduced"] = None
        summary[seg] = {}
        for cost, r in out.items():
            seg_int[cost] = {
                "reconciliation": all_true(r["metrics"]["reconciliation"]),
                "trace": trace_check(r["trades"], r["frames"]),
                "inside_segment_window": window_check(r["trades"], pin.entry_start, pin.entry_end),
            }
            d = run_dir / seg / cost
            d.mkdir(parents=True)
            for name, text in _serialized(r).items():
                (d / name).write_text(text, encoding="utf-8", newline="\n")
            summary[seg][cost] = r["metrics"]
        (run_dir / seg / "entry_transform.csv").write_text(
            csv_text(pd.DataFrame(records, columns=RECORD_COLUMNS)), encoding="utf-8", newline="\n")
        integrity["segments"][seg] = seg_int
        exp_metrics[seg] = out["NET"]["metrics"]
        exp_diag[seg] = {**exp_metrics[seg]["next_open"]["cash"],
                         "same_bar_ambiguous_exits": exp_metrics[seg]["next_open"]["same_bar_ambiguous_exits"],
                         "entries": exp_metrics[seg]["next_open"]["entries"]}
        if base_out is not None:
            base_metrics[seg] = base_out["NET"]["metrics"]
            bt = base_out["NET"]["trades"]
            base_diag[seg] = {**cash_constraint(bt, base_out["NET"]["skipped"]),
                              "same_bar_ambiguous_exits": same_bar_ambiguous(bt, out["NET"]["frames"])}
    integrity_ok = all_true(integrity)
    net = {s: summary[s]["NET"]["net_r"]["mean_r"] for s in summary}
    decision = decide(net, integrity_ok=integrity_ok)
    comp = comparison(base_metrics, exp_metrics, base_diag, exp_diag) if base_metrics else {
        s: {"baseline": {**headline(exp_metrics[s]), "note": "subset run: no baseline comparison"},
            "experiment": {**headline(exp_metrics[s]), **exp_diag[s]}} for s in exp_metrics}
    (run_dir / "comparison.json").write_text(brb._json(sanitize(comp)), encoding="utf-8", newline="\n")
    (run_dir / "baseline_check.json").write_text(
        brb._json({s: integrity["segments"][s]["baseline_reproduced"] for s in integrity["segments"]}),
        encoding="utf-8", newline="\n")
    config = {
        "experiment_id": EXPERIMENT_ID,
        "run_id": run_id,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "spec": {"path": SPEC_PATH, "sha256_lf": lf_sha256(ROOT / SPEC_PATH), "commit": SPEC_COMMIT},
        "git_commit": brb._git("rev-parse", "HEAD"),
        "frozen_files_sha256_lf": {p: lf_sha256(ROOT / p) for p in FROZEN_FILES},
        "frozen_files_dirty": brb._git("status", "--porcelain", "--", *FROZEN_FILES),
        "baseline_run": str(BASELINE_RUN_DIR.relative_to(ROOT)).replace("\\", "/"),
        "change": "entry = open of the ticker's next data row (spec §3 N1-N9); stop/target levels unchanged",
        "strategy": "strategy.breakout_retest.generate_breakout_retest_signals (all defaults, require_trend=True)",
        "simulator": "backtest.portfolio.simulate_portfolio (PortfolioConfig defaults; exit_model=NextOpenFixedExit)",
        "parameters": {p: getattr(S, p) for p in brb.PARAMETERS},
        "universe": list(tickers),
        "costs": {k: {"commission_pct": c, "slippage_pct": s} for k, (c, s) in COSTS.items()},
        "data": provenance,
        "plan_rulings": PLAN_RULINGS,
        "threshold_mean_net_r": THRESHOLD,
        "decision_inputs_mean_net_r": net,
        "integrity": integrity,
        "integrity_ok": integrity_ok,
        "decision": decision,
    }
    (run_dir / "config.json").write_text(brb._json(sanitize(config)), encoding="utf-8", newline="\n")
    (run_dir / "report.md").write_text(_report_md(run_id, comp, net, decision, integrity_ok),
                                       encoding="utf-8", newline="\n")
    return {"decision": decision, "integrity_ok": integrity_ok, "run_dir": str(run_dir), "summary": summary}


def main() -> None:
    ap = argparse.ArgumentParser(description="V1 breakout-retest next-open entry experiment (frozen spec)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "next_open_experiment"))
    ap.add_argument("--run-id", default=EXPERIMENT_ID + "_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    ap.add_argument("--no-replay", action="store_true", help="skip the second run (integrity then cannot pass)")
    args = ap.parse_args()
    out = run_experiment(Path(args.out), run_id=args.run_id, replay=not args.no_replay)
    print(f"run_dir={out['run_dir']}")
    print(f"integrity_ok={out['integrity_ok']}")
    print(f"decision={out['decision']}")
    print(Path(out["run_dir"], "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
```

Notes for the implementer:
- `out[cost]["frames"]` is used only in memory. `_serialized` writes only the four files.
- `brb._json` uses `allow_nan=False`, so every dict written must go through `sanitize`. `segment_metrics` already returns sanitized output, and the `next_open` block is sanitized explicitly.
- In the test for the subset run, the per-cost integrity entries (`integ["GROSS"]` and `integ["NET"]`) must be all-true even on a subset. The global `universe_equals_baseline` and `baseline_reproduced=None` are what make the subset run INVALID.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_next_open_experiment.py -q`
Expected: all PASS. The data-dependent tests take a few minutes (each subset run loads P1 and P2 three times).

Run: `python -m pytest tests/test_baseline_data.py tests/test_baseline_report.py tests/test_breakout_retest_baseline.py tests/test_backtest_portfolio.py tests/test_backtest_engine.py -q`
Expected: PASS (nothing frozen changed).

- [ ] **Step 5: Commit**

```bash
git add scripts/next_open_experiment.py tests/test_next_open_experiment.py
git commit -m "next-open-v1: runner with in-process baseline reproduction, replay and integrity checks

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Full run and artifacts

**Files:**
- Create: `artifacts/next_open_experiment/<run_id>/` (produced by the runner)

**Interfaces:**
- Consumes: the Task 3 CLI.
- Produces: the committed run directory. Its `config.json` holds `decision`, `integrity_ok`, `integrity`, and `decision_inputs_mean_net_r`; `comparison.json` holds the per-segment baseline-vs-experiment table. Task 5 reads both.

- [ ] **Step 1: Confirm a clean starting state**

Run: `git status --porcelain -- strategy backtest config smc levels indicators scripts/breakout_retest_baseline.py artifacts/breakout_retest_baseline`
Expected: empty output.

- [ ] **Step 2: Run the experiment (full universe, with replay)**

Run: `python scripts/next_open_experiment.py`
Expected: it prints `run_dir=…/artifacts/next_open_experiment/next-open-v1_<UTC>`, `integrity_ok=True`, `decision=PASS` or `decision=FAIL`, and the machine report table.

**Stop conditions (do not improvise):**
- If `integrity_ok=False`, open `config.json` → `integrity` and find every leaf that is not `True`.
  - A `baseline_reproduced` mismatch means "baseline not reproducible" (brief stop condition).
  - Any other failure is reported as is.
- Then STOP and report: the failing checks, the evidence, and the smallest unblock.
- Do not edit frozen files. Do not change the spec.
- An INVALID result is committed as a valid record only after it has been reported.

- [ ] **Step 3: Check that the artifacts are consistent**

Run:
```bash
python - <<'EOF'
import json, pathlib
d = sorted(pathlib.Path("artifacts/next_open_experiment").iterdir())[-1]
c = json.loads((d / "config.json").read_text(encoding="utf-8"))
print(d.name, c["decision"], c["integrity_ok"], c["decision_inputs_mean_net_r"], c["spec"]["sha256_lf"])
for seg in ("P1", "P2"):
    e = json.loads((d / seg / "NET" / "metrics.json").read_text(encoding="utf-8"))
    assert e["net_r"]["mean_r"] == c["decision_inputs_mean_net_r"][seg]
    print(seg, e["trades"]["n_trades"], e["next_open"]["entries"]["by_class"], e["next_open"]["cash"],
          e["next_open"]["entries"]["attrition"]["n"])
EOF
git status --porcelain -- artifacts/breakout_retest_baseline strategy backtest/engine.py backtest/portfolio.py
```
Expected:
- The spec hash printed is `cb7df95308f2688c017aff4388cbfb4c49d34d6c13957d8d1f3508af0d00a6d0`.
- The decision inputs match each segment's `metrics.json`.
- The final `git status` prints nothing.

- [ ] **Step 4: Commit the artifacts**

```bash
git add artifacts/next_open_experiment/<run_id>
git commit -m "Record next-open-v1 run <run_id> (decision: <PASS|FAIL|INVALID>)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Interpreted report

**Files:**
- Create: `docs/next-open-entry-experiment-report-2026-11-20.md`

**Interfaces:**
- Consumes the Task 4 run directory: `config.json`, `comparison.json`, `P*/NET|GROSS/metrics.json`, `P*/entry_transform.csv`, `P*/NET/trades.csv`.
- It also consumes the baseline report `docs/breakout-retest-baseline-report-2026-11-19.md` for context.

- [ ] **Step 1: Write the report** with exactly these 9 sections (spec §11). Every number is copied from the artifacts; none are retyped from memory.
  1. **Identity**:
     - experiment ID `next-open-v1`;
     - run ID, date, and the git commit from `config.json`;
     - spec path and LF hash `cb7df953…`;
     - P1 and P2 snapshot IDs and manifest SHA-256 values;
     - the strategy and engine hashes (`frozen_files_sha256_lf` for `strategy/breakout_retest.py`, `backtest/engine.py`, `backtest/portfolio.py`).
  2. **Exact change**: N1–N9 in two short paragraphs. Include the §4 S/T/R relationship and plan ruling R1.
  3. **Results P1 / P2**: for each segment, NET and GROSS:
     - trades, win rate, mean gross R, mean net R with CI95, profit factor (R and USD);
     - total return, CAGR, max DD, longest loss streak, longest underwater sessions, total cost in R;
     - exits by reason;
     - N9 class counts and fill gap bps;
     - sample attrition (n, share, the signals listed), on its own line;
     - `cash_resized` (n and USD shortfall) and `cash_skipped`, as two lines;
     - same-bar ambiguous exits;
     - gap-through stops on later bars.
  4. **Baseline vs experiment table**, one table per segment, from `comparison.json`, with the columns baseline | experiment | Δ.
  5. **Acceptance decision**: state the exact P1 and P2 mean net R against `> 0.05`, show the mechanical result, and quote the frozen rule. Also state: "A FAIL does not reject the strategy; a PASS does not authorize optimization."
  6. **Integrity results**: every key from `config.json` → `integrity`, with its value, including the baseline byte-check per file.
  7. **FACT / OBSERVATION / HYPOTHESIS / LIMITATION**, four separate subsections. Facts are artifact numbers only. Hypotheses are labelled as untested. Limitations include N7 (later-bar gaps), open-auction fill assumption, hindsight universe, and P2 not being blind.
  8. **Exactly ONE next experiment**: one change, motivated by a specific number in this report, with a predeclared metric and threshold. Not implemented.
  9. **Reproducibility**: the exact commands, in this order:
     - `git checkout <commit>`
     - `python scripts/next_open_experiment.py --run-id <run_id> --out <tmp>`
     - the test command `python -m pytest tests/test_next_open_experiment.py -q`
     - a note that the run re-verifies the baseline in-process.

- [ ] **Step 2: Self-check**

Every number in sections 3–6 must be found verbatim (to the shown precision) in the run's JSON/CSV. For each table row, spot-check it with `python -c` reading the JSON.

- [ ] **Step 3: Commit**

```bash
git add docs/next-open-entry-experiment-report-2026-11-20.md
git commit -m "docs: next-open-v1 experiment report (<decision>)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## Spec coverage map

| Spec item | Task |
|---|---|
| §3 N1–N2 next row, segment-by-signal-date, attrition | 1 (transform, tests 1, 2, last-row), 2 (`entry_summary.attrition`), 3 (signal-set check) |
| §3 N3/N4 no synthetic fill | 1 (tests 4, 5) |
| §3 N5/N6 fill and entry-bar exits | 1 (entry-bar tests) |
| §3 N7 later-bar gaps | 1 (tests 6, 7), metrics `fill_realism` |
| §3 N8 no re-gating | 1 (base case: fill R:R = 8/7 < 1.5 still trades in the R/sizing/cost tests) |
| §3 N9 classes | 1 (`classify_entry`), 2 (`entry_summary`) |
| §4 S/T source, R, sizing, costs | 1 (unchanged-fields, R, sizing, costs tests) |
| §5 boundary | Global Constraints; 3 (frozen-files test vs `cb3b0b8`) |
| §6 outputs | 3, 4 |
| §7 metrics, cash split, attrition, decision | 2, 3 |
| §8.1–8.8 integrity | 3 (`integrity` dict), 4 |
| §9 tests 1–14 + extras | 1, 2, 3 |
| §10/§11 limitations, report | 5 |
