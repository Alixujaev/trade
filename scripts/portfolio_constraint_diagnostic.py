"""scripts/portfolio_constraint_diagnostic.py: portfolio-constraint diagnostic `portfolio-constraint-v1`
(spec docs/portfolio-constraint-diagnostic-v1-spec-2026-11-22.md, frozen at 174f746).

Condition A is the unchanged baseline (`scripts/breakout_retest_baseline.run_segment`, re-run in-process and checked
byte-for-byte, LF-normalised, against the committed baseline artifacts). Condition C is the capacity-free
reference in R-space (backtest/portfolio_constraint.py). The whole run executes with sockets blocked and is computed
twice; the two passes must be byte-identical. Nothing after 2026-06-02 is loaded. This is a diagnostic, not an
optimization: no configuration is selected or recommended, and C has no dollar result.

Usage:
    python scripts/portfolio_constraint_diagnostic.py [--out artifacts/portfolio_constraint_diagnostic] [--run-id ID]
"""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.portfolio_constraint as pc  # noqa: E402
from backtest.baseline_data import BOUNDARY, PINS, load_segment, segment_symbol_data  # noqa: E402
from backtest.baseline_report import r_stats, sanitize  # noqa: E402
from backtest.portfolio import PortfolioConfig, build_candidates, build_timeline  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402
import config.settings as S  # noqa: E402
from config.day_universe import FROZEN_DAY_UNIVERSE  # noqa: E402
from strategy.breakout_retest import generate_breakout_retest_signals  # noqa: E402

_bspec = importlib.util.spec_from_file_location("breakout_retest_baseline", ROOT / "scripts" / "breakout_retest_baseline.py")
brb = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(brb)

EXPERIMENT_ID = pc.EXPERIMENT_ID
SPEC_PATH = "docs/portfolio-constraint-diagnostic-v1-spec-2026-11-22.md"
SPEC_COMMIT = "174f746a02b30d78769ae1cec2a99a75d4b3e620"
SPEC_SHA256_LF = "48eb64449958aca492714b7e16314dd1be60253296d7a29f3c85bb5a52beb0d0"
BASELINE_RUN_DIR = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
BASELINE_REL = "artifacts/breakout_retest_baseline"
BASELINE_PINNED_SHA256: dict[str, str] = {
    "config.json": "5919e81987182c7f540f6561341e1645d88550100d2842335780fd5555a65bc9",
    "report.md": "9ddf23e60491eaed757e356618dd2627d8ec6b8c8f1c6a956e26b410cd45d074",
    "P1/GROSS/equity.csv": "3580e73045f4f460b00a106b01486c609580355ba54081b5f6ea835b5674990e",
    "P1/GROSS/metrics.json": "38f187770bae60b1d877c4856327f53e659081cff05f6e4ee851ff6e8d3e2f18",
    "P1/GROSS/skipped.csv": "a4f8d46e30204531ae8b1e18a3349946beffaf693604165996151b386a840a71",
    "P1/GROSS/trades.csv": "d7f75a96267cfb0dad0485c0c45441fc3f04dbe8dffaed497623bf61dde88856",
    "P1/NET/equity.csv": "7893aa6b8ecfefbfc3e2a8c9306679b87d6abc491b73ed6764e0ba0926ce267a",
    "P1/NET/metrics.json": "c2f837255aff4990d3cae41ed8f03ab63a203e3e2d6e36549d948fd60f6abe61",
    "P1/NET/skipped.csv": "a4f8d46e30204531ae8b1e18a3349946beffaf693604165996151b386a840a71",
    "P1/NET/trades.csv": "c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2",
    "P2/GROSS/equity.csv": "5b5f10bca042d4240b458d6d11075697c0af2ee29173d2286be87e611babf65a",
    "P2/GROSS/metrics.json": "bf5f1c9dc239c80336310aff17df9dc674cd6016bae0cb145a5481622fe046fc",
    "P2/GROSS/skipped.csv": "f42820959423ba6ebde7642f1bb7ef651553b0e43650b8d60a52c33eb1987e9d",
    "P2/GROSS/trades.csv": "2104c56eaaba61b076429ab3eed0a6dd8624522120f673d0c233bb8772f63ebb",
    "P2/NET/equity.csv": "5b892ee32aeffb3d4b2edb7b2b186c6e07f92409b3223166ebd8e1e3acb06993",
    "P2/NET/metrics.json": "dcd74aeabf6075d1d7332f681c9062f2587a2b0b94432727a5c55cb74b35223e",
    "P2/NET/skipped.csv": "f42820959423ba6ebde7642f1bb7ef651553b0e43650b8d60a52c33eb1987e9d",
    "P2/NET/trades.csv": "3f53b87397b89b603e20abb4e0c08b1b99278708f27af9f269219f5fa1fd8b04",
}
FROZEN_FILES: tuple[str, ...] = brb.FROZEN_FILES + (
    "backtest/exits.py", "backtest/types.py", "backtest/window.py", "strategy/scoring.py",
    "backtest/baseline_data.py", "backtest/baseline_report.py", "scripts/breakout_retest_baseline.py",
    "config/day_universe.py",
)
COST = "NET"
OUTPUT_FILES = ("trades.csv", "equity.csv", "skipped.csv", "metrics.json")


