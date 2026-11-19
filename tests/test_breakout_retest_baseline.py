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
