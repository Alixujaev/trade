"""backtest/baseline_data.py: pinned Alpaca SIP `bars_all` snapshots -> provider-format OHLCV (breakout-retest baseline).

Spec: docs/breakout-retest-baseline-spec-2026-11-19.md §4. Read-only and offline:
- each snapshot's manifest is verified against its pinned SHA-256 (acquisition.v2.reevaluate.verify_snapshot) before
  any bar is read; any problem raises;
- any bar whose session is after the 2026-06-02 protocol boundary is refused (never truncated);
- frames come out as the provider format used by strategy/ and backtest/: tz-aware UTC DatetimeIndex,
  columns open/high/low/close/volume.
`segment_symbol_data` trims a segment's warmup bars and re-indexes signals that were generated on the FULL series
(harness segmenting; it never changes a signal's prices).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import pandas as pd

from acquisition.v2.contract import STAGE_H_ROOT, STAGE_R_ROOT
from acquisition.v2.reevaluate import verify_snapshot
from backtest.portfolio import SymbolData
from config.day_universe import FROZEN_DAY_UNIVERSE
from smc.types import TradeSetup

BOUNDARY = date(2026, 6, 2)
REGIME_SYMBOL = "SPY"
OHLCV = ["open", "high", "low", "close", "volume"]


class BaselineDataError(RuntimeError):
    """Snapshot missing, unverified, malformed or outside the protocol boundary."""


@dataclass(frozen=True)
class SegmentPin:
    segment: str
    root: Path
    snapshot_id: str
    manifest_sha256: str
    entry_start: date
    entry_end: date

    @property
    def snapshot_dir(self) -> Path:
        return self.root / self.snapshot_id


PINS: dict[str, SegmentPin] = {
    "P1": SegmentPin("P1", STAGE_R_ROOT, "stage_r_20261007T093410Z",
                     "aefef19d48b80f842bae3c61cc439b9a2a44082189e28733d5ab25a1735006bd",
                     date(2016, 1, 4), date(2022, 12, 30)),
    "P2": SegmentPin("P2", STAGE_H_ROOT, "stage_h_20261008T100604Z",
                     "eff959594658303c9aafeb81d18a159b742071821a4fe081e462691455be4a34",
                     date(2023, 1, 3), date(2026, 6, 2)),
}


def frame_from_snapshot_bars(raw: pd.DataFrame, *, ticker: str, boundary: date = BOUNDARY) -> pd.DataFrame:
    """Validated OHLCV frame from one snapshot parquet; refuses (never repairs) anything malformed or late."""
    missing = [c for c in OHLCV + ["session_date"] if c not in raw.columns]
    if missing:
        raise BaselineDataError(f"{ticker}: missing columns {missing}")
    idx = raw.index
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None or str(idx.tz) != "UTC":
        raise BaselineDataError(f"{ticker}: index must be a tz-aware UTC DatetimeIndex")
    if idx.has_duplicates or not idx.is_monotonic_increasing:
        raise BaselineDataError(f"{ticker}: index not strictly increasing")
    sessions = pd.to_datetime(raw["session_date"]).dt.date
    late = sessions[sessions > boundary]
    if len(late):
        raise BaselineDataError(f"{ticker}: {len(late)} bar(s) after the {boundary} boundary (first {late.iloc[0]})")
    out = raw[OHLCV].astype(float)
    if out.isna().any().any():
        raise BaselineDataError(f"{ticker}: NaN in OHLCV")
    return out


def load_segment(
    segment: str, tickers: tuple[str, ...] = FROZEN_DAY_UNIVERSE
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, dict]:
    """(frames by ticker, SPY frame, provenance) for one segment's pinned snapshot, after manifest verification."""
    if segment not in PINS:
        raise BaselineDataError(f"unknown segment {segment!r}; expected one of {sorted(PINS)}")
    pin = PINS[segment]
    try:
        pre = verify_snapshot(pin.snapshot_dir, pin.manifest_sha256)
    except Exception as exc:  # noqa: BLE001 - any verification problem fails closed
        raise BaselineDataError(f"{segment}: snapshot verification failed: {exc}") from exc
    frames: dict[str, pd.DataFrame] = {}
    files: dict[str, str] = {}
    for t in tuple(tickers) + (REGIME_SYMBOL,):
        rel = f"bars_all/{t}.parquet"
        if rel not in pre["files"]:
            raise BaselineDataError(f"{segment}: {rel} not in the verified snapshot")
        frames[t] = frame_from_snapshot_bars(pd.read_parquet(pin.snapshot_dir / rel), ticker=t)
        files[rel] = pre["files"][rel]
    spy = frames.pop(REGIME_SYMBOL)
    provenance = {
        "segment": segment,
        "snapshot_id": pin.snapshot_id,
        "manifest_sha256": pre["manifest_sha256"],
        "tree_sha256": pre["tree_sha256"],
        "bars_all_sha256": dict(sorted(files.items())),
        "first_session": spy.index[0].date().isoformat(),
        "last_session": spy.index[-1].date().isoformat(),
        "entry_start": pin.entry_start.isoformat(),
        "entry_end": pin.entry_end.isoformat(),
    }
    return frames, spy, provenance


def _shift(pos: int | None, offset: int) -> int | None:
    return None if pos is None else pos - offset


def segment_symbol_data(
    symbol: str, df: pd.DataFrame, signals: list[TradeSetup], *, entry_start: date
) -> SymbolData:
    """Drop bars before `entry_start`, keep signals entering on/after it, and re-index their bar positions.

    Signals must have been generated on the FULL `df` (warmup included). Prices are never changed; a re-indexed
    breakout/retest position may be negative (= before the segment start).
    """
    start_ts = pd.Timestamp(entry_start, tz="UTC")
    offset = int((df.index < start_ts).sum())
    trimmed = df.iloc[offset:]
    kept: list[TradeSetup] = []
    for s in signals:
        if s.entry_ts < start_ts:
            continue
        new_pos = s.entry_index_pos - offset
        if not (0 <= new_pos < len(trimmed)) or trimmed.index[new_pos] != s.entry_ts:
            raise BaselineDataError(f"{symbol}: signal at {s.entry_ts} does not map onto the trimmed frame")
        kept.append(s if offset == 0 else replace(
            s, entry_index_pos=new_pos,
            breakout_index_pos=_shift(s.breakout_index_pos, offset),
            retest_index_pos=_shift(s.retest_index_pos, offset),
        ))
    return SymbolData(symbol=symbol, df=trimmed, signals=kept)
