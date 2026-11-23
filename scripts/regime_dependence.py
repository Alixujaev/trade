"""scripts/regime_dependence.py: time / SPY-regime dependence diagnostic `regime-dependence-v1` (exploratory, offline).

Definitions and the decision rule are frozen in backtest/regime_dependence.py. Baseline trades are reproduced with the
concentration-robustness runner's baseline path (no strategy kwargs) and must equal the committed NET artifacts
byte-for-byte; SPY closes come from the same pinned snapshot. Sockets are blocked for the whole run.

Usage:
    python scripts/regime_dependence.py [--out artifacts/regime_dependence] [--run-id ID]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.regime_dependence as rd  # noqa: E402
from backtest.baseline_data import BOUNDARY, PINS, load_segment  # noqa: E402
from backtest.baseline_report import regime_names  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402
from config.day_universe import FROZEN_DAY_UNIVERSE  # noqa: E402

_s = importlib.util.spec_from_file_location("concentration_runner", ROOT / "scripts" / "concentration_robustness.py")
cs = importlib.util.module_from_spec(_s)
_s.loader.exec_module(cs)

PREVIOUS_ROBUSTNESS_DIR = ROOT / "artifacts" / "concentration_robustness"


def _tree_hash(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file()):
        h.update(p.relative_to(d).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def run(out_dir: Path, *, run_id: str) -> dict:
    with cs.no_network():
        return _run(out_dir, run_id=run_id)


def _run(out_dir: Path, *, run_id: str) -> dict:
    prev_before = _tree_hash(PREVIOUS_ROBUSTNESS_DIR) if PREVIOUS_ROBUSTNESS_DIR.exists() else None
    integrity: dict = {
        "frozen_files_clean_vs_head": cs._git_ok("diff", "--quiet", "HEAD", "--", *cs.FROZEN_FILES),
        "baseline_artifacts_clean_vs_head":
            cs._git_ok("diff", "--quiet", "HEAD", "--", str(cs.BASELINE_RUN_DIR.relative_to(ROOT))),
        "pins_unchanged": [(p.entry_start.isoformat(), p.entry_end.isoformat()) for p in PINS.values()]
        == [("2016-01-04", "2022-12-30"), ("2023-01-03", "2026-06-02")] and BOUNDARY.isoformat() == "2026-06-02",
        "socket_blocked": cs._socket_blocked(),
    }
    analysis, files, prov = {}, {}, {}
    for seg, n_expected in (("P1", 214), ("P2", 142)):
        frames, spy, p = load_segment(seg, tickers=FROZEN_DAY_UNIVERSE)
        prov[seg] = {k: p[k] for k in ("snapshot_id", "manifest_sha256", "first_session", "last_session")}
        base = cs.run_variant(frames, regime_names(spy), seg, {})
        tr = base["trades"]
        integrity[f"{seg}_trades_equal_artifact"] = cs._csv(tr) == cs._lf(cs.BASELINE_RUN_DIR / seg / "NET" / "trades.csv")
        integrity[f"{seg}_trade_count_reconciles"] = len(tr) == n_expected
        integrity[f"{seg}_no_post_boundary_data"] = (spy.index.max().date() <= BOUNDARY
                                                     and tr["exit_ts"].max().date() <= BOUNDARY)
        a = rd.analyze_period(tr, spy["close"])
        integrity[f"{seg}_analysis_deterministic"] = rd.json_bytes(a) == rd.json_bytes(rd.analyze_period(tr, spy["close"]))
        lab = rd.label_trades(tr, spy["close"])
        integrity[f"{seg}_labels_reconcile"] = (len(lab) == len(tr)
                                               and sum(v["n"] for v in a["trend"]["table"].values()) == len(tr)
                                               and not lab.duplicated(["symbol", "entry_ts"]).any())
        analysis[seg] = a
        files[f"trade_regimes_{seg}.csv"] = cs._csv(lab)
    dim = rd.assess_dimension(analysis["P1"]["trend"]["table"], analysis["P2"]["trend"]["table"],
                              analysis["P1"]["trend"]["table_excluding_2020_episode"])
    time_clear = rd.time_variation_clear([analysis[s]["annual"] for s in ("P1", "P2")])
    removal_stable = all(v["mean"] is not None and v["mean"] > 0
                         for s in ("P1", "P2") for v in analysis[s]["trend"]["removal"]["removed"].values())
    integrity["previous_robustness_artifacts_unchanged"] = (
        prev_before is None or _tree_hash(PREVIOUS_ROBUSTNESS_DIR) == prev_before)
    integrity_ok = all(v is True for v in integrity.values())
    label = rd.decide(integrity_ok=integrity_ok, dimensions=[dim], time_clear=time_clear,
                      removal_stable=removal_stable)
    run_dir = Path(out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        (run_dir / name).write_bytes(data)
    (run_dir / "analysis.json").write_bytes(rd.json_bytes(analysis))
    (run_dir / "decision.json").write_bytes(rd.json_bytes({
        "label": label, "integrity_ok": integrity_ok, "integrity": integrity,
        "dimensions": {"spy_trend_sma50_200": dim, "spy_volatility": rd.VOLATILITY_STATUS},
        "time_variation_clear": time_clear, "regime_removal_stable": removal_stable,
        "rule": rd.__doc__}))
    (run_dir / "config.json").write_bytes(rd.json_bytes({
        "experiment_id": rd.EXPERIMENT_ID, "run_id": run_id, "created_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
        "module_sha256_lf": lf_sha256(ROOT / "backtest" / "regime_dependence.py"),
        "frozen_files_sha256_lf": {f: lf_sha256(ROOT / f) for f in cs.FROZEN_FILES}, "data": prov,
        "exploratory": True}))
    return {"run_dir": str(run_dir), "label": label, "integrity_ok": integrity_ok}


def main() -> None:
    ap = argparse.ArgumentParser(description="regime-dependence-v1 (exploratory, offline)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "regime_dependence"))
    ap.add_argument("--run-id", default=f"{rd.EXPERIMENT_ID}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    a = ap.parse_args()
    out = run(Path(a.out), run_id=a.run_id)
    print(f"run_dir={out['run_dir']}\nintegrity_ok={out['integrity_ok']}\nlabel={out['label']}")


if __name__ == "__main__":
    main()
