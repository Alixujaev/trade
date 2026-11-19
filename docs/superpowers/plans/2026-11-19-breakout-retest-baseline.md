# V1 Breakout-Retest Baseline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the existing V1 breakout-retest strategy, unchanged, through the existing portfolio simulator on the pinned Stage R / Stage H snapshots, and produce a reproducible, reconciled baseline (trades, equity, R statistics, drawdown, risk, breakdowns, GROSS vs NET).

**Architecture:** A read-only loader turns the verified `bars_all` parquet snapshots into the provider OHLCV format and trims each segment (re-indexing signals generated on the full warmup series). A pure report module derives every statistic from `PortfolioResult` plus the engine's own candidates. A thin runner wires the existing `generate_breakout_retest_signals` → `simulate_portfolio` and writes artifacts. No strategy, engine or config file is touched.

**Tech Stack:** Python 3.13, pandas, numpy, pytest (no pytest-asyncio; plain sync tests).

**Spec:** `docs/breakout-retest-baseline-spec-2026-11-19.md` (frozen, commit `56c3bdb`). Read it before starting.

## Global Constraints

- Do NOT modify any file under `strategy/`, `config/`, `smc/`, `levels/`, `indicators/`, `backtest/v2/`, nor `backtest/engine.py`, `backtest/portfolio.py`, `backtest/metrics.py`.
- No network access. Data only from `stage_r_20261007T093410Z` (manifest `aefef19d48b80f842bae3c61cc439b9a2a44082189e28733d5ab25a1735006bd`) and `stage_h_20261008T100604Z` (manifest `eff959594658303c9aafeb81d18a159b742071821a4fe081e462691455be4a34`), `bars_all/`.
- Nothing after **2026-06-02** is loaded.
- Universe = all 25 of `config.day_universe.FROZEN_DAY_UNIVERSE`; SPY is regime/benchmark only, never traded.
- P1 entries 2016-01-04 .. 2022-12-30; P2 entries 2023-01-03 .. 2026-06-02; fresh 100,000 portfolio per segment.
- Costs: GROSS = (0, 0); NET = (`BREAKOUT_COMMISSION_PCT`, `BREAKOUT_SLIPPAGE_PCT`) = (0.0005, 0.0005).
- Bootstrap: 10,000 resamples, seed string `breakout-retest-baseline-v1`.
- **Never run the whole pytest suite** (legacy tests fetch live data). Run only the files named in each step.
- Run tests as `python -m pytest <files> -q` from the repo root.
- If any real-data no-lookahead or reconciliation check FAILS: stop, do not "fix" strategy/engine code, report it (it decides NEEDS_DIAGNOSTIC).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage only the files named in the step (the working tree has unrelated uncommitted files — leave them alone).

## File Structure

| File | Responsibility |
|---|---|
| `backtest/baseline_data.py` (create) | Pins, snapshot verification, parquet → OHLCV frame, boundary refusal, segment trim + signal re-indexing |
| `backtest/baseline_report.py` (create) | Trade frame, per-session frame, trade/R/drawdown/streak/risk stats, breakdowns, fill-realism diagnostic, reconciliation, classification, per-segment metrics assembly |
| `scripts/breakout_retest_baseline.py` (create) | Runner: load → signals → simulate (GROSS, NET) → metrics → artifacts + config.json + report.md |
| `tests/test_baseline_data.py` (create) | Loader tests (synthetic + local snapshot when present) |
| `tests/test_baseline_report.py` (create) | Hand-computed statistic and engine-accounting tests |
| `tests/test_breakout_retest_baseline.py` (create) | Identity, frozen files, no-lookahead on real data, real-subset run reconciliation, determinism |
| `artifacts/breakout_retest_baseline/<run_id>/` (create) | Run outputs |
| `docs/breakout-retest-baseline-report-2026-11-19.md` (create) | Final human report (7 sections) |

---

### Task 1: Snapshot loader and segment trimming

**Files:**
- Create: `backtest/baseline_data.py`
- Test: `tests/test_baseline_data.py`

**Interfaces:**
- Consumes: `acquisition.v2.reevaluate.verify_snapshot(snap: Path, expect_manifest_sha256: str) -> dict` (keys `files` {relpath: sha256}, `manifest_sha256`, `tree_sha256`, `file_count`); `acquisition.v2.contract.STAGE_R_ROOT`, `STAGE_H_ROOT`; `backtest.portfolio.SymbolData(symbol, df, signals)`; `smc.types.TradeSetup`.
- Produces:
  - `BOUNDARY: date`, `REGIME_SYMBOL = "SPY"`, `OHLCV: list[str]`
  - `class BaselineDataError(RuntimeError)`
  - `@dataclass(frozen=True) SegmentPin(segment, root, snapshot_id, manifest_sha256, entry_start: date, entry_end: date)` with property `snapshot_dir`
  - `PINS: dict[str, SegmentPin]` keys `"P1"`, `"P2"`
  - `frame_from_snapshot_bars(raw: pd.DataFrame, *, ticker: str, boundary: date = BOUNDARY) -> pd.DataFrame`
  - `load_segment(segment: str, tickers: tuple[str, ...] = FROZEN_DAY_UNIVERSE) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, dict]` → (frames by ticker, SPY frame, provenance)
  - `segment_symbol_data(symbol: str, df: pd.DataFrame, signals: list[TradeSetup], *, entry_start: date) -> SymbolData`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_baseline_data.py -q`
Expected: FAIL / collection error `ModuleNotFoundError: No module named 'backtest.baseline_data'`

- [ ] **Step 3: Implement `backtest/baseline_data.py`**

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_baseline_data.py -q`
Expected: all PASS (the real-snapshot test runs locally; it is skipped only where `data/oos_cache` is absent).

- [ ] **Step 5: Commit**

