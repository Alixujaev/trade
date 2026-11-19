"""tests/test_baseline_data.py: backtest/baseline_data.py (breakout-retest baseline loader)."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from backtest.baseline_data import (
    BOUNDARY,
    PINS,
    BaselineDataError,
    frame_from_snapshot_bars,
    load_segment,
    segment_symbol_data,
)
from smc.types import StructureState, TradeSetup


def _raw(sessions: list[str]) -> pd.DataFrame:
    idx = pd.DatetimeIndex([pd.Timestamp(s, tz="UTC") + pd.Timedelta(hours=5) for s in sessions], name="datetime")
    n = len(sessions)
    return pd.DataFrame(
        {
            "open": [10.0 + i for i in range(n)], "high": [11.0 + i for i in range(n)],
            "low": [9.0 + i for i in range(n)], "close": [10.5 + i for i in range(n)],
            "volume": [1000.0] * n, "trade_count": [1.0] * n, "provider_vwap": [10.0] * n,
            "session_date": sessions,
        },
        index=idx,
    )


def _setup(df: pd.DataFrame, pos: int) -> TradeSetup:
    return TradeSetup(
        entry_ts=df.index[pos], entry_price=float(df["close"].iloc[pos]), stop_price=1.0, target_price=99.0,
        direction=StructureState.BULLISH, entry_index_pos=pos, reason="BREAKOUT_RETEST@x",
        breakout_index_pos=pos - 2, retest_index_pos=pos - 1, target_source="fallback",
    )


def test_pins_match_spec() -> None:
    assert PINS["P1"].snapshot_id == "stage_r_20261007T093410Z"
    assert PINS["P1"].manifest_sha256 == "aefef19d48b80f842bae3c61cc439b9a2a44082189e28733d5ab25a1735006bd"
    assert (PINS["P1"].entry_start, PINS["P1"].entry_end) == (date(2016, 1, 4), date(2022, 12, 30))
    assert PINS["P2"].snapshot_id == "stage_h_20261008T100604Z"
    assert PINS["P2"].manifest_sha256 == "eff959594658303c9aafeb81d18a159b742071821a4fe081e462691455be4a34"
    assert (PINS["P2"].entry_start, PINS["P2"].entry_end) == (date(2023, 1, 3), date(2026, 6, 2))
    assert BOUNDARY == date(2026, 6, 2)


def test_frame_has_ohlcv_only_and_utc_index() -> None:
    out = frame_from_snapshot_bars(_raw(["2024-01-02", "2024-01-03"]), ticker="X")
    assert list(out.columns) == ["open", "high", "low", "close", "volume"]
    assert str(out.index.tz) == "UTC"
    assert len(out) == 2


def test_frame_refuses_bar_after_boundary() -> None:
    with pytest.raises(BaselineDataError, match="boundary"):
        frame_from_snapshot_bars(_raw(["2026-06-02", "2026-06-03"]), ticker="X")


def test_frame_refuses_nan_and_unsorted() -> None:
    raw = _raw(["2024-01-02", "2024-01-03"])
    raw.loc[raw.index[0], "close"] = float("nan")
    with pytest.raises(BaselineDataError, match="NaN"):
        frame_from_snapshot_bars(raw, ticker="X")
    with pytest.raises(BaselineDataError, match="increasing"):
        frame_from_snapshot_bars(_raw(["2024-01-03", "2024-01-02"]), ticker="X")


def test_frame_refuses_missing_column() -> None:
    with pytest.raises(BaselineDataError, match="missing"):
        frame_from_snapshot_bars(_raw(["2024-01-02"]).drop(columns=["low"]), ticker="X")


def test_segment_trim_reindexes_signals_and_drops_warmup_entries() -> None:
    df = frame_from_snapshot_bars(
        _raw(["2022-12-28", "2022-12-29", "2022-12-30", "2023-01-03", "2023-01-04", "2023-01-05"]), ticker="X"
    )
    early, late = _setup(df, 2), _setup(df, 4)
    sd = segment_symbol_data("X", df, [early, late], entry_start=date(2023, 1, 3))
    assert sd.df.index[0].date() == date(2023, 1, 3)
    assert len(sd.df) == 3
    assert len(sd.signals) == 1
    s = sd.signals[0]
    assert s.entry_index_pos == 1
    assert sd.df.index[s.entry_index_pos] == late.entry_ts
    assert float(sd.df["close"].iloc[s.entry_index_pos]) == late.entry_price
    assert (s.breakout_index_pos, s.retest_index_pos) == (-1, 0)
    assert (s.stop_price, s.target_price) == (late.stop_price, late.target_price)


def test_segment_trim_noop_when_start_before_first_bar() -> None:
    df = frame_from_snapshot_bars(_raw(["2016-01-04", "2016-01-05", "2016-01-06"]), ticker="X")
    s = _setup(df, 2)
    sd = segment_symbol_data("X", df, [s], entry_start=date(2016, 1, 4))
    assert len(sd.df) == 3 and sd.signals == [s]


def test_load_segment_unknown_segment() -> None:
    with pytest.raises(BaselineDataError, match="segment"):
        load_segment("P9")


_HAVE_SNAPSHOTS = all((p.snapshot_dir / "manifest.json").exists() for p in PINS.values())


@pytest.mark.skipif(not _HAVE_SNAPSHOTS, reason="pinned snapshots not present locally (data/oos_cache is gitignored)")
def test_load_real_segments_are_verified_and_bounded() -> None:
    for seg, first, last in (("P1", date(2016, 1, 4), date(2022, 12, 30)), ("P2", date(2021, 1, 4), date(2026, 6, 2))):
        frames, spy, prov = load_segment(seg, tickers=("AAPL", "MSFT"))
        assert sorted(frames) == ["AAPL", "MSFT"]
        assert spy.index[0].date() == first and spy.index[-1].date() == last
        assert prov["manifest_sha256"] == PINS[seg].manifest_sha256
        assert set(prov["bars_all_sha256"]) == {"bars_all/AAPL.parquet", "bars_all/MSFT.parquet", "bars_all/SPY.parquet"}
        for df in (*frames.values(), spy):
            assert df.index[-1].date() <= BOUNDARY
            assert list(df.columns) == ["open", "high", "low", "close", "volume"]