# ---------------------------------------------------------------- network block (J8)

class NetworkBlocked(RuntimeError):
    pass


def _raise(*_a, **_k):
    raise NetworkBlocked("network disabled during the portfolio-constraint diagnostic (spec J8)")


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


def _socket_blocked() -> bool:
    try:
        socket.socket()
    except NetworkBlocked:
        return True
    return False


# ---------------------------------------------------------------- helpers

def _lf(path: Path) -> bytes:
    return Path(path).read_bytes().replace(b"\r\n", b"\n")


def _git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def _git_out(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def _write(d: Path, files: dict[str, bytes]) -> None:
    for name, data in sorted(files.items()):
        (d / name).write_bytes(data)


def serialized_outputs(a_out: dict) -> dict[str, dict[str, bytes]]:
    """Exactly what the baseline runner writes (brb._csv / brb._json), as bytes, per cost."""
    return {cost: {"trades.csv": pc.csv_bytes(r["trades"]), "equity.csv": pc.csv_bytes(r["sessions"]),
                   "skipped.csv": pc.csv_bytes(r["skipped"]),
                   "metrics.json": brb._json(r["metrics"]).encode("utf-8")}
            for cost, r in a_out.items()}


# ---------------------------------------------------------------- J1 / J2 (before any pass)

def verify_spec(root: Path = ROOT) -> bool:
    return lf_sha256(Path(root) / SPEC_PATH) == SPEC_SHA256_LF


def verify_baseline_artifacts(root: Path = ROOT) -> dict:
    base = Path(root) / BASELINE_REL / BASELINE_RUN_DIR.name
    present = sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file())
    return {"file_set_equal": present == sorted(BASELINE_PINNED_SHA256),
            "sha256_lf": {rel: lf_sha256(base / rel) == h for rel, h in BASELINE_PINNED_SHA256.items()}}


def frozen_checks(root: Path = ROOT) -> dict:
    base_cfg = json.loads((Path(root) / BASELINE_REL / BASELINE_RUN_DIR.name / "config.json").read_text(encoding="utf-8"))
    return {
        "baseline_frozen_hashes_equal":
            {p: lf_sha256(Path(root) / p) for p in brb.FROZEN_FILES} == base_cfg["frozen_files_sha256_lf"],
        "frozen_files_unchanged_since_spec": _git_ok("diff", "--quiet", SPEC_COMMIT, "--", *FROZEN_FILES),
        "frozen_files_clean": _git_out("status", "--porcelain", "--", *FROZEN_FILES) == "",
        "parameters_equal_baseline": {p: getattr(S, p) for p in brb.PARAMETERS} == base_cfg["parameters"],
        "universe_equal_baseline": list(FROZEN_DAY_UNIVERSE) == base_cfg["universe"],
        "baseline_artifacts_unchanged_since_spec": _git_ok("diff", "--quiet", SPEC_COMMIT, "--", BASELINE_REL),
        "no_untracked_baseline_artifacts": _git_out("ls-files", "--others", "--", BASELINE_REL) == "",
    }


def pre_checks(root: Path = ROOT) -> dict:
    return {"J1": {"spec_sha256_lf": verify_spec(root), "baseline_artifacts": verify_baseline_artifacts(root)},
            "J2": frozen_checks(root)}


# ---------------------------------------------------------------- per segment

def segment_inputs(seg: str, tickers: tuple[str, ...]):
    """A = the unchanged baseline runner; `symbols` rebuilt with the same calls it uses (J4 checks equality)."""
    a_out, provenance = brb.run_segment(seg, tickers)
    pin = PINS[seg]
    frames, _spy, _prov = load_segment(seg, tickers=tickers)
    symbols = [
        segment_symbol_data(t, frames[t], generate_breakout_retest_signals(frames[t]), entry_start=pin.entry_start)
        for t in sorted(frames)
    ]
    return a_out, provenance, symbols


def baseline_reproduced(seg: str, a_out: dict) -> dict[str, bool]:
    """J3: every re-run baseline file equals the committed artifact (LF-normalised bytes)."""
    ser = serialized_outputs(a_out)
    return {f"{cost}/{name}": ser[cost][name] == _lf(BASELINE_RUN_DIR / seg / cost / name)
            for cost in ser for name in OUTPUT_FILES}


