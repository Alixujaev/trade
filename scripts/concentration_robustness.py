"""scripts/concentration_robustness.py: exploratory concentration / outlier / parameter-sensitivity diagnostics for the
V1 breakout-retest baseline (`concentration-robustness-v1`; definitions in backtest/concentration_robustness.py).

Reads only the pinned local P1/P2 snapshots (manifest-verified, nothing after 2026-06-02) with sockets blocked.
The baseline variant is computed with exactly the baseline runner's calls and must equal the committed NET
`trades.csv` / `skipped.csv` byte-for-byte (LF). Each parameter variant changes one keyword argument of
`generate_breakout_retest_signals`; nothing else changes. No variant is adopted; this is not optimization.

Usage:
    python scripts/concentration_robustness.py [--out artifacts/concentration_robustness] [--run-id ID]
"""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import socket
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.concentration_robustness as cr  # noqa: E402
from backtest.baseline_data import BOUNDARY, PINS, load_segment, segment_symbol_data  # noqa: E402
from backtest.baseline_report import build_trade_frame, r_stats, regime_names  # noqa: E402
from backtest.portfolio import PortfolioConfig, build_candidates, simulate_portfolio  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402
import config.settings as S  # noqa: E402
from config.day_universe import FROZEN_DAY_UNIVERSE  # noqa: E402
from strategy.breakout_retest import generate_breakout_retest_signals  # noqa: E402

BASELINE_RUN_DIR = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
NET = (S.BREAKOUT_COMMISSION_PCT, S.BREAKOUT_SLIPPAGE_PCT)
_bspec = importlib.util.spec_from_file_location("breakout_retest_baseline", ROOT / "scripts" / "breakout_retest_baseline.py")
_brb = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(_brb)
FROZEN_FILES = _brb.FROZEN_FILES + ("backtest/baseline_data.py", "backtest/baseline_report.py")


class NetworkBlocked(RuntimeError):
    pass


def _raise(*_a, **_k):
    raise NetworkBlocked("network disabled during concentration-robustness-v1")


@contextlib.contextmanager
def no_network():
    saved = (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
             socket.getaddrinfo)
    socket.socket.__init__ = socket.socket.connect = socket.socket.connect_ex = _raise
    socket.create_connection = socket.getaddrinfo = _raise
    try:
        yield
    finally:
        (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
         socket.getaddrinfo) = saved


def _socket_blocked() -> bool:
    try:
        socket.socket()
    except NetworkBlocked:
        return True
    return False


def _git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def _lf(p: Path) -> bytes:
    return p.read_bytes().replace(b"\r\n", b"\n")


def run_variant(frames: dict, regime: pd.Series, seg: str, kwargs: dict) -> dict:
    """The baseline runner's NET path with one strategy keyword argument changed (none for the baseline)."""
    pin = PINS[seg]
    symbols = [segment_symbol_data(t, frames[t], generate_breakout_retest_signals(frames[t], **kwargs),
                                   entry_start=pin.entry_start) for t in sorted(frames)]
    cfg = PortfolioConfig(commission_pct=NET[0], slippage_pct=NET[1])
    result = simulate_portfolio(symbols, cfg=cfg)
    cands, _ = build_candidates(symbols, cfg=cfg)
    trades = build_trade_frame(result, cands, regime)
    skipped = pd.DataFrame([{"symbol": s.symbol, "entry_ts": s.entry_ts, "reason": s.reason}
                            for s in result.skipped], columns=["symbol", "entry_ts", "reason"])
    return {"trades": trades, "skipped": skipped, "max_drawdown_pct": float(result.metrics["max_drawdown_pct"]),
            "n_signals": sum(len(s.signals) for s in symbols)}


def _variant_row(seg: str, v: dict, out: dict, base_mean: float) -> dict:
    s = cr.stats(out["trades"]["net_r"])
    pf = r_stats(out["trades"]["net_r"])["profit_factor_r"]
    (arg, val), = v["kwargs"].items() if v["kwargs"] else (("-", None),)
    return {"segment": seg, "variant": v["id"], "argument": arg, "value": val,
            "baseline_value": v.get("baseline_value"), "n_signals": out["n_signals"], "n_trades": s["n"],
            "mean_net_r": s["mean"], "ci_lo": s["ci_lo"], "ci_hi": s["ci_hi"], "profit_factor_r": pf,
            "total_net_r": s["total"], "max_drawdown_pct": out["max_drawdown_pct"],
            "delta_mean_vs_baseline": None if s["mean"] is None else s["mean"] - base_mean}