```bash
git add backtest/baseline_data.py tests/test_baseline_data.py
git commit -m "Add breakout-retest baseline snapshot loader (verified bars_all, 2026-06-02 boundary)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Pure statistics (trade, R, drawdown, streaks, breakdowns, classification)

**Files:**
- Create: `backtest/baseline_report.py` (first part: pure stats)
- Test: `tests/test_baseline_report.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces (all in `backtest.baseline_report`):
  - `SEED = "breakout-retest-baseline-v1"`, `N_BOOT = 10_000`, `SMALL_SAMPLE = 10`, `MIN_TRADES = 30`, `REJECT_CI_HI = 0.05`
  - `_f(x) -> float | None` (non-finite → None), `sanitize(obj)` (recursive JSON-safe conversion)
  - `bootstrap_mean_ci(x: np.ndarray, *, seed: str = SEED, n_boot: int = N_BOOT) -> tuple[float | None, float | None]`
  - `trade_stats(tr: pd.DataFrame) -> dict` — needs columns `r, net_r, pnl, hold_sessions, hold_days, exit_reason, target_source`
  - `r_stats(r: pd.Series, *, seed: str = SEED) -> dict`
  - `drawdown_stats(equity: pd.Series) -> dict` — index = session timestamps
  - `streaks(r: pd.Series) -> dict` (`max_win_streak`, `max_loss_streak`)
  - `r_drawdown(r: pd.Series) -> float`
  - `breakdown(tr: pd.DataFrame, key: str) -> list[dict]`
  - `classify(segments: dict[str, dict], *, integrity_ok: bool) -> str` — each segment dict has `net_trades: int`, `gross_mean_r: float | None`, `gross_ci_hi: float | None`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_baseline_report.py -q`
Expected: collection error `ModuleNotFoundError: No module named 'backtest.baseline_report'`

- [ ] **Step 3: Implement the pure-stats part of `backtest/baseline_report.py`**

```python
"""backtest/baseline_report.py: baseline statistics for the V1 breakout-retest baseline (spec §5, §7, §8).

Pure functions over the engine's own outputs (PortfolioResult, PortfolioCandidate) and DataFrames derived from
them. Nothing here generates, filters, removes or changes a trade. Win/loss is classified by the price-only R
(`r`, spec §7); `net_r` = pnl / planned risk dollars is the cost-inclusive reporting quantity (spec §5).
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

SEED = "breakout-retest-baseline-v1"
N_BOOT = 10_000
SMALL_SAMPLE = 10
MIN_TRADES = 30
REJECT_CI_HI = 0.05


def _f(x) -> float | None:
    """float or None (empty / NaN / inf) -> JSON-safe scalar."""
    if x is None:
        return None
    x = float(x)
    return x if np.isfinite(x) else None


def sanitize(obj):
    """Recursively replace non-finite floats with None (artifacts are written with allow_nan=False)."""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        return _f(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


def bootstrap_mean_ci(x: np.ndarray, *, seed: str = SEED, n_boot: int = N_BOOT) -> tuple[float | None, float | None]:
    """Trade-level percentile bootstrap 95% CI of the mean; seeded from `seed` (sha256 -> uint64)."""
    x = np.asarray(x, dtype=float)
    if len(x) == 0:
        return (None, None)
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(seed.encode()).digest()[:8], "big"))
    means = x[rng.integers(0, len(x), size=(n_boot, len(x)))].mean(axis=1)
    return (float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975)))


def trade_stats(tr: pd.DataFrame) -> dict:
    r = tr["r"]
    wins, losses = tr[r > 0], tr[r < 0]
    n = len(tr)
    return {
        "n_trades": n,
        "n_wins": len(wins),
        "n_losses": len(losses),
        "n_breakeven": int((r == 0).sum()),
        "n_net_wins": int((tr["net_r"] > 0).sum()),
        "win_rate": _f(len(wins) / n) if n else None,
        "avg_win_r": _f(wins["r"].mean()) if len(wins) else None,
        "avg_loss_r": _f(losses["r"].mean()) if len(losses) else None,
        "median_win_r": _f(wins["r"].median()) if len(wins) else None,
        "median_loss_r": _f(losses["r"].median()) if len(losses) else None,
        "largest_win_r": _f(wins["r"].max()) if len(wins) else None,
        "largest_loss_r": _f(losses["r"].min()) if len(losses) else None,
        "avg_win_usd": _f(wins["pnl"].mean()) if len(wins) else None,
        "avg_loss_usd": _f(losses["pnl"].mean()) if len(losses) else None,
        "median_win_usd": _f(wins["pnl"].median()) if len(wins) else None,
        "median_loss_usd": _f(losses["pnl"].median()) if len(losses) else None,
        "largest_win_usd": _f(tr["pnl"].max()) if n else None,
        "largest_loss_usd": _f(tr["pnl"].min()) if n else None,
        "avg_hold_sessions": _f(tr["hold_sessions"].mean()) if n else None,
        "max_hold_sessions": int(tr["hold_sessions"].max()) if n else None,
        "avg_hold_days": _f(tr["hold_days"].mean()) if n else None,
        "max_hold_days": _f(tr["hold_days"].max()) if n else None,
        "exits_by_reason": {k: int(v) for k, v in sorted(tr["exit_reason"].value_counts().items())},
        "target_source_mix": {str(k): int(v) for k, v in sorted(tr["target_source"].value_counts().items())},
    }


def r_stats(r: pd.Series, *, seed: str = SEED) -> dict:
    r = pd.Series(r, dtype=float)
    n = len(r)
    wins, losses = r[r > 0], r[r < 0]
    avg_w = wins.mean() if len(wins) else None
    avg_l = losses.mean() if len(losses) else None
    winrate_form = None
    if n:
        winrate_form = (len(wins) / n) * (avg_w or 0.0) + (len(losses) / n) * (avg_l or 0.0)
    return {
        "n": n,
        "mean_r": _f(r.mean()) if n else None,
        "expectancy_r": _f(r.mean()) if n else None,
        "expectancy_r_winrate_form": _f(winrate_form),
        "median_r": _f(r.median()) if n else None,
        "total_r": _f(r.sum()),
        "std_r": _f(r.std(ddof=1)) if n > 1 else None,
        "avg_win_r": _f(avg_w),
        "avg_loss_r": _f(avg_l),
        "payoff_ratio": _f(avg_w / abs(avg_l)) if avg_w is not None and avg_l else None,
        "profit_factor_r": _f(wins.sum() / abs(losses.sum())) if len(losses) else None,
        "mean_r_ci95": list(bootstrap_mean_ci(r.to_numpy(), seed=seed)),
    }


def drawdown_stats(equity: pd.Series) -> dict:
    """Max drawdown (%, peak->trough), its peak/trough/recovery sessions, and the longest underwater run."""
    v = equity.to_numpy(dtype=float)
    if len(v) == 0:
        return {"max_drawdown_pct": 0.0, "peak_session": None, "trough_session": None, "recovery_session": None,
                "drawdown_sessions": 0, "recovery_sessions": None, "longest_underwater_sessions": 0}
    peak = np.maximum.accumulate(v)
    dd = v / peak - 1.0
    trough = int(np.argmin(dd))
    peak_i = int(np.flatnonzero(v[: trough + 1] == peak[trough])[-1])
    rec = np.flatnonzero(v[trough:] >= peak[trough])
    rec_i = trough + int(rec[0]) if dd[trough] < 0 and len(rec) else (None if dd[trough] < 0 else trough)
    under = dd < 0
    longest = run = 0
    for u in under:
        run = run + 1 if u else 0
        longest = max(longest, run)
    day = lambda i: None if i is None else equity.index[i].date().isoformat()  # noqa: E731
    return {
        "max_drawdown_pct": float(-dd[trough] * 100.0),
        "peak_session": day(peak_i),
        "trough_session": day(trough),
        "recovery_session": day(rec_i),
        "drawdown_sessions": trough - peak_i,
        "recovery_sessions": None if rec_i is None else rec_i - trough,
        "longest_underwater_sessions": longest,
    }


def streaks(r: pd.Series) -> dict:
    """Longest consecutive r>0 and r<0 runs in the given (exit) order; r == 0 breaks both."""
    best_w = best_l = w = l = 0
    for x in pd.Series(r, dtype=float):
        w = w + 1 if x > 0 else 0
        l = l + 1 if x < 0 else 0
        best_w, best_l = max(best_w, w), max(best_l, l)
    return {"max_win_streak": best_w, "max_loss_streak": best_l}


def r_drawdown(r: pd.Series) -> float:
    """Largest peak-to-trough fall of cumulative R (cumulative starts at 0), in R."""
    cum = np.concatenate([[0.0], np.cumsum(pd.Series(r, dtype=float).to_numpy())])
    return float((np.maximum.accumulate(cum) - cum).max())


def breakdown(tr: pd.DataFrame, key: str) -> list[dict]:
    """Diagnostic per-group stats (never used to select)."""
    rows = []
    for k, g in tr.groupby(key, sort=True):
        rows.append({
            key: k if isinstance(k, str) else str(k),
            "n": len(g),
            "win_rate": _f((g["r"] > 0).mean()),
            "expectancy_r": _f(g["r"].mean()),
            "total_r": _f(g["r"].sum()),
            "net_expectancy_r": _f(g["net_r"].mean()),
            "total_net_r": _f(g["net_r"].sum()),
            "max_r_drawdown": r_drawdown(g["r"]),
            "small_sample": len(g) < SMALL_SAMPLE,
        })
    return rows


def classify(segments: dict[str, dict], *, integrity_ok: bool) -> str:
    """Spec §8 mechanical part. KEEP_FOR_ITERATION still needs a named failure mode (human step, report §3-4)."""
    if not integrity_ok or any(s["net_trades"] < MIN_TRADES for s in segments.values()):
        return "NEEDS_DIAGNOSTIC"
    if all(
        s["gross_mean_r"] is not None and s["gross_mean_r"] <= 0
        and s["gross_ci_hi"] is not None and s["gross_ci_hi"] <= REJECT_CI_HI
        for s in segments.values()
    ):
        return "REJECT"
    return "KEEP_FOR_ITERATION"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_baseline_report.py -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add backtest/baseline_report.py tests/test_baseline_report.py
git commit -m "Add breakout-retest baseline statistics (R, drawdown, streaks, breakdowns, §8 classification)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Engine-derived frames, risk, fill realism, reconciliation, segment metrics

**Files:**
- Modify: `backtest/baseline_report.py` (append)
- Test: `tests/test_baseline_report.py` (append)

**Interfaces:**
- Consumes: Task 2 functions; `backtest.portfolio.PortfolioResult` (`trades`, `trade_symbols`, `skipped`, `timeline`, `equity_curve`, `concurrency_samples`, `initial_capital`, `final_capital`, `metrics`), `PortfolioCandidate` (`symbol`, `entry_ts`, `stop_price`, `setup.target_price`, `setup.target_source`), `backtest.metrics.max_drawdown_pct(list[float]) -> float`, `strategy.trend.compute_trend_regime(df) -> pd.Series[TrendRegime]`.
- Produces:
  - `TRADE_COLUMNS: list[str]`
  - `regime_names(spy_df: pd.DataFrame) -> pd.Series` (index = SPY index, values `"BULLISH"|"NEUTRAL"|"BEARISH"`)
  - `build_trade_frame(result, candidates, regime: pd.Series) -> pd.DataFrame` (sorted by exit_ts, entry_ts, symbol)
  - `session_frame(result, trades: pd.DataFrame, closes: dict[str, pd.Series], regime: pd.Series) -> pd.DataFrame`
  - `risk_stats(trades, sessions, result) -> dict`
  - `fill_realism(trades, frames: dict[str, pd.DataFrame]) -> dict`
  - `reconcile(result, trades, sessions, *, entry_start: date, entry_end: date) -> dict[str, bool]`
  - `segment_metrics(result, trades, sessions, frames, benchmarks, *, entry_start, entry_end) -> dict`

- [ ] **Step 1: Append the failing tests to `tests/test_baseline_report.py`**

```python
# ---------------------------------------------------------------- engine-derived (Task 3)
from datetime import date

from backtest.baseline_report import (
    build_trade_frame,
    fill_realism,
    reconcile,
    regime_names,
    risk_stats,
    segment_metrics,
    session_frame,
)
from backtest.portfolio import PortfolioConfig, SymbolData, build_candidates, simulate_portfolio
from smc.types import StructureState, TradeSetup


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_baseline_report.py -q`
Expected: ImportError `cannot import name 'build_trade_frame'`

- [ ] **Step 3: Append the implementation to `backtest/baseline_report.py`**

Add these imports at the top of the module (below `import pandas as pd`):

```python
from datetime import date

from backtest.metrics import max_drawdown_pct
from strategy.trend import compute_trend_regime
```

Then append:

```python
TRADE_COLUMNS = [
    "symbol", "entry_ts", "exit_ts", "entry_k", "exit_k", "entry_price", "exit_price", "stop_price", "target_price",
    "target_source", "exit_reason", "shares", "r", "net_r", "pnl", "planned_risk", "realized_equity_at_entry",
    "risk_pct_at_entry", "hold_sessions", "hold_days", "mae_r", "mfe_r", "spy_regime",
]


def regime_names(spy_df: pd.DataFrame) -> pd.Series:
    """Existing EMA 20/50/200 regime (strategy/trend.py) on SPY, as names; backward-looking only."""
    return compute_trend_regime(spy_df).map(lambda x: x.name)


def build_trade_frame(result, candidates, regime: pd.Series) -> pd.DataFrame:
    """One row per closed trade, joined to its engine candidate (stop/target) by (symbol, entry_ts)."""
    cand = {(c.symbol, c.entry_ts): c for c in candidates}
    ts_to_k = {ts: k for k, ts in enumerate(result.timeline)}
    base = []
    for t, sym in zip(result.trades, result.trade_symbols):
        c = cand[(sym, t.entry_ts)]
        planned = t.shares * (t.entry_price - c.stop_price)
        base.append({
            "symbol": sym, "entry_ts": t.entry_ts, "exit_ts": t.exit_ts,
            "entry_k": ts_to_k[t.entry_ts], "exit_k": ts_to_k[t.exit_ts],
            "entry_price": t.entry_price, "exit_price": t.exit_price, "stop_price": c.stop_price,
            "target_price": c.setup.target_price, "target_source": c.setup.target_source,
            "exit_reason": t.exit_reason, "shares": t.shares, "r": t.r_multiple, "net_r": t.pnl / planned,
            "pnl": t.pnl, "planned_risk": planned,
            "hold_sessions": t.exit_index_pos - t.entry_index_pos, "hold_days": t.hold_duration_days,
            "mae_r": t.mae_r, "mfe_r": t.mfe_r, "spy_regime": regime.get(t.entry_ts, "UNKNOWN"),
        })
    tr = pd.DataFrame(base, columns=[c for c in TRADE_COLUMNS if c not in ("realized_equity_at_entry",
                                                                             "risk_pct_at_entry")])
    # Engine sizes on REALIZED equity: initial + pnl of trades exited in earlier sessions (entries precede exits
    # within a session, so same-session exits are excluded).
    realized = [
        result.initial_capital + float(tr.loc[tr["exit_k"] < k, "pnl"].sum()) for k in tr["entry_k"]
    ]
    tr["realized_equity_at_entry"] = realized
    tr["risk_pct_at_entry"] = tr["planned_risk"] / tr["realized_equity_at_entry"] if len(tr) else []
    tr = tr[TRADE_COLUMNS]
    return tr.sort_values(["exit_ts", "entry_ts", "symbol"], kind="mergesort").reset_index(drop=True)


def session_frame(result, trades: pd.DataFrame, closes: dict[str, pd.Series], regime: pd.Series) -> pd.DataFrame:
    """Per-session equity, open positions (engine's peak-heat sample), open risk, gross exposure, utilization."""
    timeline = pd.DatetimeIndex(result.timeline)
    n = len(timeline)
    open_pos = np.zeros(n, dtype=int)
    open_risk = np.zeros(n)
    exposure = np.zeros(n)
    realized_after = np.full(n, result.initial_capital, dtype=float)
    ff = {s: closes[s].reindex(timeline).ffill().to_numpy(dtype=float) for s in set(trades["symbol"])}
    for row in trades.itertuples(index=False):
        open_pos[row.entry_k: row.exit_k + 1] += 1
        open_risk[row.entry_k: row.exit_k + 1] += row.planned_risk
        exposure[row.entry_k: row.exit_k] += row.shares * ff[row.symbol][row.entry_k: row.exit_k]
        realized_after[row.exit_k:] += row.pnl
    equity = np.asarray(result.equity_curve, dtype=float)
    realized_before = np.concatenate([[result.initial_capital], realized_after[:-1]]) if n else realized_after
    return pd.DataFrame({
        "session": timeline,
        "equity": result.equity_curve,
        "open_positions": open_pos,
        "open_risk": open_risk,
        "realized_equity_before_entries": realized_before,
        "gross_exposure": exposure,
        "utilization": np.divide(exposure, equity, out=np.zeros(n), where=equity > 0),
        "spy_regime": [regime.get(ts, "UNKNOWN") for ts in timeline],
    })


def risk_stats(trades: pd.DataFrame, sessions: pd.DataFrame, result) -> dict:
    ps = sessions[sessions["open_positions"] > 0]
    pos_sessions_by_ticker = {
        s: int((g["exit_k"] - g["entry_k"] + 1).sum()) for s, g in trades.groupby("symbol", sort=True)
    }
    by_regime = sessions.groupby("spy_regime")["open_positions"].sum()
    total_ps = int(sessions["open_positions"].sum())
    open_risk_pct = sessions["open_risk"] / sessions["realized_equity_before_entries"]
    return {
        "risk_pct_per_trade_rule": 0.01,
        "mean_risk_pct_at_entry": _f(trades["risk_pct_at_entry"].mean()) if len(trades) else None,
        "max_risk_pct_at_entry": _f(trades["risk_pct_at_entry"].max()) if len(trades) else None,
        "n_trades_risk_below_rule": int((trades["risk_pct_at_entry"] < 0.01 - 1e-9).sum()),
        "max_open_risk_usd": _f(sessions["open_risk"].max()),
        "max_open_risk_pct": _f(open_risk_pct.max()),
        "max_simultaneous_positions": int(sessions["open_positions"].max()) if len(sessions) else 0,
        "avg_simultaneous_positions_engine": result.metrics.get("avg_concurrent_positions"),
        "utilization_mean_all_sessions": _f(sessions["utilization"].mean()),
        "utilization_mean_invested_sessions": _f(ps["utilization"].mean()) if len(ps) else None,
        "utilization_max": _f(sessions["utilization"].max()),
        "share_of_sessions_invested": _f(len(ps) / len(sessions)) if len(sessions) else None,
        "position_sessions_by_ticker": pos_sessions_by_ticker,
        "position_sessions_by_spy_regime": {str(k): int(v) for k, v in sorted(by_regime.items())},
        "position_sessions_total": total_ps,
        "skipped_by_reason": result.metrics.get("skipped_by_reason", {}),
    }


def fill_realism(trades: pd.DataFrame, frames: dict[str, pd.DataFrame]) -> dict:
    """Diagnostic only (spec §5): stop exits whose exit bar OPENED below the stop, re-priced at that open."""
    stops = trades[trades["exit_reason"] == "stop"]
    rows = []
    for row in stops.itertuples(index=False):
        o = float(frames[row.symbol].loc[row.exit_ts, "open"])
        if o < row.stop_price:
            rows.append((row.r, (o - row.entry_price) / (row.entry_price - row.stop_price)))
    booked = sum(r for r, _ in rows)
    at_open = sum(r2 for _, r2 in rows)
    return {
        "n_stop_exits": len(stops),
        "n_gap_through": len(rows),
        "share_gap_through": _f(len(rows) / len(stops)) if len(stops) else None,
        "mean_r_if_filled_at_open_gap_trades": _f(at_open / len(rows)) if rows else None,
        "total_r_shortfall": _f(at_open - booked) if rows else 0.0,
        "note": "entries fill at the signal bar's own close; not measurable from daily bars",
    }


def reconcile(result, trades: pd.DataFrame, sessions: pd.DataFrame, *, entry_start: date, entry_end: date) -> dict:
    eq = result.equity_curve
    tol = 1e-6 * result.initial_capital
    pnl_sum = float(trades["pnl"].sum())
    entry_days = trades["entry_ts"].map(lambda t: t.date())
    return {
        "pnl_sum_equals_final_minus_initial": bool(abs(pnl_sum - (result.final_capital - result.initial_capital)) <= tol),
        "final_mtm_equals_final_capital": bool(not eq or abs(eq[-1] - result.final_capital) <= tol),
        "trade_count_matches_engine": len(trades) == result.metrics["num_trades"],
        "concurrency_matches_engine": sessions["open_positions"].tolist() == list(result.concurrency_samples),
        "max_drawdown_matches_engine": bool(
            abs(drawdown_stats(pd.Series(eq, index=pd.DatetimeIndex(result.timeline)))["max_drawdown_pct"]
                - max_drawdown_pct(eq)) <= 1e-9) if eq else True,
        "exits_after_entries": bool((trades["exit_ts"] > trades["entry_ts"]).all()),
        "entries_inside_window": bool(((entry_days >= entry_start) & (entry_days <= entry_end)).all()),
        "risk_per_trade_within_rule": bool((trades["risk_pct_at_entry"] <= 0.01 + 1e-9).all()),
        "open_risk_within_cap": bool(
            (sessions["open_risk"] <= 0.10 * sessions["realized_equity_before_entries"] + 1e-6).all()),
        "max_positions_within_cap": bool((sessions["open_positions"] <= 10).all()),
        "only_full_legs": bool(all(t.leg == "full" for t in result.trades)),
    }


def segment_metrics(result, trades, sessions, frames, benchmarks, *, entry_start: date, entry_end: date) -> dict:
    tr = trades.copy()
    tr["year"] = tr["entry_ts"].map(lambda t: str(t.year))
    tr["quarter"] = tr["entry_ts"].map(lambda t: f"{t.year}Q{(t.month - 1) // 3 + 1}")
    tr["direction"] = "LONG"
    eq = pd.Series(result.equity_curve, index=pd.DatetimeIndex(result.timeline))
    m = result.metrics
    return sanitize({
        "engine": dict(m),
        "trades": trade_stats(tr),
        "r": r_stats(tr["r"]),
        "net_r": r_stats(tr["net_r"]),
        "profit_factor_usd": _f(tr.loc[tr.pnl > 0, "pnl"].sum() / abs(tr.loc[tr.pnl < 0, "pnl"].sum()))
        if (tr.pnl < 0).any() else None,
        "equity": {
            "initial_capital": result.initial_capital, "final_capital": result.final_capital,
            "total_return_pct": _f(m["total_return_pct"]), "cagr_pct": _f(m["cagr_pct"]),
            "sharpe": _f(m["sharpe"]), "sortino": _f(m["sortino"]), **drawdown_stats(eq),
        },
        "streaks": streaks(tr["r"]),
        "risk": risk_stats(tr, sessions, result),
        "breakdowns": {
            "ticker": breakdown(tr, "symbol"), "year": breakdown(tr, "year"), "quarter": breakdown(tr, "quarter"),
            "spy_regime": breakdown(tr, "spy_regime"), "direction": breakdown(tr, "direction"),
        },
        "fill_realism": fill_realism(tr, frames),
        "benchmarks": {b.name: b.metrics for b in benchmarks},
        "reconciliation": reconcile(result, tr, sessions, entry_start=entry_start, entry_end=entry_end),
    })
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_baseline_report.py -q`
Expected: all PASS. If `test_session_frame_reconciles_with_engine` fails on `equity`, compare element-wise with `pytest.approx` — the column is copied verbatim from `result.equity_curve`, so a mismatch means wrong ordering, not float noise.

- [ ] **Step 5: Commit**

```bash
git add backtest/baseline_report.py tests/test_baseline_report.py
git commit -m "Add baseline trade/session frames, risk, fill-realism diagnostic and reconciliation

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Runner script + integration tests (identity, frozen files, no-lookahead, determinism)

**Files:**
- Create: `scripts/breakout_retest_baseline.py`
- Test: `tests/test_breakout_retest_baseline.py`

**Interfaces:**
- Consumes: Task 1 (`PINS`, `load_segment`, `segment_symbol_data`, `REGIME_SYMBOL`), Task 3 (`build_trade_frame`, `session_frame`, `segment_metrics`, `regime_names`, `classify` from Task 2), `strategy.breakout_retest.generate_breakout_retest_signals`, `backtest.portfolio.{PortfolioConfig, simulate_portfolio, build_candidates, make_buy_hold_benchmarks}`, `backtest.v2.forward.lf_sha256(path) -> str`.
- Produces:
  - `COSTS: dict[str, tuple[float, float]]`, `FROZEN_FILES: tuple[str, ...]`, `SPEC_PATH: str`
  - `run_baseline(out_dir: Path, *, tickers: tuple[str, ...] = FROZEN_DAY_UNIVERSE, run_id: str) -> dict` — writes artifacts, returns `{"classification": str, "summary": dict}`
  - CLI: `python scripts/breakout_retest_baseline.py [--out DIR] [--run-id ID]`

- [ ] **Step 1: Write the failing tests**

```python
"""tests/test_breakout_retest_baseline.py: runner identity, frozen code, no-lookahead and determinism."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

import backtest.portfolio as portfolio
import strategy.breakout_retest as br
from backtest.baseline_data import PINS, load_segment

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("brb", ROOT / "scripts" / "breakout_retest_baseline.py")
brb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(brb)

_HAVE_SNAPSHOTS = all((p.snapshot_dir / "manifest.json").exists() for p in PINS.values())
needs_data = pytest.mark.skipif(not _HAVE_SNAPSHOTS, reason="pinned snapshots not present locally")


def test_runner_uses_the_existing_strategy_and_engine() -> None:
    assert brb.generate_breakout_retest_signals is br.generate_breakout_retest_signals
    assert brb.simulate_portfolio is portfolio.simulate_portfolio
    assert brb.build_candidates is portfolio.build_candidates
    assert brb.COSTS == {"GROSS": (0.0, 0.0), "NET": (0.0005, 0.0005)}


@pytest.mark.parametrize("rel", brb.FROZEN_FILES)
def test_frozen_files_identical_to_head(rel: str) -> None:
    head = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True, check=True).stdout
    assert (ROOT / rel).read_bytes().replace(b"\r\n", b"\n") == head.replace(b"\r\n", b"\n"), rel


@needs_data
@pytest.mark.parametrize("ticker", ["AAPL", "NVDA", "XOM"])
def test_no_future_data_truncation_invariance_on_real_bars(ticker: str) -> None:
    frames, _, _ = load_segment("P1", tickers=(ticker,))
    df = frames[ticker]
    full = br.generate_breakout_retest_signals(df)
    key = lambda s: (s.entry_index_pos, s.entry_ts, s.entry_price, s.stop_price, s.target_price, s.target_source)  # noqa: E731
    for k in (400, 800, 1200, 1600):
        part = br.generate_breakout_retest_signals(df.iloc[:k])
        assert [key(s) for s in part] == [key(s) for s in full if s.entry_index_pos <= k - 1], (ticker, k)


@needs_data
def test_subset_run_reconciles_and_is_deterministic(tmp_path: Path) -> None:
    tickers = ("AAPL", "MSFT", "NVDA")
    out1 = brb.run_baseline(tmp_path / "a", tickers=tickers, run_id="t")
    out2 = brb.run_baseline(tmp_path / "b", tickers=tickers, run_id="t")
    assert out1["classification"] == out2["classification"]
    for seg in ("P1", "P2"):
        for cost in ("GROSS", "NET"):
            d1, d2 = tmp_path / "a" / "t" / seg / cost, tmp_path / "b" / "t" / seg / cost
            for name in ("trades.csv", "equity.csv", "skipped.csv", "metrics.json"):
                assert (d1 / name).read_bytes() == (d2 / name).read_bytes(), (seg, cost, name)
            m = json.loads((d1 / "metrics.json").read_text(encoding="utf-8"))
            assert all(m["reconciliation"].values()), (seg, cost, m["reconciliation"])
    import pandas as pd
    p2 = pd.read_csv(tmp_path / "a" / "t" / "P2" / "NET" / "trades.csv", parse_dates=["entry_ts", "exit_ts"])
    assert (p2["entry_ts"].dt.date >= pd.Timestamp("2023-01-03").date()).all()
    assert (p2["exit_ts"].dt.date <= pd.Timestamp("2026-06-02").date()).all()
    cfg = json.loads((tmp_path / "a" / "t" / "config.json").read_text(encoding="utf-8"))
    assert cfg["universe"] == list(tickers) and cfg["costs"]["NET"] == {"commission_pct": 0.0005, "slippage_pct": 0.0005}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_breakout_retest_baseline.py -q`
Expected: FAIL (`FileNotFoundError` for `scripts/breakout_retest_baseline.py`)

- [ ] **Step 3: Implement `scripts/breakout_retest_baseline.py`**

```python
"""scripts/breakout_retest_baseline.py: V1 breakout-retest BASELINE (spec docs/breakout-retest-baseline-spec-2026-11-19.md).

Existing strategy (strategy.breakout_retest.generate_breakout_retest_signals, all defaults) -> existing portfolio
simulator (backtest.portfolio.simulate_portfolio, PortfolioConfig defaults except costs) on the pinned Stage R (P1)
and Stage H (P2) bars_all snapshots. No network; nothing after 2026-06-02. GROSS (0/0) and NET (existing 5+5 bps).
Signals are generated on each snapshot's full series; P2 drops entries before 2023-01-03 (warmup).

Usage:
    python scripts/breakout_retest_baseline.py [--out artifacts/breakout_retest_baseline] [--run-id ID]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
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
    classify,
    regime_names,
    segment_metrics,
    session_frame,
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

SPEC_PATH = "docs/breakout-retest-baseline-spec-2026-11-19.md"
COSTS: dict[str, tuple[float, float]] = {
    "GROSS": (0.0, 0.0),
    "NET": (S.BREAKOUT_COMMISSION_PCT, S.BREAKOUT_SLIPPAGE_PCT),
}
FROZEN_FILES: tuple[str, ...] = (
    "strategy/breakout_retest.py", "strategy/trend.py", "strategy/types.py",
    "backtest/portfolio.py", "backtest/engine.py", "backtest/metrics.py", "config/settings.py",
    "levels/support_resistance.py", "levels/types.py", "indicators/volume.py", "indicators/ema.py",
    "smc/signal.py", "smc/types.py", "smc/zones.py",
)
PARAMETERS = (
    "SWING_LOOKBACK", "ATR_PERIOD", "VOLUME_MA_PERIOD", "VOLUME_BREAKOUT_RATIO", "RETEST_TOLERANCE_ATR_MULT",
    "RETEST_MAX_BARS", "CONFIRMATION_MAX_BARS", "BREAKOUT_SL_ATR_MULT", "BREAKOUT_STOP_MODE",
    "BREAKOUT_TP_R_MULTIPLE", "MIN_BREAKOUT_RR", "EMA_FAST_PERIOD", "EMA_MID_PERIOD", "EMA_SLOW_PERIOD",
    "RISK_PCT_PER_TRADE", "MAX_CONCURRENT_POSITIONS", "MAX_PORTFOLIO_RISK_PCT",
    "BREAKOUT_COMMISSION_PCT", "BREAKOUT_SLIPPAGE_PCT",
)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def _json(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, default=str, allow_nan=False) + "\n"


def _csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, float_format="%.10g", lineterminator="\n")


def run_segment(segment: str, tickers: tuple[str, ...]) -> tuple[dict, dict]:
    pin = PINS[segment]
    frames, spy, provenance = load_segment(segment, tickers=tickers)
    regime = regime_names(spy)                       # on the full series (warmup included), backward-looking
    symbols = [
        segment_symbol_data(t, frames[t], generate_breakout_retest_signals(frames[t]), entry_start=pin.entry_start)
        for t in sorted(frames)
    ]
    spy_seg = spy[spy.index >= pd.Timestamp(pin.entry_start, tz="UTC")]
    seg_frames = {s.symbol: s.df for s in symbols}
    provenance["n_signals"] = {s.symbol: len(s.signals) for s in symbols}
    out: dict = {}
    for cost, (commission, slippage) in COSTS.items():
        cfg = PortfolioConfig(commission_pct=commission, slippage_pct=slippage)
        result = simulate_portfolio(symbols, cfg=cfg)
        candidates, _ = build_candidates(symbols, cfg=cfg)
        trades = build_trade_frame(result, candidates, regime)
        sessions = session_frame(result, trades, {s.symbol: s.df["close"] for s in symbols}, regime)
        benches = make_buy_hold_benchmarks(symbols, result.timeline, cfg=cfg, benchmark_df=spy_seg,
                                           benchmark_ticker="SPY")
        metrics = segment_metrics(result, trades, sessions, seg_frames, benches,
                                  entry_start=pin.entry_start, entry_end=pin.entry_end)
        skipped = pd.DataFrame([{"symbol": s.symbol, "entry_ts": s.entry_ts, "reason": s.reason}
                                for s in result.skipped], columns=["symbol", "entry_ts", "reason"])
        out[cost] = {"trades": trades, "sessions": sessions, "skipped": skipped, "metrics": metrics}
    return out, provenance


def _report_md(run_id: str, summary: dict, classification: str) -> str:
    L = [f"# Breakout-retest baseline run `{run_id}`", "",
         f"Spec: `{SPEC_PATH}`. Machine summary; the interpreted report is "
         "`docs/breakout-retest-baseline-report-2026-11-19.md`.", "",
         f"**Mechanical classification (spec §8): `{classification}`**", "",
         "| Segment | Cost | Trades | Win % | Mean R | Mean net R | Total R | PF (R) | Return % | Max DD % |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    fmt = lambda x, p=3: "—" if x is None else f"{x:.{p}f}"  # noqa: E731
    for seg in ("P1", "P2"):
        for cost in ("GROSS", "NET"):
            m = summary[seg][cost]
            L.append(f"| {seg} | {cost} | {m['trades']['n_trades']} | {fmt((m['trades']['win_rate'] or 0) * 100, 2)} "
                     f"| {fmt(m['r']['mean_r'])} | {fmt(m['net_r']['mean_r'])} | {fmt(m['r']['total_r'], 2)} "
                     f"| {fmt(m['r']['profit_factor_r'])} | {fmt(m['equity']['total_return_pct'], 2)} "
                     f"| {fmt(m['equity']['max_drawdown_pct'], 2)} |")
    return "\n".join(L) + "\n"


def run_baseline(out_dir: Path, *, tickers: tuple[str, ...] = FROZEN_DAY_UNIVERSE, run_id: str) -> dict:
    run_dir = Path(out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    summary: dict = {}
    provenance: dict = {}
    for seg in ("P1", "P2"):
        res, provenance[seg] = run_segment(seg, tuple(tickers))
        summary[seg] = {}
        for cost, r in res.items():
            d = run_dir / seg / cost
            d.mkdir(parents=True)
            _csv(r["trades"], d / "trades.csv")
            _csv(r["sessions"], d / "equity.csv")
            _csv(r["skipped"], d / "skipped.csv")
            (d / "metrics.json").write_text(_json(r["metrics"]), encoding="utf-8", newline="\n")
            summary[seg][cost] = r["metrics"]
    integrity_ok = all(all(summary[s][c]["reconciliation"].values()) for s in summary for c in summary[s])
    seg_inputs = {
        s: {"net_trades": summary[s]["NET"]["trades"]["n_trades"],
            "gross_mean_r": summary[s]["GROSS"]["r"]["mean_r"],
            "gross_ci_hi": summary[s]["GROSS"]["r"]["mean_r_ci95"][1]}
        for s in summary
    }
    classification = classify(seg_inputs, integrity_ok=integrity_ok)
    config = {
        "run_id": run_id,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "spec": {"path": SPEC_PATH, "sha256_lf": lf_sha256(ROOT / SPEC_PATH)},
        "git_commit": _git("rev-parse", "HEAD"),
        "frozen_files_sha256_lf": {p: lf_sha256(ROOT / p) for p in FROZEN_FILES},
        "frozen_files_dirty": _git("status", "--porcelain", "--", *FROZEN_FILES),
        "strategy": "strategy.breakout_retest.generate_breakout_retest_signals (all defaults, require_trend=True)",
        "simulator": "backtest.portfolio.simulate_portfolio (PortfolioConfig defaults; exit_mode=fixed)",
        "parameters": {p: getattr(S, p) for p in PARAMETERS},
        "universe": list(tickers),
        "regime_reference": "SPY via strategy.trend.compute_trend_regime (not traded)",
        "costs": {k: {"commission_pct": c, "slippage_pct": s} for k, (c, s) in COSTS.items()},
        "data": provenance,
        "classification_inputs": seg_inputs,
        "integrity_ok": integrity_ok,
        "classification": classification,
    }
    (run_dir / "config.json").write_text(_json(config), encoding="utf-8", newline="\n")
    (run_dir / "report.md").write_text(_report_md(run_id, summary, classification), encoding="utf-8", newline="\n")
    return {"classification": classification, "summary": summary, "run_dir": str(run_dir)}


def main() -> None:
    ap = argparse.ArgumentParser(description="V1 breakout-retest baseline (frozen spec)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "breakout_retest_baseline"))
    ap.add_argument("--run-id", default="baseline-v1_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    args = ap.parse_args()
    out = run_baseline(Path(args.out), run_id=args.run_id)
    print(f"run_dir={out['run_dir']}")
    print(f"classification={out['classification']}")
    print(Path(out["run_dir"], "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_breakout_retest_baseline.py -q`
Expected: all PASS.
- If `test_no_future_data_truncation_invariance_on_real_bars` FAILS: this is a genuine look-ahead finding in the existing strategy. **Do not change strategy code.** Record the failing ticker/cut and the differing signal, mark it as an integrity failure (it forces NEEDS_DIAGNOSTIC per spec §8), continue with Task 5, and report it prominently.
- If `allow_nan=False` raises in `_json`: a value escaped `sanitize`; wrap it with `sanitize(...)` in `baseline_report.py` rather than relaxing `allow_nan`.

- [ ] **Step 5: Commit**

```bash
git add scripts/breakout_retest_baseline.py tests/test_breakout_retest_baseline.py
git commit -m "Add breakout-retest baseline runner (existing strategy + portfolio engine, P1/P2, GROSS/NET)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Run the frozen baseline and verify

**Files:**
- Create: `artifacts/breakout_retest_baseline/baseline-v1_<UTC>/` (from the run)

- [ ] **Step 1: Confirm a clean code state for frozen files**

Run: `git status --porcelain -- strategy config smc levels indicators backtest/engine.py backtest/portfolio.py backtest/metrics.py backtest/v2`
Expected: empty output.

- [ ] **Step 2: Run the baseline once**

Run: `python scripts/breakout_retest_baseline.py`
Expected: prints `run_dir=...`, `classification=...`, and the summary table. Note the run_id.

- [ ] **Step 3: Check integrity in the written config**

Run: `python -c "import json,sys; c=json.load(open(sys.argv[1]+'/config.json')); print(c['integrity_ok'], c['classification'], c['frozen_files_dirty']=='' , c['classification_inputs'])" artifacts/breakout_retest_baseline/<run_id>`
Expected: `True <label> True {...}`. If `integrity_ok` is False, open each `metrics.json` `reconciliation` block, record which check failed, and do NOT rerun with changes — the result is NEEDS_DIAGNOSTIC.

- [ ] **Step 4: Run the existing strategy tests and all new tests (targeted only)**

Run: `python -m pytest tests/test_breakout_retest.py tests/test_backtest_engine.py tests/test_backtest_portfolio.py tests/test_backtest_breakout_retest.py tests/test_backtest_metrics.py tests/test_baseline_data.py tests/test_baseline_report.py tests/test_breakout_retest_baseline.py -q`
Expected: all PASS; record the pass count for the report.

- [ ] **Step 5: Commit the artifacts**

```bash
git add artifacts/breakout_retest_baseline/<run_id>
git commit -m "Record V1 breakout-retest baseline run <run_id> (classification: <label>)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Interpreted baseline report

**Files:**
- Create: `docs/breakout-retest-baseline-report-2026-11-19.md`

- [ ] **Step 1: Extract the numbers**

Run: `python -c "import json,sys; r=sys.argv[1]; [print(s,c,json.dumps({k:json.load(open(f'{r}/{s}/{c}/metrics.json'))[k] for k in ('trades','r','net_r','equity','streaks','risk','fill_realism','benchmarks','profit_factor_usd')},indent=1)) for s in ('P1','P2') for c in ('GROSS','NET')]" artifacts/breakout_retest_baseline/<run_id>`
Also read `breakdowns` (ticker, year, quarter, spy_regime) from each NET `metrics.json`.

- [ ] **Step 2: Write the report with exactly these sections**

```markdown
# V1 breakout-retest baseline report (2026-11-19)

Run `<run_id>`; spec `docs/breakout-retest-baseline-spec-2026-11-19.md` (`56c3bdb`); code commit `<git_commit from config.json>`.
Labels: FACT (from the artifacts), OBSERVATION (pattern across facts), HYPOTHESIS (untested explanation).

## 1. What was tested
<strategy function + defaults, simulator + config, data pins, universe, P1/P2, costs — copy from config.json>

## 2. Baseline results
<one table per segment, GROSS and NET side by side: trades, win rate, avg/median win and loss (R and $), largest
win/loss, mean/median/total/std R, mean net R + CI95, payoff, PF (R and $), return %, CAGR, max DD %, DD duration,
recovery, streaks, max open risk, max positions, utilization, skipped by reason, fill-realism counts;
equal-weight buy-and-hold as context>

## 3. What the results actually tell us
### FACT
### OBSERVATION
### HYPOTHESIS

## 4. Main weaknesses
<at most 3; each: Evidence (numbers), Likely mechanism, Confidence, Proposed experiment, Expected measurable
outcome, Rejection criterion>

## 5. Strategy decision
`<KEEP_FOR_ITERATION | NEEDS_DIAGNOSTIC | REJECT>` — mechanical §8 result plus the named failure mode
(if KEEP and no failure mode can be named → NEEDS_DIAGNOSTIC).

## 6. Next experiment
<exactly ONE single-change experiment addressing weakness #1; not implemented here>

## 7. Validation
<tests executed + pass counts; files created; files changed (none in frozen paths);
`git diff --stat 56c3bdb..HEAD`; frozen_files_dirty == "" confirmation>
```

Rules for filling it: every number comes from the run's `metrics.json`/`config.json`; breakdowns are described as diagnostic, never as a selection; quarter rows with `small_sample` are flagged; do not call P2 "out-of-sample" without the qualifier from spec §11 (segment, not blind).

- [ ] **Step 3: Commit**

```bash
git add docs/breakout-retest-baseline-report-2026-11-19.md
git commit -m "docs: V1 breakout-retest baseline report (<label>)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
