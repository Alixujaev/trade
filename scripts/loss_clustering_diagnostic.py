"""scripts/loss_clustering_diagnostic.py: Loss Clustering Diagnostic v1 runner.

Spec docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md (frozen at dd6cc31). Reads ONLY the pinned V1
breakout-retest baseline artifacts; no strategy re-run, no market data, no network (socket creation blocked during the
analysis). Runs the analysis twice and requires byte-identical outputs (I8).

Usage:
    python scripts/loss_clustering_diagnostic.py [--out artifacts/loss_clustering_diagnostic] [--run-id ID]
"""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import filecmp
import json
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.loss_clustering as lc  # noqa: E402
from backtest.baseline_data import PINS  # noqa: E402
from backtest.baseline_report import bootstrap_mean_ci, sanitize, streaks  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402
from config.day_universe import FROZEN_DAY_UNIVERSE  # noqa: E402

EXPERIMENT_ID = "loss-clustering-v1"
SPEC_PATH = "docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md"
SPEC_COMMIT = "dd6cc31"
SOURCE_RUN = "artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z"
SOURCE_RUN_ID = "baseline-v1_20261119T203338Z"
BASELINE_SPEC_PATH = "docs/breakout-retest-baseline-spec-2026-11-19.md"
PERIODS = ("P1", "P2")
N_SIM = lc.N_SIM
PINNED_SHA256 = {
    "P1/NET/trades.csv": "c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2",
    "P1/NET/metrics.json": "c2f837255aff4990d3cae41ed8f03ab63a203e3e2d6e36549d948fd60f6abe61",
    "P2/NET/trades.csv": "3f53b87397b89b603e20abb4e0c08b1b99278708f27af9f269219f5fa1fd8b04",
    "P2/NET/metrics.json": "dcd74aeabf6075d1d7332f681c9062f2587a2b0b94432727a5c55cb74b35223e",
    "config.json": "5919e81987182c7f540f6561341e1645d88550100d2842335780fd5555a65bc9",
}
FROZEN_PATHS = (
    "artifacts/breakout_retest_baseline", "strategy", "backtest/engine.py", "backtest/portfolio.py",
    "backtest/exits.py", "backtest/metrics.py", "backtest/baseline_data.py", "backtest/baseline_report.py",
    "scripts/breakout_retest_baseline.py", "config", SPEC_PATH,
)
SEEDS = {p: {"bernoulli": f"{EXPERIMENT_ID}:{p}:bernoulli", "netr": f"{EXPERIMENT_ID}:{p}:netr"} for p in PERIODS}
CONTAMINATION = (
    "P1 longest losing streak 26 was public before this diagnostic (baseline report section 3).",
    "P2 longest losing streak 9 was public before this diagnostic (next-open report table).",
    "Loss rates of about 0.53 (P1) and 0.49 (P2) follow from the published win rates.",
    "The SPY-regime breakdown and the February-March 2020 episode are prior baseline evidence (baseline report sections 2-3).",
    "A rough iid longest-streak expectation was about 8 (P1) and 7 (P2): P1 S1 was very likely to have p <= 0.05; P2 was uncertain.",
)
DESCRIPTIVE_UPPER = ("n_runs_ge3", "n_runs_ge10")


class NetworkBlocked(RuntimeError):
    pass


def _raise(*_a, **_k):
    raise NetworkBlocked("network disabled during the loss-clustering analysis (spec I7)")


@contextlib.contextmanager
def no_network():
    saved = (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
             socket.getaddrinfo)
    socket.socket.__init__ = _raise
    socket.socket.connect = _raise
    socket.socket.connect_ex = _raise
    socket.create_connection = _raise
    socket.getaddrinfo = _raise
    try:
        yield
    finally:
        (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
         socket.getaddrinfo) = saved


