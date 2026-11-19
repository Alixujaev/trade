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