def _committed_metrics(seg: str) -> dict:
    return json.loads(_lf(BASELINE_RUN_DIR / seg / COST / "metrics.json").decode("utf-8"))


def analyze_segment(seg: str, a_out: dict, provenance: dict, symbols) -> dict:
    pin = PINS[seg]
    commission, slippage = brb.COSTS[COST]
    cfg = PortfolioConfig(commission_pct=commission, slippage_pct=slippage)
    cands, degen = build_candidates(symbols, cfg=cfg)
    timeline = build_timeline(symbols)
    ts_to_k = {ts: k for k, ts in enumerate(timeline)}
    A = a_out[COST]
    checks: dict = {
        "J1": {"manifest_verified": provenance.get("manifest_sha256") == pin.manifest_sha256},
        "J3": baseline_reproduced(seg, a_out),
        "J4": pc.universe_ok(cands, degen, A["trades"], A["skipped"],
                             n_signals=int(sum(provenance["n_signals"].values()))),
    }
    if not pc.all_true(checks["J4"]):
        for j in ("J5", "J6", "J7"):
            checks[j] = {"not_evaluated_universe_mismatch": False}
        return {"checks": checks, "files": {}, "comparison": None, "disp": None}
    disp = pc.build_dispositions(cands, degen, A["trades"], A["skipped"], ts_to_k,
                                 commission=commission, slippage=slippage)
    n = len(timeline)
    committed = _committed_metrics(seg)
    ours_net_r = json.loads(json.dumps(sanitize(r_stats(A["trades"]["net_r"])), allow_nan=False))
    checks["J5"] = {
        "net_r_within_tolerance": pc.net_r_matches(disp, A["trades"]),
        "open_positions_equal_baseline":
            pc.open_positions(disp, "A", n).tolist() == A["sessions"]["open_positions"].tolist(),
        "net_r_stats_equal_baseline": ours_net_r == committed["net_r"],
    }
    checks["J6"] = {**pc.c_rule_ok(disp), "a_lock_consistent": pc.a_lock_consistent(disp),
                    "c_deterministic": pc.c_dispositions(cands) == pc.c_dispositions(cands)}
    checks["J7"] = pc.window_ok(disp, [c.exit_ts for c in cands], entry_start=pin.entry_start,
                                entry_end=pin.entry_end, boundary=BOUNDARY)
    exposure = pc.implied_exposure(disp, cands, n)
    conc = pd.DataFrame({"session": timeline,
                         "A_open_positions": pc.open_positions(disp, "A", n),
                         "C_open_positions": pc.open_positions(disp, "C", n),
                         "C_implied_gross_exposure_NON_TRADABLE": exposure})
    a_dollar = {"total_return_pct": committed["equity"]["total_return_pct"],
                "cagr_pct": committed["equity"]["cagr_pct"],
                "max_drawdown_pct": committed["equity"]["max_drawdown_pct"],
                "n_trades_risk_below_rule": committed["risk"]["n_trades_risk_below_rule"]}
    comp = pc.comparison_period(disp, seg, n_sessions=n, exposure=exposure, a_dollar=a_dollar)
    files = {f"dispositions_{seg}.csv": pc.csv_bytes(disp), f"concurrency_{seg}.csv": pc.csv_bytes(conc)}
    return {"checks": checks, "files": files, "comparison": comp, "disp": disp}


def _one_pass(tickers: tuple[str, ...]) -> dict:
    segs = {seg: analyze_segment(seg, *segment_inputs(seg, tickers)) for seg in pc.PERIODS}
    files: dict[str, bytes] = {}
    for s in segs.values():
        files.update(s["files"])
    comparison = {seg: s["comparison"] for seg, s in segs.items() if s["comparison"] is not None}
    files["comparison.json"] = pc.json_bytes(comparison)
    d1, d2 = segs["P1"]["disp"], segs["P2"]["disp"]
    disjoint = d1 is not None and d2 is not None and pc.keys_disjoint(d1, d2)
    return {"segs": segs, "files": files, "comparison": comparison, "periods_disjoint": disjoint,
            "socket_blocked": _socket_blocked()}


# ---------------------------------------------------------------- run

def run(out_dir: Path, *, run_id: str, root: Path = ROOT, tickers: tuple[str, ...] = FROZEN_DAY_UNIVERSE) -> dict:
    """The whole run (integrity checks, both passes, writes) executes with sockets blocked (J8)."""
    with no_network():
        return _run(out_dir, run_id=run_id, root=root, tickers=tuple(tickers))