def _json(obj) -> bytes:
    return (json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def _git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def _git_out(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def verify_sources(root: Path = ROOT) -> dict:
    base = Path(root) / SOURCE_RUN
    out = {"sha256": {rel: lf_sha256(base / rel) == h for rel, h in PINNED_SHA256.items()}}
    cfg = json.loads((base / "config.json").read_text(encoding="utf-8"))
    out["config_run_id"] = cfg.get("run_id") == SOURCE_RUN_ID
    out["config_spec_path"] = cfg.get("spec", {}).get("path") == BASELINE_SPEC_PATH
    return out


def frozen_unchanged() -> dict:
    return {
        "git_diff_clean_since_spec": _git_ok("diff", "--quiet", SPEC_COMMIT, "--", *FROZEN_PATHS),
        "no_untracked_baseline_artifacts":
            _git_out("ls-files", "--others", "--", "artifacts/breakout_retest_baseline") == "",
    }


def load_inputs(root: Path = ROOT):
    base = Path(root) / SOURCE_RUN
    seqs = {p: lc.load_sequence(base / p / "NET" / "trades.csv", p) for p in PERIODS}
    metrics = {p: json.loads((base / p / "NET" / "metrics.json").read_text(encoding="utf-8")) for p in PERIODS}
    src_cfg = json.loads((base / "config.json").read_text(encoding="utf-8"))
    return seqs, metrics, src_cfg


def reconcile(seq: pd.DataFrame, m: dict) -> dict:
    net = seq["net_r"].to_numpy(dtype=float)
    lo, hi = bootstrap_mean_ci(net)
    ci = m["net_r"]["mean_r_ci95"]
    return {
        "n_trades": len(seq) == m["trades"]["n_trades"],
        "n_net_wins": int((net > 0).sum()) == m["trades"]["n_net_wins"],
        "mean_net_r": abs(float(net.mean()) - m["net_r"]["mean_r"]) <= 1e-8,
        "total_net_r": abs(float(net.sum()) - m["net_r"]["total_r"]) <= 1e-6,
        "gross_streaks": streaks(seq["r"]) == m["streaks"],
        "mean_net_r_ci95": abs(lo - ci[0]) <= 1e-8 and abs(hi - ci[1]) <= 1e-8,
    }


def order_ok(seq: pd.DataFrame) -> bool:
    s = seq.sort_values(["exit_ts", "entry_ts", "symbol"], kind="mergesort")
    return bool((s["source_row"].to_numpy() == np.arange(len(seq))).all())


def periods_ok(seqs: dict) -> dict:
    out = {}
    for p in PERIODS:
        d = seqs[p]["entry_ts"].dt.tz_convert(lc.NY).dt.date
        out[f"{p}_entries_inside_window"] = bool(((d >= PINS[p].entry_start) & (d <= PINS[p].entry_end)).all())
        out[f"{p}_exit_not_before_entry"] = bool((seqs[p]["exit_ts"] >= seqs[p]["entry_ts"]).all())
    keys = {p: set(zip(seqs[p]["symbol"], seqs[p]["entry_ts"])) for p in PERIODS}
    out["no_trade_in_both_periods"] = not (keys["P1"] & keys["P2"])
    return out


def universe_ok(src_cfg: dict) -> bool:
    return src_cfg.get("universe") == list(FROZEN_DAY_UNIVERSE) and len(FROZEN_DAY_UNIVERSE) == 25


def regime_verbatim(seq: pd.DataFrame, path: Path) -> bool:
    return seq["spy_regime"].tolist() == pd.read_csv(path)["spy_regime"].astype(str).tolist()


def _row(stat: str, obs, sims, *, primary: bool, tail: str) -> dict:
    if sims is None or obs is None:
        return {"statistic": stat, "primary": primary, "observed": obs, "iid_median": None, "iid_q025": None,
                "iid_q975": None, "tail": tail, "tail_share": None, "tail_share_text": lc.format_p(None),
                "p_le_0_05": False if primary else None}
    share = lc.upper_tail(sims, obs) if tail == "upper" else lc.lower_tail(sims, obs)
    q = lc.summarize(sims)
    return {"statistic": stat, "primary": primary, "observed": obs, "iid_median": q["median"], "iid_q025": q["q025"],
            "iid_q975": q["q975"], "tail": tail, "tail_share": share, "tail_share_text": lc.format_p(share),
            "p_le_0_05": (share <= lc.ALPHA) if primary else None}


def analyze(seqs: dict) -> tuple[dict, dict, dict]:
    files: dict[str, bytes] = {}
    streak_out, iid_out, comp, pvals = {}, {}, {}, {}
    for p in PERIODS:
        seq = seqs[p]
        obs = lc.streak_summary(seq["loss"])
        counts = lc.outcome_counts(seq)
        roll = lc.rolling20(seq)
        mon = lc.monthly(seq)
        n, p_hat = counts["n_trades"], counts["n_losses"] / counts["n_trades"]
        sims = lc.sim_streak_stats(lc.bernoulli_matrix(n, p_hat, SEEDS[p]["bernoulli"], N_SIM))
        net_sims = lc.worst_rolling_mean(lc.netr_matrix(seq["net_r"].to_numpy(), SEEDS[p]["netr"], N_SIM))
        obs_worst = lc.rolling_summary(roll)["worst_mean_net_r"]
        rows = [_row(s, obs[s], sims[s], primary=True, tail="upper") for s in lc.PRIMARY]
        rows += [_row(s, obs[s], sims[s], primary=False, tail="upper") for s in DESCRIPTIVE_UPPER]
        rows.append(_row("worst_rolling20_mean_net_r", obs_worst, net_sims, primary=False, tail="lower"))
        comp[p] = rows
        pvals[p] = {r["statistic"]: r["tail_share"] for r in rows if r["primary"]}
        lo, hi = bootstrap_mean_ci(seq["net_r"].to_numpy(dtype=float))
        streak_out[p] = {**counts, **obs, "mean_net_r": float(seq["net_r"].mean()), "mean_net_r_ci95": [lo, hi],
                         "n_tickers_with_trades": int(seq["symbol"].nunique()),
                         "rolling20": lc.rolling_summary(roll), "monthly_concentration": lc.concentration(mon),
                         "losses_by_spy_regime_PREVIOUSLY_DISCLOSED":
                             {str(k): int(v) for k, v in sorted(seq.loc[seq["loss"], "spy_regime"].value_counts().items())}}
        iid_out[p] = {"n": n, "p_hat": p_hat, "n_sim": N_SIM, "seeds": SEEDS[p],
                      "stats": {s: (lc.summarize(sims[s]) if sims[s] is not None else None)
                                for s in (*lc.PRIMARY, *DESCRIPTIVE_UPPER)},
                      "worst_rolling20_mean_net_r": lc.summarize(net_sims) if net_sims is not None else None}
        files[f"sequence_{p}.csv"] = _csv(seq)
        files[f"rolling_{p}.csv"] = _csv(roll)
        files[f"monthly_{p}.csv"] = _csv(mon)
    combined = pd.concat([seqs["P1"], seqs["P2"]], ignore_index=True)
    streak_out["combined_descriptive"] = {**lc.outcome_counts(combined), **lc.streak_summary(combined["loss"]),
                                          "rolling20": lc.rolling_summary(lc.rolling20(combined)),
                                          "note": "P1 followed by P2; descriptive only, no p-value, not used in the decision"}
    files["streaks.json"] = _json(streak_out)
    files["iid_benchmark.json"] = _json(iid_out)
    files["comparison.json"] = _json(comp)
    return files, pvals, {"streaks": streak_out, "comparison": comp}


def _config(run_id: str, integrity: dict, pvals: dict, decision: str, *, created_utc: str | None) -> dict:
    cfg = {
        "run_id": run_id,
        "experiment": EXPERIMENT_ID,
        "spec": {"path": SPEC_PATH, "commit": SPEC_COMMIT, "sha256_lf": lf_sha256(ROOT / SPEC_PATH)},
        "source": {"run": SOURCE_RUN, "pinned_sha256_lf": PINNED_SHA256},
        "git_commit": _git_out("rev-parse", "HEAD"),
        "n_sim": N_SIM, "seeds": SEEDS, "alpha": lc.ALPHA, "window": lc.WINDOW, "p_zero_text": lc.P_ZERO_TEXT,
        "loss_definition": "net_r < 0 (net_r == 0 is neither and breaks a streak)",
        "order": "source row order = exit order (exit_ts, entry_ts, symbol)",
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__},
        "contamination": list(CONTAMINATION),
        "integrity": integrity,
        "integrity_ok": lc.all_true(integrity),
        "p_values": pvals,
        "decision": decision,
    }
    if created_utc is not None:
        cfg["created_utc"] = created_utc
    return cfg


def _report_md(run_id: str, summary: dict, pvals: dict, decision: str) -> bytes:
    L = [f"# Loss Clustering Diagnostic v1 run `{run_id}`", "",
         f"Spec `{SPEC_PATH}` (commit `{SPEC_COMMIT}`). Machine summary; the interpreted report is "
         "`docs/loss-clustering-diagnostic-v1-report-<date>.md`.", "",
         f"**Frozen decision: `{decision}`**", "",
         "| Period | Statistic | Observed | IID median | IID 95% | Tail share | p <= 0.05 |", "|---|---|---|---|---|---|---|"]
    for p in PERIODS:
        for r in summary["comparison"][p]:
            ci = "—" if r["iid_q025"] is None else f"[{r['iid_q025']:.4g}, {r['iid_q975']:.4g}]"
            med = "—" if r["iid_median"] is None else f"{r['iid_median']:.4g}"
            flag = "—" if r["p_le_0_05"] is None else ("yes" if r["p_le_0_05"] else "no")
            L.append(f"| {p} | {r['statistic']}{' (primary)' if r['primary'] else ''} | {r['observed']} | {med} | {ci} "
                     f"| {r['tail_share_text']} | {flag} |")
    return ("\n".join(L) + "\n").encode("utf-8")


def _write(d: Path, files: dict[str, bytes]) -> None:
    d.mkdir(parents=True, exist_ok=False)
    for name, data in sorted(files.items()):
        (d / name).write_bytes(data)


def _guarded_analyze(seqs: dict):
    """analyze(); must be called inside no_network() (run() does). Records that socket creation really raised (I7)."""
    try:
        socket.socket()
        blocked = False
    except NetworkBlocked:
        blocked = True
    files, pvals, summary = analyze(seqs)
    summary["socket_creation_blocked"] = blocked
    return files, pvals, summary


def _one_pass(root: Path, run_id: str, pre_integrity: dict) -> tuple[dict, dict, dict, str]:
    """One independent pass: fresh read of the sources, guarded analysis, core config and core report bytes."""
    seqs, _, _ = load_inputs(root)
    files, pvals, summary = _guarded_analyze(seqs)
    decision = lc.decide(pvals, integrity_ok=lc.all_true(pre_integrity))
    files["config_core.json"] = _json(_config(run_id, pre_integrity, pvals, decision, created_utc=None))
    files["report_core.md"] = _report_md(run_id, summary, pvals, decision)
    return files, pvals, summary, decision


def run(out_dir: Path, *, run_id: str, root: Path = ROOT) -> dict:
    """The whole run (reads, integrity checks, both passes, writes) executes with socket creation blocked (I7)."""
    with no_network():
        return _run(out_dir, run_id=run_id, root=root)


def _run(out_dir: Path, *, run_id: str, root: Path) -> dict:
    root = Path(root)
    seqs, metrics, src_cfg = load_inputs(root)
    base = root / SOURCE_RUN
    pre = {                                                    # identical input to passes A and B
        "I1": verify_sources(root),
        "I2": frozen_unchanged(),
        "I3": {p: reconcile(seqs[p], metrics[p]) for p in PERIODS},
        "I4": {p: order_ok(seqs[p]) for p in PERIODS},
        "I5": periods_ok(seqs),
        "I6": {"universe_equals_frozen": universe_ok(src_cfg)},
        "I7": {"regime_verbatim": all(regime_verbatim(seqs[p], base / p / "NET" / "trades.csv") for p in PERIODS)},
    }
    files_a, pvals, summary, dec_a = _one_pass(root, run_id, pre)     # pass A
    files_b, _, summary_b, dec_b = _one_pass(root, run_id, pre)       # pass B (independent)
    run_dir = Path(out_dir) / run_id
    with tempfile.TemporaryDirectory() as tmp:
        replay_dir = Path(tmp) / run_id
        _write(run_dir, files_a)
        _write(replay_dir, files_b)
        names_a = sorted(f.name for f in run_dir.iterdir())
        names_b = sorted(f.name for f in replay_dir.iterdir())
        identical = names_a == names_b and all(filecmp.cmp(run_dir / n, replay_dir / n, shallow=False) for n in names_a)
    integrity = {
        **pre,
        "I7": {**pre["I7"], "socket_creation_blocked": summary["socket_creation_blocked"] is True},
        "I8": {"byte_identical": identical, "decision_equal": dec_a == dec_b,
               "socket_blocked_in_replay": summary_b["socket_creation_blocked"] is True},
    }
    integrity_ok = lc.all_true(integrity)
    decision = lc.decide(pvals, integrity_ok=integrity_ok)
    (run_dir / "config_core.json").unlink()
    (run_dir / "report_core.md").unlink()
    created = datetime.now(timezone.utc).isoformat()
    (run_dir / "config.json").write_bytes(_json(_config(run_id, integrity, pvals, decision, created_utc=created)))
    (run_dir / "report.md").write_bytes(_report_md(run_id, summary, pvals, decision))
    return {"run_dir": str(run_dir), "decision": decision, "integrity_ok": integrity_ok}


def main() -> None:
    ap = argparse.ArgumentParser(description="Loss Clustering Diagnostic v1 (frozen spec)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "loss_clustering_diagnostic"))
    ap.add_argument("--run-id", default=f"{EXPERIMENT_ID}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    args = ap.parse_args()
    out = run(Path(args.out), run_id=args.run_id)
    print(f"run_dir={out['run_dir']}")
    print(f"integrity_ok={out['integrity_ok']}")
    print(f"decision={out['decision']}")
    print(Path(out["run_dir"], "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
