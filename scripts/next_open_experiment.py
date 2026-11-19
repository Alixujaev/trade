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
