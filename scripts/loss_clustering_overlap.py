"""scripts/loss_clustering_overlap.py: N2 local-dependence calendar-block null runner (loss-clustering-overlap-v1).

Spec docs/loss-clustering-overlap-v1-spec-2026-11-21.md (frozen at 7387af8). Offline: reads ONLY the pinned V1
breakout-retest baseline artifacts and the pinned loss-clustering v1 artifacts; no strategy re-run, no market data, no
credentials. The whole run executes with sockets blocked (I6) and is computed twice; the passes must be
byte-identical (I7). Reuses the v1 runner's helpers (loading, hashing, git checks, network block, JSON/CSV writers).

Interpretation guardrail (spec §3): N2 tests whether loss clustering extends beyond local, holding-period-scale
calendar dependence. It does not preserve the actual position-overlap graph; no label means "overlap explains the
clustering".

Usage:
    python scripts/loss_clustering_overlap.py [--out artifacts/loss_clustering_overlap] [--run-id ID]
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import filecmp
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import socket
import sys
import tempfile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.loss_clustering as lc  # noqa: E402
import backtest.loss_clustering_overlap as lco  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402

_v1_spec = importlib.util.spec_from_file_location("lcd", ROOT / "scripts" / "loss_clustering_diagnostic.py")
lcd = importlib.util.module_from_spec(_v1_spec)
_v1_spec.loader.exec_module(lcd)

EXPERIMENT_ID = lco.EXPERIMENT_ID
SPEC_PATH = "docs/loss-clustering-overlap-v1-spec-2026-11-21.md"
SPEC_COMMIT = "7387af800a5375dd2820511dfc362b59efa7ea58"
SPEC_SHA256_LF = "f32a92ea2a31ce21ed680126a9065a3c3b925dbc48596b8d67868acc4ff39804"
PERIODS = ("P1", "P2")
N_SIM = lco.N_SIM
V1_RUN = "artifacts/loss_clustering_diagnostic/loss-clustering-v1_20261120T212809Z"
V1_PINNED_SHA256 = {
    "config.json": "94f36ea24a47836fdab0ae5f3df55882511b01c995bd4c23de050763b0ee7738",
    "comparison.json": "50dc5e3fffc9845d6e24e18a36d6dbc39a832c63152c50a8765bccb33259d639",
    "iid_benchmark.json": "6d0349334631f892f704542311c78339274a5b0db339dc9cfde4c6edef9425fe",
    "streaks.json": "82c232fdc28e718cd3ae67cea989e77b444fb748bde06f5cabae3f982991c086",
    "sequence_P1.csv": "7888f8dbce3375f4623d7c06e2b33f78de52030f94988f0521c886f2ca51606e",
    "sequence_P2.csv": "bd6b3fdf2a0abf8c49b01571ba4f00f3cf6b76a30d3a8a9328edb6fccd5dda4b",
}
V1_PLAN_PATH = "docs/superpowers/plans/2026-11-21-loss-clustering-diagnostic-v1.md"
FROZEN_PATHS = (*lcd.FROZEN_PATHS, "backtest/loss_clustering.py", "scripts/loss_clustering_diagnostic.py",
                V1_PLAN_PATH, "artifacts/loss_clustering_diagnostic", SPEC_PATH)
UNTRACKED_GUARD = ("artifacts/breakout_retest_baseline", "artifacts/loss_clustering_diagnostic")
OBSERVED_V1 = {"P1": {"S1": 26, "S2": 7, "S3": 20}, "P2": {"S1": 9, "S2": 4, "S3": 15}}
STRUCTURE_PINNED = {
    "P1": {"n": 214, "overlapping_pairs": 964, "max_open_at_entry": 10, "components": 3,
           "median_hold_sessions": 17.0, "h_star": 17},
    "P2": {"n": 142, "overlapping_pairs": 529, "max_open_at_entry": 8, "components": 6,
           "median_hold_sessions": 18.5, "h_star": 19},
}
DATA_CUTOFF = date(2026, 6, 2)
NEAR_THRESHOLD = (0.0454, 0.0546)
GUARDRAIL = (
    "N2 tests whether loss clustering extends beyond local, holding-period-scale calendar dependence. It does not "
    "preserve the actual position-overlap graph, the common market-shock exposure of simultaneous positions, the "
    "duration-outcome relationship or the trade-selection mechanism. CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL "
    "means the observed clustering is consistent with the local-dependence null; it does not mean overlap was proven "
    "to cause the clustering. CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL means the clustering is not explained by the "
    "local-dependence null; it is not a causal explanation."
)
PREDICTIONS = (
    "Prediction 1: the N2 h* P1 S1 p-value is expected to be materially higher than the v1 iid result (<1/20,000), "
    "because the 2020 episode is roughly one holding-period-scale cluster.",
    "Prediction 2: P2 is expected to remain weak / non-significant.",
)
CONTAMINATION = (
    "v1 S1/S2/S3 values and iid p-values", "v1 decision WEAK_CLUSTERING_EVIDENCE",
    "the 2020 loss episode (P1 rows 100-125, 2020-02-24 -> 2020-03-23, about 20 sessions)", "monthly concentration",
    "concurrency statistics, overlapping pair counts and interval-graph component counts",
    "median holding periods, overall and by outcome", "skipped-trade reasons", "the loss <-> stop-exit relationship",
)


# ---------------------------------------------------------------- inputs and integrity helpers

def verify_spec(root: Path = ROOT) -> dict:
    p = Path(root) / SPEC_PATH
    return {"exists": p.is_file(), "sha256_lf": p.is_file() and lf_sha256(p) == SPEC_SHA256_LF}


def verify_inputs(root: Path = ROOT) -> dict:
    """I1: baseline sources (v1 pins) and v1 artifacts (pins above), LF sha256."""
    v1 = Path(root) / V1_RUN
    return {"baseline": lcd.verify_sources(root),
            "v1_artifacts": {rel: (v1 / rel).is_file() and lf_sha256(v1 / rel) == h
                             for rel, h in V1_PINNED_SHA256.items()}}


def frozen_unchanged() -> dict:
    """I2: no change since the spec commit on frozen paths; no untracked files (ignored included) under artifacts."""
    return {
        "git_diff_clean_since_spec": lcd._git_ok("diff", "--quiet", SPEC_COMMIT, "--", *FROZEN_PATHS),
        "no_untracked_artifacts": lcd._git_out("ls-files", "--others", "--", *UNTRACKED_GUARD) == "",
    }


def load_inputs(root: Path = ROOT) -> dict:
    seqs, metrics, src_cfg = lcd.load_inputs(root)
    periods = {}
    for p in PERIODS:
        raw = pd.read_csv(Path(root) / lcd.SOURCE_RUN / p / "NET" / "trades.csv")
        periods[p] = {"seq": seqs[p], "exit_k": raw["exit_k"].to_numpy(dtype=np.int64),
                      "hold_sessions": raw["hold_sessions"].to_numpy(dtype=np.int64)}
    return {"periods": periods, "metrics": metrics, "src_cfg": src_cfg,
            "h_star": {p: lco.h_star(periods[p]["hold_sessions"]) for p in PERIODS}}


def _seqs(inputs: dict) -> dict:
    return {p: inputs["periods"][p]["seq"] for p in PERIODS}


def universe_and_trades_ok(inputs: dict, root: Path = ROOT) -> dict:
    """I3: frozen 25-ticker universe; per-period (symbol, entry_ts) set equals the v1 sequence artifact."""
    out = {"universe_equals_frozen": lcd.universe_ok(inputs.get("src_cfg", {}))}
    for p in PERIODS:
        v1 = pd.read_csv(Path(root) / V1_RUN / f"sequence_{p}.csv")
        v1_keys = set(zip(v1["symbol"].astype(str), pd.to_datetime(v1["entry_ts"], utc=True)))
        seq = inputs["periods"][p]["seq"]
        out[f"{p}_trade_set_equals_v1"] = set(zip(seq["symbol"], seq["entry_ts"])) == v1_keys and len(seq) == len(v1)
    return out


def membership_ok(inputs: dict) -> dict:
    """I4: v1 period checks (entries inside windows, exit >= entry, no trade in both) and v1 exit order."""
    return {**lcd.periods_ok(_seqs(inputs)), **{f"{p}_exit_order": lcd.order_ok(inputs["periods"][p]["seq"])
                                               for p in PERIODS}}


def no_future_data(inputs: dict) -> dict:
    """I5: every exit (New York date) on or before 2026-06-02."""
    return {f"{p}_exit_le_cutoff": bool(
        (inputs["periods"][p]["seq"]["exit_ts"].dt.tz_convert(lc.NY).dt.date <= DATA_CUTOFF).all()) for p in PERIODS}


def observed_equal_v1(inputs: dict) -> dict:
    """I8 (observed part): S1-S3 recomputed with the v1 functions equal the v1 values."""
    out = {}
    for p in PERIODS:
        s = lc.streak_summary(inputs["periods"][p]["seq"]["loss"])
        out[p] = {k: s[k] == OBSERVED_V1[p][k] for k in lc.PRIMARY}
    return out


def v1_reproduced(inputs: dict, root: Path = ROOT) -> dict:
    """I8 (iid part): the v1 analysis recomputed with v1 code and seeds equals the v1 artifacts (LF-normalised)."""
    files, _, _ = lcd.analyze(_seqs(inputs))
    v1 = Path(root) / V1_RUN
    return {name: (v1 / name).is_file() and (v1 / name).read_bytes().replace(b"\r\n", b"\n") == data
            for name, data in sorted(files.items())}


def slot_hash(inputs: dict) -> str:
    """I9: sha256 of the fixed slot table (symbol, entry_ts, exit_ts, exit_k, hold_sessions) of both periods."""
    h = hashlib.sha256()
    for p in PERIODS:
        d = inputs["periods"][p]
        t = pd.DataFrame({"symbol": d["seq"]["symbol"].to_numpy(), "entry_ts": d["seq"]["entry_ts"].astype(str),
                          "exit_ts": d["seq"]["exit_ts"].astype(str), "exit_k": d["exit_k"],
                          "hold_sessions": d["hold_sessions"]})
        h.update(p.encode() + b"\n" + t.to_csv(index=False, lineterminator="\n").encode())
    return h.hexdigest()


def _period_structure(d: dict) -> dict:
    seq = d["seq"]
    return lco.overlap_structure(seq["entry_ts"].dt.tz_convert(None).to_numpy(),
                                 seq["exit_ts"].dt.tz_convert(None).to_numpy(), d["hold_sessions"])


def structure(inputs: dict) -> dict:
    return {p: _period_structure(inputs["periods"][p]) for p in PERIODS}


def structure_ok(inputs: dict) -> dict:
    """I10: recomputed structure and h* equal the pinned values; h* equals the frozen h*."""
    got = structure(inputs)
    return {p: {**{k: got[p][k] == v for k, v in STRUCTURE_PINNED[p].items()},
                "h_star_frozen": inputs["h_star"][p] == lco.H_STAR_FROZEN[p] == got[p]["h_star"]} for p in PERIODS}


def v1_pvalues(root: Path = ROOT) -> dict:
    cfg = json.loads((Path(root) / V1_RUN / "config.json").read_text(encoding="utf-8"))
    return {p: {s: cfg["p_values"][p][s] for s in lc.PRIMARY} for p in PERIODS}


# ---------------------------------------------------------------- analysis core

def _summ(st: dict) -> dict:
    return {s: (lc.summarize(st[s]) if st[s] is not None else None) for s in lc.PRIMARY}


def analyze(inputs: dict, v1p: dict, n_sim: int = N_SIM) -> dict:
    """N2 at h* and every grid h, plus the N0 reference, for each period. run() always passes N_SIM."""
    files: dict[str, bytes] = {}
    pv = {"h_star": dict(inputs["h_star"]), "n2_h_star": {}, "n2_grid": {}, "n0": {}, "v1_iid": v1p}
    summary, multiset, rows = {}, {}, []
    for p in PERIODS:
        d = inputs["periods"][p]
        net = d["seq"]["net_r"].to_numpy(dtype=float)
        hs = inputs["h_star"][p]
        obs = lc.streak_summary(net < 0)
        n2_p, n2_s, ms = {}, {}, {}
        for h in dict.fromkeys((hs, *lco.H_GRID)):
            sims = lco.n2_simulate(net, d["exit_k"], h, p, n_sim=n_sim)
            ms[f"N2_h{h}"] = lco.multiset_preserved(sims, net)
            n2_p[h] = lco.primary_pvalues(net, sims)
            n2_s[str(h)] = _summ(lco.sim_stats(sims))
        sims0 = lco.n0_simulate(net, p, n_sim=n_sim)
        ms["N0"] = lco.multiset_preserved(sims0, net)
        pv["n0"][p] = lco.primary_pvalues(net, sims0)
        pv["n2_h_star"][p] = n2_p[hs]
        pv["n2_grid"][p] = {str(h): n2_p[h] for h in lco.H_GRID}
        multiset[p] = ms
        summary[p] = {"observed": {s: obs[s] for s in lc.PRIMARY}, "N2": n2_s, "N0": _summ(lco.sim_stats(sims0))}
        files[f"overlap_structure_{p}.json"] = lcd._json(_period_structure(d))
        files[f"blocks_{p}_h{hs}.csv"] = lcd._csv(pd.DataFrame({
            "source_row": d["seq"]["source_row"].to_numpy(), "exit_k": d["exit_k"],
            "block_u0": lco.block_ids(d["exit_k"], hs, 0)}))
        for s in lc.PRIMARY:
            ph = pv["n2_h_star"][p][s]
            rows.append({"period": p, "statistic": s, "observed": obs[s], "v1_iid_p": v1p[p][s], "n0_p": pv["n0"][p][s],
                         "h_star": hs, "n2_h_star_p": ph, "n2_h_star_p_text": lc.format_p(ph),
                         "n2_h_star_near_threshold": ph is not None and NEAR_THRESHOLD[0] <= ph <= NEAR_THRESHOLD[1],
                         **{f"n2_h{h}_p": n2_p[h][s] for h in lco.H_GRID}})
    files["null_summary.json"] = lcd._json({"n_sim": n_sim, **summary})
    files["comparison.csv"] = lcd._csv(pd.DataFrame(rows))
    files["p_values.json"] = lcd._json(pv)
    return {"files": files, "pvalues": pv, "multiset_preserved": multiset, "summary": summary}


def decision(pv: dict, v1p: dict, *, integrity_ok) -> dict:
    """Frozen rule at h* (spec §8); grid labels only feed the descriptive qualifier."""
    label = lco.decide(pv["n2_h_star"], v1p, integrity_ok=integrity_ok)
    grid = {h: lco.decide({p: pv["n2_grid"][p][str(h)] for p in PERIODS}, v1p,
                          integrity_ok=integrity_ok) for h in lco.H_GRID}
    return {"label": label, "qualifier": lco.qualifier(label, grid), "grid_labels": {str(h): grid[h] for h in grid},
            "k": {p: lco.hits(pv["n2_h_star"][p]) for p in PERIODS}, "v": {p: lco.hits(v1p[p]) for p in PERIODS},
            "integrity_ok": integrity_ok is True}


def recompute_label(p_values_bytes: bytes, v1p: dict, *, integrity_ok) -> str:
    """I12: the label from the stored p_values.json bytes alone."""
    return decision(json.loads(p_values_bytes.decode("utf-8")), v1p, integrity_ok=integrity_ok)["label"]


# ---------------------------------------------------------------- config, report, run

def seeds() -> dict:
    return {p: {"n2": {str(h): {"phase": lco.phase_seed(p, h), "perm": lco.perm_seed(p, h)}
                       for h in (lco.H_STAR_FROZEN[p], *lco.H_GRID)},
                "n0": lco.slotperm_seed(p)} for p in PERIODS}


def _config(run_id: str, integrity: dict, dec: dict, *, created_utc: str | None) -> dict:
    cfg = {
        "run_id": run_id, "experiment": EXPERIMENT_ID,
        "null": "N2 local-dependence calendar-block permutation (primary); N0 slot permutation (reference)",
        "spec": {"path": SPEC_PATH, "commit": SPEC_COMMIT, "sha256_lf": SPEC_SHA256_LF},
        "source": {"baseline_run": lcd.SOURCE_RUN, "baseline_pinned_sha256_lf": lcd.PINNED_SHA256,
                   "v1_run": V1_RUN, "v1_pinned_sha256_lf": V1_PINNED_SHA256},
        "git_commit": lcd._git_out("rev-parse", "HEAD"),
        "code_sha256_lf": {rel: lf_sha256(ROOT / rel) for rel in
                           ("backtest/loss_clustering_overlap.py", "scripts/loss_clustering_overlap.py",
                            "backtest/loss_clustering.py", "scripts/loss_clustering_diagnostic.py")},
        "n_sim": N_SIM, "h_star": lco.H_STAR_FROZEN, "h_grid": list(lco.H_GRID), "seeds": seeds(),
        "rng": "numpy.random.Generator(PCG64(int.from_bytes(sha256(seed).digest()[:8], 'big')))",
        "draw_order": "per simulation: u = phase_rng.integers(0, h), then perm_rng.permutation(n_nonempty_blocks)",
        "alpha": lco.ALPHA, "p_zero_text": lc.P_ZERO_TEXT, "near_threshold": list(NEAR_THRESHOLD),
        "loss_definition": "net_r < 0 (net_r == 0 is neither and breaks a streak)",
        "order": "v1 sequence order = exit order (exit_ts, entry_ts, symbol)",
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__},
        "guardrail": GUARDRAIL, "predictions": list(PREDICTIONS), "contamination": list(CONTAMINATION),
        "integrity": integrity, "integrity_ok": lc.all_true(integrity),
        "label": dec["label"], "qualifier": dec["qualifier"],
    }
    if created_utc is not None:
        cfg["created_utc"] = created_utc
    return cfg


def _report_md(run_id: str, res: dict, dec: dict) -> bytes:
    pv = res["pvalues"]
    L = [f"# Local-dependence calendar-block null run `{run_id}`", "",
         f"Spec `{SPEC_PATH}` (commit `{SPEC_COMMIT[:7]}`). Machine summary; the interpreted report goes to `docs/`.", "",
         f"**Frozen decision: `{dec['label']}`** (qualifier `{dec['qualifier']}`, descriptive only)", "",
         f"Interpretation guardrail: {GUARDRAIL}", "",
         "| Period | Statistic | Observed | v1 iid p | N0 p | N2 h* | N2 h* p | p <= 0.05 |", "|---|---|---|---|---|---|---|---|"]
    for p in PERIODS:
        for s in lc.PRIMARY:
            ph = pv["n2_h_star"][p][s]
            L.append(f"| {p} | {s} | {res['summary'][p]['observed'][s]} | {lc.format_p(pv['v1_iid'][p][s])} "
                     f"| {lc.format_p(pv['n0'][p][s])} | {pv['h_star'][p]} | {lc.format_p(ph)} "
                     f"| {'yes' if ph is not None and ph <= lco.ALPHA else 'no'} |")
    L += ["", "Sensitivity grid (descriptive only, never changes the label):", "",
          "| Period | Statistic | " + " | ".join(f"h={h}" for h in lco.H_GRID) + " |",
          "|---|---|" + "---|" * len(lco.H_GRID)]
    for p in PERIODS:
        for s in lc.PRIMARY:
            L.append(f"| {p} | {s} | " + " | ".join(lc.format_p(pv["n2_grid"][p][str(h)][s]) for h in lco.H_GRID) + " |")
    L += ["", "Pre-specified predictions (evaluated in the written report): " + " ".join(PREDICTIONS)]
    return ("\n".join(L) + "\n").encode("utf-8")


def _guarded_analyze(inputs: dict, v1p: dict) -> dict:
    try:
        socket.socket()
        blocked = False
    except lcd.NetworkBlocked:
        blocked = True
    res = analyze(inputs, v1p, n_sim=N_SIM)
    res["socket_creation_blocked"] = blocked
    return res


def _one_pass(root: Path, run_id: str, pre: dict) -> dict:
    inputs = load_inputs(root)
    v1p = v1_pvalues(root)
    res = _guarded_analyze(inputs, v1p)
    dec = decision(res["pvalues"], v1p, integrity_ok=lc.all_true(pre))
    res["files"]["decision_core.json"] = lcd._json(dec)
    res["files"]["config_core.json"] = lcd._json(_config(run_id, pre, dec, created_utc=None))
    res["files"]["report_core.md"] = _report_md(run_id, res, dec)
    res["decision"] = dec
    return res


def run(out_dir: Path, *, run_id: str, root: Path = ROOT) -> dict:
    """The whole run (reads, integrity checks, both passes, writes) executes with socket creation blocked (I6)."""
    with lcd.no_network():
        return _run(out_dir, run_id=run_id, root=root)


def _run(out_dir: Path, *, run_id: str, root: Path) -> dict:
    root = Path(root)
    inputs = load_inputs(root)
    slot_start = slot_hash(inputs)
    pre = {
        "I1": {**verify_inputs(root), "spec": verify_spec(root)},
        "I2": frozen_unchanged(),
        "I3": universe_and_trades_ok(inputs, root),
        "I4": membership_ok(inputs),
        "I5": no_future_data(inputs),
        "I8": {"observed": observed_equal_v1(inputs), "v1_iid_reproduced": v1_reproduced(inputs, root)},
        "I10": structure_ok(inputs),
    }
    a = _one_pass(root, run_id, pre)
    b = _one_pass(root, run_id, pre)
    run_dir = Path(out_dir) / run_id
    with tempfile.TemporaryDirectory() as tmp:
        replay_dir = Path(tmp) / run_id
        lcd._write(run_dir, a["files"])
        lcd._write(replay_dir, b["files"])
        names_a = sorted(f.name for f in run_dir.iterdir())
        names_b = sorted(f.name for f in replay_dir.iterdir())
        identical = names_a == names_b and all(filecmp.cmp(run_dir / n, replay_dir / n, shallow=False) for n in names_a)
    integrity = {
        **pre,
        "I6": {"socket_blocked_pass_a": a["socket_creation_blocked"] is True,
               "socket_blocked_pass_b": b["socket_creation_blocked"] is True},
        "I7": {"byte_identical": identical, "decision_equal": a["decision"] == b["decision"]},
        "I9": {"slot_table_unchanged": slot_hash(load_inputs(root)) == slot_start},
        "I11": {"pass_a": a["multiset_preserved"], "pass_b": b["multiset_preserved"]},
    }
    v1p = v1_pvalues(root)
    dec = decision(a["pvalues"], v1p, integrity_ok=lc.all_true(integrity))
    integrity["I12"] = {"label_from_p_values_json":
                        recompute_label((run_dir / "p_values.json").read_bytes(), v1p,
                                        integrity_ok=lc.all_true(integrity)) == dec["label"]}
    integrity_ok = lc.all_true(integrity)
    dec = decision(a["pvalues"], v1p, integrity_ok=integrity_ok)
    for n in ("decision_core.json", "config_core.json", "report_core.md"):
        (run_dir / n).unlink()
    created = datetime.now(timezone.utc).isoformat()
    (run_dir / "decision.json").write_bytes(lcd._json(dec))
    (run_dir / "config.json").write_bytes(lcd._json(_config(run_id, integrity, dec, created_utc=created)))
    (run_dir / "report.md").write_bytes(_report_md(run_id, a, dec))
    return {"run_dir": str(run_dir), "label": dec["label"], "qualifier": dec["qualifier"], "integrity_ok": integrity_ok}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="N2 local-dependence calendar-block null (frozen spec, offline)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "loss_clustering_overlap"))
    ap.add_argument("--run-id", default=f"{EXPERIMENT_ID}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    return ap


def main() -> None:
    args = build_parser().parse_args()
    print(f"spec={SPEC_PATH}@{SPEC_COMMIT[:7]} n_sim={N_SIM} h_star={lco.H_STAR_FROZEN} grid={list(lco.H_GRID)}")
    print(f"seeds={json.dumps(seeds(), sort_keys=True)}")
    out = run(Path(args.out), run_id=args.run_id)
    print(f"run_dir={out['run_dir']}")
    print(f"integrity_ok={out['integrity_ok']}")
    print(f"label={out['label']} qualifier={out['qualifier']}")
    print(Path(out["run_dir"], "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
