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