def run(out_dir: Path, *, run_id: str) -> dict:
    with no_network():
        return _run(out_dir, run_id=run_id)


def _run(out_dir: Path, *, run_id: str) -> dict:
    integrity: dict = {
        "frozen_files_clean_vs_head": _git_ok("diff", "--quiet", "HEAD", "--", *FROZEN_FILES),
        "baseline_artifacts_clean_vs_head": _git_ok("diff", "--quiet", "HEAD", "--", str(BASELINE_RUN_DIR.relative_to(ROOT))),
        "pins_unchanged": [(p.entry_start.isoformat(), p.entry_end.isoformat()) for p in PINS.values()]
        == [("2016-01-04", "2022-12-30"), ("2023-01-03", "2026-06-02")] and BOUNDARY.isoformat() == "2026-06-02",
        "socket_blocked": _socket_blocked(),
    }
    grid = cr.variant_grid()
    analysis, rows, flags, prov = {}, [], {}, {}
    for seg in ("P1", "P2"):
        frames, spy, p = load_segment(seg, tickers=FROZEN_DAY_UNIVERSE)
        prov[seg] = {k: p[k] for k in ("snapshot_id", "manifest_sha256", "first_session", "last_session")}
        regime = regime_names(spy)
        base = run_variant(frames, regime, seg, {})
        base2 = run_variant(frames, regime, seg, {})
        integrity[f"{seg}_baseline_trades_equal_artifact"] = \
            _csv(base["trades"]) == _lf(BASELINE_RUN_DIR / seg / "NET" / "trades.csv")
        integrity[f"{seg}_baseline_skipped_equal_artifact"] = \
            _csv(base["skipped"]) == _lf(BASELINE_RUN_DIR / seg / "NET" / "skipped.csv")
        integrity[f"{seg}_baseline_deterministic"] = _csv(base["trades"]) == _csv(base2["trades"])
        a1 = cr.analyze_trades(base["trades"])
        integrity[f"{seg}_analysis_deterministic"] = cr.json_bytes(a1) == cr.json_bytes(cr.analyze_trades(base["trades"]))
        a1["episode_2020"] = cr.episode(base["trades"], *cr.EPISODE_2020)
        analysis[seg] = a1
        base_mean = a1["overall"]["mean"]
        seg_rows = [_variant_row(seg, grid[0], base, base_mean)]
        for v in grid[1:]:
            seg_rows.append(_variant_row(seg, v, run_variant(frames, regime, seg, v["kwargs"]), base_mean))
        rows.extend(seg_rows)
        flags[seg] = cr.flags_for(a1, [r["mean_net_r"] for r in seg_rows])
    integrity_ok = all(v is True for v in integrity.values())
    label = cr.decide(flags, integrity_ok=integrity_ok)
    run_dir = Path(out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "analysis.json").write_bytes(cr.json_bytes(analysis))
    (run_dir / "parameter_variants.csv").write_bytes(_csv(pd.DataFrame(rows)))
    (run_dir / "decision.json").write_bytes(cr.json_bytes({"label": label, "flags": flags, "integrity": integrity,
                                                           "integrity_ok": integrity_ok,
                                                           "rule": cr.decide.__doc__}))
    (run_dir / "config.json").write_bytes(cr.json_bytes({
        "experiment_id": cr.EXPERIMENT_ID, "run_id": run_id, "created_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
        "module_sha256_lf": lf_sha256(ROOT / "backtest" / "concentration_robustness.py"),
        "frozen_files_sha256_lf": {f: lf_sha256(ROOT / f) for f in FROZEN_FILES},
        "grid": grid, "data": prov, "cost": {"commission_pct": NET[0], "slippage_pct": NET[1]},
        "exploratory": True}))
    return {"run_dir": str(run_dir), "label": label, "integrity_ok": integrity_ok}


def main() -> None:
    ap = argparse.ArgumentParser(description="concentration-robustness-v1 (exploratory, offline)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "concentration_robustness"))
    ap.add_argument("--run-id", default=f"{cr.EXPERIMENT_ID}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    a = ap.parse_args()
    out = run(Path(a.out), run_id=a.run_id)
    print(f"run_dir={out['run_dir']}\nintegrity_ok={out['integrity_ok']}\nlabel={out['label']}")


if __name__ == "__main__":
    main()