def _run(out_dir: Path, *, run_id: str, root: Path, tickers: tuple[str, ...]) -> dict:
    pre = pre_checks(root)
    a = _one_pass(tickers)
    b = _one_pass(tickers)
    run_dir = Path(out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    _write(run_dir, a["files"])

    def per(j: str) -> dict:
        return {seg: a["segs"][seg]["checks"][j] for seg in pc.PERIODS}

    integrity: dict = {
        "J1": {**pre["J1"], "manifests": per("J1")},
        "J2": pre["J2"],
        "J3": per("J3"),
        "J4": per("J4"),
        "J5": per("J5"),
        "J6": per("J6"),
        "J7": {**per("J7"), "periods_disjoint": a["periods_disjoint"]},
        "J8": {"socket_blocked_pass_a": a["socket_blocked"], "socket_blocked_pass_b": b["socket_blocked"]},
    }
    pre_ok = pc.all_true(integrity)
    label_a = pc.decide(pc.decision_inputs(a["comparison"]), integrity_ok=pre_ok)
    label_b = pc.decide(pc.decision_inputs(b["comparison"]), integrity_ok=pre_ok)
    integrity["J9"] = {"byte_identical": a["files"] == b["files"], "label_equal": label_a == label_b}
    pre_ok = pc.all_true(integrity)
    expected = pc.decide(pc.decision_inputs(a["comparison"]), integrity_ok=pre_ok)
    integrity["J10"] = {"label_from_comparison_json":
                        pc.recompute_label((run_dir / "comparison.json").read_bytes(), integrity_ok=pre_ok)
                        == expected}
    integrity_ok = pc.all_true(integrity)
    inputs = pc.decision_inputs(a["comparison"])
    label = pc.decide(inputs, integrity_ok=integrity_ok)
    decision = {
        "experiment_id": EXPERIMENT_ID,
        "label": label,
        "integrity_ok": integrity_ok,
        "m_r": pc.M,
        "inputs_mean_net_r": inputs,
        "delta": {p: a["comparison"][p]["delta"] for p in a["comparison"]},
        "sign_flip": {p: a["comparison"][p]["sign_flip"] for p in a["comparison"]},
        "rule": "first match wins: INVALID_CONSTRAINT_DIAGNOSTIC (any J1-J10 not true, or zero executed trades) -> "
                "EDGE_SIGN_DEPENDS_ON_CONSTRAINTS (mean_A * mean_C < 0 in P1 or P2; zero never flips) -> "
                "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS (|delta| >= 0.10 R in P1 or P2) -> CONSTRAINTS_NOT_MATERIAL",
        "descriptive_only": "delta intervals, secondary metrics, GROSS and condition B never enter the decision",
    }
    config = {
        "experiment_id": EXPERIMENT_ID,
        "run_id": run_id,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "spec": {"path": SPEC_PATH, "commit": SPEC_COMMIT, "sha256_lf": SPEC_SHA256_LF},
        "git_commit": _git_out("rev-parse", "HEAD"),
        "frozen_files_sha256_lf": {p: lf_sha256(Path(root) / p) for p in FROZEN_FILES},
        "baseline_run": f"{BASELINE_REL}/{BASELINE_RUN_DIR.name}",
        "baseline_pinned_sha256_lf": BASELINE_PINNED_SHA256,
        "condition_A": "scripts.breakout_retest_baseline.run_segment (unchanged), NET, PortfolioConfig defaults",
        "condition_C": "build_candidates (same NET cfg) + per-symbol lock only; no max_concurrent, portfolio_risk_cap, "
                       "cash constraint, cash resizing or equity<=0; R-space only; no dollar metric",
        "parameters": {p: getattr(S, p) for p in brb.PARAMETERS},
        "universe": list(tickers),
        "cost": {COST: dict(zip(("commission_pct", "slippage_pct"), brb.COSTS[COST]))},
        "m_r": pc.M,
        "net_r_tolerance": pc.NET_R_TOL,
        "delta_interval": {"n_boot": pc.N_BOOT_DELTA, "seeds": {p: pc.delta_seed(p) for p in pc.PERIODS},
                           "decision_use": False},
        "integrity_ok": integrity_ok,
        "label": label,
    }
    (run_dir / "integrity.json").write_bytes(pc.json_bytes(integrity))
    (run_dir / "decision.json").write_bytes(pc.json_bytes(decision))
    (run_dir / "config.json").write_bytes(pc.json_bytes(config))
    return {"run_dir": str(run_dir), "label": label, "integrity_ok": integrity_ok}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Portfolio-constraint diagnostic v1 (frozen spec, offline)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "portfolio_constraint_diagnostic"))
    ap.add_argument("--run-id", default=f"{EXPERIMENT_ID}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    return ap


def main() -> None:
    args = build_parser().parse_args()
    print(f"spec={SPEC_PATH}@{SPEC_COMMIT[:7]} m={pc.M} cost={COST}")
    out = run(Path(args.out), run_id=args.run_id)
    print(f"run_dir={out['run_dir']}")
    print(f"integrity_ok={out['integrity_ok']}")
    print(f"label={out['label']}")


if __name__ == "__main__":
    main()
