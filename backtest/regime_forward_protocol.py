"""backtest/regime_forward_protocol.py: frozen forward regime-stratification protocol
`breakout-retest-regime-forward-v1` (definition + evaluation functions; never acquires or reads market data).

Hypothesis (frozen): the baseline's mean NET R is higher in the BULLISH SPY SMA50/200 regime than in NON_BULLISH.
Regime labels reuse `backtest.regime_dependence.trend_label` unchanged (sessions strictly before entry; SMA50/200;
fewer than 200 prior closes -> UNLABELED); NON_BULLISH = NEUTRAL or BEARISH. The strategy is NOT filtered by regime.

Window (frozen, outcome-independent): the 1008 XNYS sessions starting at the first session strictly after the freeze
date 2026-11-22, i.e. 2026-11-23 .. 2030-11-26. Length = pooled pre-existing NON_BULLISH trade frequency of the
baseline (P1+P2 regime counts, not outcomes) needed for 30 NON_BULLISH trades, rounded up to whole 252-session years.
Data are acquired once, after the last window session (not before 16:15 America/New_York), never in between.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess

import exchange_calendars
import numpy as np
import pandas as pd

import backtest.regime_dependence as rd
from backtest.baseline_report import bootstrap_mean_ci, sanitize
from backtest.v2.forward import lf_sha256
import config.settings as S
from config.day_universe import FROZEN_DAY_UNIVERSE
from thesis.canonical import canonical_bytes

ROOT = Path(__file__).resolve().parent.parent
_bspec = importlib.util.spec_from_file_location("breakout_retest_baseline", ROOT / "scripts" / "breakout_retest_baseline.py")
_brb = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(_brb)

EXPERIMENT_ID = "breakout-retest-regime-forward-v1"
PROTOCOL_VERSION = "1.0"
FREEZE_DATE = "2026-11-22"
FROZEN_FILES: tuple[str, ...] = _brb.FROZEN_FILES + (
    "backtest/baseline_data.py", "backtest/baseline_report.py", "scripts/breakout_retest_baseline.py",
    "backtest/regime_dependence.py", "backtest/concentration_robustness.py")
BASELINE_RUN_DIR = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
MIN_N = 30
N_BOOT = 10_000
DELTA_SEED = f"{EXPERIMENT_ID}:delta"
LOOKBACK_SESSIONS = 504
PRE_EXISTING = {"P1": {"non_bullish": 72, "sessions": 1762}, "P2": {"non_bullish": 13, "sessions": 856},
                "source": "artifacts/regime_dependence/regime-dependence-v1_20261122T120637Z (regime counts only)"}
SEALS = [
    {"id": "fwd_gate2", "ends": "2026-12-09", "ref": "artifacts/day26d/protocol-v2.2-amendment.md"},
    {"id": "forward_window_v2_1", "ends": "2027-01-07", "ref": "acquisition/v2/contract.py:111"},
    {"id": "day22_lockdown_252", "ends": "2027-10-08",
     "ref": "artifacts/day22/day22-protocol-owner-signoff-and-forward-oos-lockdown.md:132-150"},
]
LABELS = ("INTEGRITY_FAILURE", "INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE", "REGIME_DEPENDENCE_SUPPORTED",
          "REGIME_DEPENDENCE_NOT_SUPPORTED")
FROZEN_PROTOCOL_HASH = "dbd755e4e10dfec34e328682aef5daaf3882979082e2c0d9b51fbd89eb65fce0"  # artifacts/designs/breakout-retest-regime-forward-v1.json


class ProtocolError(ValueError):
    pass


class ExecutionBlocked(RuntimeError):
    pass


def json_bytes(obj) -> bytes:
    return (json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False, default=str) + "\n").encode("utf-8")


def protocol_hash(spec: dict) -> str:
    return hashlib.sha256(canonical_bytes({k: v for k, v in spec.items() if k != "protocol_hash"})).hexdigest()


def frozen_bytes(spec: dict) -> bytes:
    return canonical_bytes(spec)


def _canon(o):
    return json.loads(canonical_bytes(o))


def _calendar():
    return exchange_calendars.get_calendar("XNYS", start="2023-01-03", end="2031-12-31")


def window() -> dict:
    pooled = (PRE_EXISTING["P1"]["non_bullish"] + PRE_EXISTING["P2"]["non_bullish"]) / (
        PRE_EXISTING["P1"]["sessions"] + PRE_EXISTING["P2"]["sessions"])
    need = MIN_N / pooled
    n = 252 * math.ceil(need / 252)
    cal = _calendar()
    fut = cal.sessions_in_range(pd.Timestamp(FREEZE_DATE) + pd.Timedelta(days=1), "2031-12-31")
    past = cal.sessions_in_range("2023-01-03", FREEZE_DATE)
    return {"first_session": fut[0].date().isoformat(), "last_session": fut[n - 1].date().isoformat(),
            "n_sessions": n, "lookback_first_session": past[-LOOKBACK_SESSIONS].date().isoformat(),
            "lookback_sessions": LOOKBACK_SESSIONS,
            "calendar": f"XNYS (exchange_calendars {exchange_calendars.__version__})",
            "length_justification": {"pooled_non_bullish_rate": pooled, "sessions_for_min_n": need,
                                     "rule": "252 x ceil((30 / pooled pre-existing NON_BULLISH trade rate) / 252)",
                                     "source": PRE_EXISTING}}


def generate() -> dict:
    base_cfg = json.loads((BASELINE_RUN_DIR / "config.json").read_text(encoding="utf-8"))
    if {p: lf_sha256(ROOT / p) for p in _brb.FROZEN_FILES} != base_cfg["frozen_files_sha256_lf"]:
        raise ProtocolError("strategy/engine files differ from the pinned baseline run")
    params = _canon({p: getattr(S, p) for p in _brb.PARAMETERS})
    if params != _canon(base_cfg["parameters"]) or list(FROZEN_DAY_UNIVERSE) != base_cfg["universe"]:
        raise ProtocolError("parameters or universe differ from the pinned baseline run")
    definition = {
        "series": "SPY daily close from the forward snapshot (bars_all)",
        "asof": "sessions strictly before the trade's entry session; the entry/signal session close is excluded",
        "BULLISH": "last prior close > SMA200 and SMA50 > SMA200 (means of the last 50 / 200 prior closes)",
        "NON_BULLISH": "every labeled case that is not BULLISH (NEUTRAL or BEARISH in regime-dependence-v1)",
        "UNLABELED": "fewer than 200 prior closes or a NaN in the window -> integrity failure in this protocol",
        "implementation": "backtest.regime_dependence.trend_label",
    }
    spec = {
        "schema_version": "breakout-retest-regime-forward-protocol/1",
        "experiment_id": EXPERIMENT_ID, "protocol_version": PROTOCOL_VERSION, "freeze_date": FREEZE_DATE,
        "frozen_before_results": True,
        "hypothesis": "mean NET R(BULLISH) > mean NET R(NON_BULLISH) for the unchanged baseline; confirmatory test "
                      "of an exploratory P1 observation (regime-dependence-v1); no causal claim",
        "strategy": {
            "module": "strategy.breakout_retest", "function": "generate_breakout_retest_signals (defaults)",
            "execution": "scripts/breakout_retest_baseline.py path, NET (5+5 bps), PortfolioConfig defaults, "
                         "signal-close fill",
            "regime_filter_applied": False,
            "git_sha_last_change": subprocess.run(["git", "log", "-1", "--format=%H", "--", *_brb.FROZEN_FILES],
                                                  cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip(),
            "frozen_files_sha256_lf": {p: lf_sha256(ROOT / p) for p in FROZEN_FILES},
            "parameters": params, "parameter_hash": hashlib.sha256(canonical_bytes(params)).hexdigest(),
            "universe": list(FROZEN_DAY_UNIVERSE),
            "universe_hash": hashlib.sha256(canonical_bytes(list(FROZEN_DAY_UNIVERSE))).hexdigest(),
        },
        "regime": {"sma_fast": rd.SMA_FAST, "sma_slow": rd.SMA_SLOW, "groups": ["BULLISH", "NON_BULLISH"],
                   "definition": definition,
                   "definition_hash": hashlib.sha256(canonical_bytes(_canon(definition))).hexdigest(),
                   "implementation_sha256_lf": lf_sha256(ROOT / "backtest" / "regime_dependence.py")},
        "window": window(),
        "data": {"provider": "Alpaca market data v2 /v2/stocks/bars 1Day feed sip, bars_all (baseline convention)",
                 "snapshot": "one manifest-verified, write-once snapshot, lookback_first_session .. last_session, "
                             "25 tickers + SPY, acquired once after the window ends; manifest SHA-256 pinned in the "
                             "run config before any strategy call",
                 "entries": "signals whose entry session is a window session; open positions exit at the last "
                            "window close (end_of_data)",
                 "loader": "backtest.baseline_data.frame_from_snapshot_bars rules; missing data -> INTEGRITY_FAILURE"},
        "metrics": {
            "primary": {"name": "delta_mean_net_r_bullish_minus_non_bullish",
                        "definition": "mean net_r of closed NET trades labeled BULLISH minus that of NON_BULLISH"},
            "delta_ci": {"method": "percentile bootstrap, BULLISH and NON_BULLISH resampled independently; all "
                                   "BULLISH indices drawn first", "n_boot": N_BOOT, "seed": DELTA_SEED,
                         "role": "decision (lower bound)"},
            "per_regime": ["n", "mean (baseline bootstrap CI)", "median", "p25", "p75", "win_rate", "loss_rate",
                           "total"],
            "secondary_descriptive": ["year_x_regime", "cumulative mean and delta (computed once, at the end)",
                                      "regime_frequency"],
        },
        "decision": {
            "min_n_per_regime": MIN_N,
            "rules": ["INTEGRITY_FAILURE if any integrity check fails (lookahead, contamination, protocol or baseline "
                      "change, provenance, outcome leakage, any UNLABELED trade)",
                      "INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE if n(BULLISH) < 30 or n(NON_BULLISH) < 30",
                      "REGIME_DEPENDENCE_SUPPORTED if delta > 0 and delta CI lower bound > 0",
                      "REGIME_DEPENDENCE_NOT_SUPPORTED otherwise (delta CI lower bound <= 0)"],
        },
        "prohibited": ["SMA period changes", "EMA, volatility, RSI/MACD/ADX regimes", "regime threshold changes",
                       "best-regime selection", "regime filter on entries", "regime-specific stops, targets or "
                       "sizing", "interim acquisition or inspection", "changes to n >= 30 or the decision rule",
                       "window changes after freeze"],
        "limitations": ["survivorship / hindsight universe", "NON_BULLISH sample may stay below 30 (pre-registered "
                        "expectation 15-41 trades)", "daily bars", "regime and calendar time overlap",
                        "descriptive CI, two independent samples", "no causal identification"],
    }
    spec = _canon(spec)
    spec["protocol_hash"] = protocol_hash(spec)
    return spec


def write_frozen(path) -> dict:
    spec = generate()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "xb") as f:
        f.write(frozen_bytes(spec))
    return spec


def verify_frozen(path, expected_hash: str) -> dict:
    raw = Path(path).read_bytes()
    spec = json.loads(raw.decode("utf-8"))
    if canonical_bytes(spec) != raw:
        raise ProtocolError("protocol file is not in canonical form")
    h = protocol_hash(spec)
    if spec.get("protocol_hash") != h or h != expected_hash:
        raise ProtocolError(f"protocol hash mismatch: content {h}, embedded {spec.get('protocol_hash')}, "
                            f"pinned {expected_hash}")
    return spec


def governance_record(spec: dict) -> dict:
    earliest = f"{spec['window']['last_session']}T16:15:00 America/New_York"
    blocked = [s for s in SEALS if s["ends"] >= spec["window"]["last_session"]]
    return {"experiment_id": spec["experiment_id"], "protocol_hash": spec["protocol_hash"],
            "status": "BLOCKED_PENDING_GOVERNANCE" if blocked else "FROZEN_PENDING_FORWARD_DATA",
            "earliest_acquisition": earliest, "seals_checked": SEALS,
            "note": "acquisition happens once, after the window; every documented seal ends before that time. "
                    "No interim acquisition or inspection is allowed. Execution re-checks this record."}


def assert_executable(spec: dict, *, now: datetime, pinned_hash: str | None = None, root: Path = ROOT) -> bool:
    pinned = FROZEN_PROTOCOL_HASH if pinned_hash is None else pinned_hash
    if spec.get("protocol_hash") != protocol_hash(spec) or spec["protocol_hash"] != pinned:
        raise ExecutionBlocked("protocol hash does not match the pinned frozen protocol")
    end = pd.Timestamp(f"{spec['window']['last_session']} 16:15", tz="America/New_York")
    if pd.Timestamp(now) < end:
        raise ExecutionBlocked(f"before the earliest acquisition time {end}")
    if any(pd.Timestamp(s["ends"], tz="America/New_York") >= end for s in SEALS):
        raise ExecutionBlocked("a documented seal is still active")
    current = {f: lf_sha256(Path(root) / f) for f in spec["strategy"]["frozen_files_sha256_lf"]}
    if current != spec["strategy"]["frozen_files_sha256_lf"]:
        raise ExecutionBlocked("a frozen file differs from the protocol")
    return True


# ---------------------------------------------------------------- evaluation (used only at execution)

def group(trend_regime: str) -> str:
    return {"BULLISH": "BULLISH", "NEUTRAL": "NON_BULLISH", "BEARISH": "NON_BULLISH"}.get(trend_regime, "UNLABELED")


def delta_ci(bull, non, *, n_boot: int = N_BOOT) -> tuple[float | None, float | None]:
    a, b = np.asarray(bull, dtype=float), np.asarray(non, dtype=float)
    if not len(a) or not len(b):
        return (None, None)
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(DELTA_SEED.encode()).digest()[:8], "big"))
    ia = rng.integers(0, len(a), size=(n_boot, len(a)))
    ib = rng.integers(0, len(b), size=(n_boot, len(b)))
    d = a[ia].mean(axis=1) - b[ib].mean(axis=1)
    return (float(np.quantile(d, 0.025)), float(np.quantile(d, 0.975)))


def _stats(x) -> dict:
    x = np.asarray(x, dtype=float)
    n = len(x)
    lo, hi = bootstrap_mean_ci(x)
    q = (lambda p: float(np.quantile(x, p)) if n else None)  # noqa: E731
    return {"n": n, "mean": float(x.mean()) if n else None, "median": q(0.5), "p25": q(0.25), "p75": q(0.75),
            "win_rate": float((x > 0).mean()) if n else None, "loss_rate": float((x < 0).mean()) if n else None,
            "total": float(x.sum()), "ci_lo": lo, "ci_hi": hi}


def evaluate(trades: pd.DataFrame, spy_close: pd.Series, *, n_boot: int = N_BOOT) -> dict:
    lab = rd.label_trades(trades, spy_close)
    lab["group"] = [group(r) for r in lab["trend_regime"]]
    g = {k: _stats(lab.loc[lab.group == k, "net_r"]) for k in ("BULLISH", "NON_BULLISH")}
    bull, non = lab.loc[lab.group == "BULLISH", "net_r"], lab.loc[lab.group == "NON_BULLISH", "net_r"]
    delta = None if g["BULLISH"]["mean"] is None or g["NON_BULLISH"]["mean"] is None else \
        g["BULLISH"]["mean"] - g["NON_BULLISH"]["mean"]
    lo, hi = delta_ci(bull, non, n_boot=n_boot)
    years = lab["entry_ts"].dt.year.astype(str)
    cum = []
    for i in range(1, len(lab) + 1):
        part = lab.iloc[:i]
        b, nb = part.loc[part.group == "BULLISH", "net_r"], part.loc[part.group == "NON_BULLISH", "net_r"]
        cum.append({"trade": i, "mean": float(part.net_r.mean()),
                    "delta": float(b.mean() - nb.mean()) if len(b) and len(nb) else None})
    n_unl = int((lab.group == "UNLABELED").sum())
    return {"groups": g, "delta": delta, "delta_ci_lo": lo, "delta_ci_hi": hi, "n_unlabeled": n_unl,
            "integrity": {"no_unlabeled_trades": n_unl == 0, "labels_reconcile": len(lab) == len(trades)},
            "regime_frequency": {k: g[k]["n"] / len(lab) if len(lab) else None for k in g},
            "year_x_regime": {y: {k: {"n": int(((years == y) & (lab.group == k)).sum()),
                                      "mean": (float(lab.loc[(years == y) & (lab.group == k), "net_r"].mean())
                                               if ((years == y) & (lab.group == k)).any() else None)}
                                  for k in ("BULLISH", "NON_BULLISH")} for y in sorted(years.unique())},
            "cumulative": cum}


def decide(*, n_bullish: int, n_non_bullish: int, delta, delta_ci_lo, integrity_ok: bool) -> str:
    if integrity_ok is not True:
        return "INTEGRITY_FAILURE"
    if n_bullish < MIN_N or n_non_bullish < MIN_N:
        return "INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE"
    if delta is not None and delta > 0 and delta_ci_lo is not None and delta_ci_lo > 0:
        return "REGIME_DEPENDENCE_SUPPORTED"
    return "REGIME_DEPENDENCE_NOT_SUPPORTED"


def write_result(path, result: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "xb") as f:
        f.write(json_bytes(result))
