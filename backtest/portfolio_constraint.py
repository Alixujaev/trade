"""backtest/portfolio_constraint.py: portfolio-constraint diagnostic `portfolio-constraint-v1` (pure functions).

Spec: docs/portfolio-constraint-diagnostic-v1-spec-2026-11-22.md (frozen at 174f746).

Condition A is the existing baseline (its trades/skips come from the unchanged baseline runner). Condition C is the
capacity-free reference: the same precomputed candidates (`backtest.portfolio.build_candidates`), the same
per-symbol lock, and NO cross-symbol capacity constraint (max_concurrent, portfolio_risk_cap, cash constraint,
cash-driven resizing, equity<=0). C is evaluated in R-space only: one unit of planned risk per trade, the
share-independent NET R formula, no shares, no capital, no compounding, no leverage. No dollar metric is ever
computed for C.

This module never changes the strategy, the portfolio simulator or any parameter, and selects nothing.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date

import numpy as np
import pandas as pd

from backtest.baseline_report import _f, r_stats, sanitize

EXPERIMENT_ID = "portfolio-constraint-v1"
M = 0.10                     # frozen materiality threshold in R (spec §11)
NET_R_TOL = 1e-9             # frozen J5 absolute tolerance
N_BOOT_DELTA = 10_000        # descriptive Δ interval resamples (spec §9)
RISK_RULE = 0.01             # existing baseline 1 % risk rule
RISK_RULE_TOL = 1e-9         # existing `n_trades_risk_below_rule` tolerance
NOTIONAL_CAPITAL = 100_000.0  # C implied exposure only (NON-TRADABLE, descriptive)

LABELS = ("INVALID_CONSTRAINT_DIAGNOSTIC", "EDGE_SIGN_DEPENDS_ON_CONSTRAINTS",
          "CONSTRAINTS_MATERIALLY_SHIFT_RESULTS", "CONSTRAINTS_NOT_MATERIAL")
A_DISPOSITIONS = ("executed", "symbol_already_open", "max_concurrent", "portfolio_risk_cap",
                  "insufficient_capital", "equity<=0", "degenerate_setup")
C_DISPOSITIONS = ("executed", "symbol_lock", "degenerate_setup")
CAPACITY_REASONS = ("max_concurrent", "portfolio_risk_cap", "insufficient_capital", "equity<=0")
PERIODS = ("P1", "P2")
DISPOSITION_COLUMNS = [
    "symbol", "entry_ts", "A_disposition", "C_disposition", "A_capacity_skip", "A_size_reduced",
    "entry_index_pos", "exit_index_pos", "entry_k", "exit_k", "exit_reason", "r", "net_r",
]
EXPOSURE_NOTE = ("NON-TRADABLE / DESCRIPTIVE: each open C trade counted at a fixed notional of "
                 "(0.01 x 100,000 / (entry - stop)) x entry / 100,000, priced at entry, sessions entry_k..exit_k-1, "
                 "no mark-to-market, no compounding")
DELTA_NOTE = ("DESCRIPTIVE ONLY, never part of the decision: A and C are not paired samples (their executed sets "
              "overlap and depend on each other through the cascade), so this independent-resample interval is "
              "not a test of delta = 0")


# ---------------------------------------------------------------- serialisation

def json_bytes(obj) -> bytes:
    return (json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False, default=str) + "\n").encode("utf-8")


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def all_true(obj) -> bool:
    """True only if every leaf is literally `True` (None, 1 or an empty container fail)."""
    if isinstance(obj, dict):
        return len(obj) > 0 and all(all_true(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return len(obj) > 0 and all(all_true(v) for v in obj)
    return obj is True


# ---------------------------------------------------------------- R

def net_r(entry: float, stop: float, exit_price: float, *, commission: float, slippage: float) -> float:
    """Share-independent NET R: pnl / (shares x (entry - stop)) with the portfolio's proportional cost formula."""
    eff_in = entry * (1.0 + slippage)
    eff_out = exit_price * (1.0 - slippage)
    return ((eff_out - eff_in) - commission * (eff_in + eff_out)) / (entry - stop)


def gross_r(entry: float, stop: float, exit_price: float) -> float:
    return (exit_price - entry) / (entry - stop)


# ---------------------------------------------------------------- C rule

def c_dispositions(candidates) -> dict[tuple, str]:
    """Spec §5: per symbol, in candidate order, accept iff no earlier accepted C candidate of the same symbol has
    exit_index_pos >= entry_index_pos (blocks the exit session too); otherwise `symbol_lock`. Symbols never
    interact."""
    last_exit: dict[str, int] = {}
    out: dict[tuple, str] = {}
    for c in candidates:
        prev = last_exit.get(c.symbol)
        if prev is not None and prev >= c.entry_index_pos:
            out[(c.symbol, c.entry_ts)] = "symbol_lock"
        else:
            out[(c.symbol, c.entry_ts)] = "executed"
            last_exit[c.symbol] = c.exit_index_pos
    return out


# ---------------------------------------------------------------- mapping

def _keys(frame: pd.DataFrame) -> list[tuple]:
    return list(zip(frame["symbol"], frame["entry_ts"]))


def universe_ok(candidates, degenerate, a_trades: pd.DataFrame, a_skipped: pd.DataFrame, *, n_signals: int) -> dict:
    """J4: candidates + degenerate keys == A trades U A skipped keys, unique, count == generated signals."""
    left = [(c.symbol, c.entry_ts) for c in candidates] + [(d.symbol, d.entry_ts) for d in degenerate]
    right = _keys(a_trades) + _keys(a_skipped)
    return {
        "keys_equal": set(left) == set(right),
        "unique": len(left) == len(set(left)) and len(right) == len(set(right)),
        "count_equals_n_signals": len(left) == len(set(left)) == n_signals,
    }


def build_dispositions(candidates, degenerate, a_trades: pd.DataFrame, a_skipped: pd.DataFrame,
                       ts_to_k: dict, *, commission: float, slippage: float) -> pd.DataFrame:
    """Spec §8: one row per generated signal, sorted by (entry_ts, symbol)."""
    a: dict[tuple, str] = {}
    for k in _keys(a_trades):
        if k in a:
            raise ValueError(f"duplicate A trade key {k}")
        a[k] = "executed"
    for k, reason in zip(_keys(a_skipped), a_skipped["reason"]):
        if k in a:
            raise ValueError(f"key {k} is both executed/skipped or skipped twice in A")
        a[k] = reason
    size_reduced = {}
    if len(a_trades):
        size_reduced = dict(zip(_keys(a_trades),
                                (a_trades["risk_pct_at_entry"] < RISK_RULE - RISK_RULE_TOL).tolist()))
    cdisp = c_dispositions(candidates)
    rows = []
    for c in candidates:
        key = (c.symbol, c.entry_ts)
        if key not in a:
            raise ValueError(f"candidate {key} has no A disposition")
        rows.append({
            "symbol": c.symbol, "entry_ts": c.entry_ts, "A_disposition": a[key], "C_disposition": cdisp[key],
            "A_capacity_skip": a[key] in CAPACITY_REASONS,
            "A_size_reduced": bool(size_reduced[key]) if a[key] == "executed" else None,
            "entry_index_pos": c.entry_index_pos, "exit_index_pos": c.exit_index_pos,
            "entry_k": ts_to_k[c.entry_ts], "exit_k": ts_to_k[c.exit_ts], "exit_reason": c.exit_reason,
            "r": gross_r(c.entry_price, c.stop_price, c.exit_price),
            "net_r": net_r(c.entry_price, c.stop_price, c.exit_price, commission=commission, slippage=slippage),
        })
    for d in degenerate:
        key = (d.symbol, d.entry_ts)
        if key not in a:
            raise ValueError(f"degenerate signal {key} has no A disposition")
        rows.append({
            "symbol": d.symbol, "entry_ts": d.entry_ts, "A_disposition": a[key], "C_disposition": "degenerate_setup",
            "A_capacity_skip": a[key] in CAPACITY_REASONS, "A_size_reduced": None,
            "entry_index_pos": np.nan, "exit_index_pos": np.nan, "entry_k": np.nan, "exit_k": np.nan,
            "exit_reason": None, "r": np.nan, "net_r": np.nan,
        })
    if len(rows) != len(a):
        raise ValueError("A dispositions contain keys that are not generated signals")
    df = pd.DataFrame(rows, columns=DISPOSITION_COLUMNS)
    df["A_size_reduced"] = pd.Series([r["A_size_reduced"] for r in rows], dtype=object)
    df = df.sort_values(["entry_ts", "symbol"], kind="mergesort").reset_index(drop=True)
    df["A_size_reduced"] = df["A_size_reduced"].astype(object)
    return df


def net_r_matches(disp: pd.DataFrame, a_trades: pd.DataFrame, *, tol: float = NET_R_TOL) -> bool:
    """J5: every A-executed trade's candidate-level net R equals the baseline net_r within `tol` (absolute)."""
    ex = disp[disp["A_disposition"] == "executed"]
    cand = dict(zip(_keys(ex), ex["net_r"]))
    base = dict(zip(_keys(a_trades), a_trades["net_r"]))
    if set(cand) != set(base):
        return False
    return all(abs(float(cand[k]) - float(base[k])) <= tol for k in base)


def _overlapped(rows: pd.DataFrame, executed: pd.DataFrame) -> list[bool]:
    """Per row: is it inside an earlier executed same-symbol trade (entry < row.entry <= exit)?"""
    out = []
    for r in rows.itertuples(index=False):
        ex = executed[executed["symbol"] == r.symbol]
        out.append(bool(((ex["entry_index_pos"] < r.entry_index_pos)
                         & (r.entry_index_pos <= ex["exit_index_pos"])).any()))
    return out


def _no_overlap(executed: pd.DataFrame) -> bool:
    for _, g in executed.groupby("symbol"):
        g = g.sort_values("entry_index_pos")
        if (g["entry_index_pos"].to_numpy()[1:] <= g["exit_index_pos"].to_numpy()[:-1]).any():
            return False
    return True


def c_rule_ok(disp: pd.DataFrame) -> dict:
    """J6 (C): lock respected, every non-locked candidate executed, only frozen dispositions."""
    nondeg = disp[disp["C_disposition"] != "degenerate_setup"]
    ex = nondeg[nondeg["C_disposition"] == "executed"]
    other = nondeg[nondeg["C_disposition"] != "executed"]
    degenerate_rows = disp["C_disposition"] == "degenerate_setup"
    return {
        "lock_respected": _no_overlap(ex),
        "unlocked_all_executed": all(_overlapped(other, ex)),
        "dispositions_valid": bool(disp["C_disposition"].isin(C_DISPOSITIONS).all()
                                   and disp["A_disposition"].isin(A_DISPOSITIONS).all()
                                   and (degenerate_rows == disp["entry_index_pos"].isna()).all()),
    }


def a_lock_consistent(disp: pd.DataFrame) -> bool:
    """J6 (A): A's executed trades never overlap within a symbol; every `symbol_already_open` row is inside an
    earlier A-executed same-symbol trade; no other gated row (after the equity<=0 gate) is."""
    nondeg = disp[disp["entry_index_pos"].notna()]
    ex = nondeg[nondeg["A_disposition"] == "executed"]
    if not _no_overlap(ex):
        return False
    sao = nondeg[nondeg["A_disposition"] == "symbol_already_open"]
    if not all(_overlapped(sao, ex)):
        return False
    rest = nondeg[~nondeg["A_disposition"].isin(("executed", "symbol_already_open", "equity<=0"))]
    return not any(_overlapped(rest, ex))


# ---------------------------------------------------------------- concurrency / exposure / windows

def open_positions(disp: pd.DataFrame, cond: str, n_sessions: int) -> np.ndarray:
    """Session open positions: a trade is open on entry_k..exit_k inclusive (baseline session_frame rule)."""
    out = np.zeros(n_sessions, dtype=int)
    ex = disp[disp[f"{cond}_disposition"] == "executed"]
    for ek, xk in zip(ex["entry_k"].astype(int), ex["exit_k"].astype(int)):
        out[ek: xk + 1] += 1
    return out


def implied_exposure(disp: pd.DataFrame, candidates, n_sessions: int) -> np.ndarray:
    """C implied gross exposure as a multiple of 100,000 — NON-TRADABLE / DESCRIPTIVE (spec §9)."""
    ex = disp[disp["C_disposition"] == "executed"]
    span = dict(zip(_keys(ex), zip(ex["entry_k"].astype(int), ex["exit_k"].astype(int))))
    out = np.zeros(n_sessions)
    for c in candidates:
        key = (c.symbol, c.entry_ts)
        if key in span:
            ek, xk = span[key]
            notional = (RISK_RULE * NOTIONAL_CAPITAL / (c.entry_price - c.stop_price)) * c.entry_price
            out[ek: xk] += notional / NOTIONAL_CAPITAL
    return out


def window_ok(disp: pd.DataFrame, exit_ts, *, entry_start: date, entry_end: date, boundary: date) -> dict:
    """J7: every entry inside the period window; no exit after the data boundary."""
    entries = [pd.Timestamp(t).date() for t in disp["entry_ts"]]
    exits = [pd.Timestamp(t).date() for t in exit_ts]
    return {
        "entries_inside_window": len(entries) > 0 and all(entry_start <= d <= entry_end <= boundary
                                                          for d in entries),
        "exits_not_after_boundary": all(d <= boundary for d in exits),
    }


def keys_disjoint(d1: pd.DataFrame, d2: pd.DataFrame) -> bool:
    return not (set(_keys(d1)) & set(_keys(d2)))


# ---------------------------------------------------------------- statistics

def condition_stats(x: pd.Series) -> dict:
    """Existing `baseline_report.r_stats` (default seed, N_BOOT) plus the NET win rate. R-space only."""
    x = pd.Series(x, dtype=float)
    s = r_stats(x)
    s["net_win_rate"] = _f(float((x > 0).sum()) / len(x)) if len(x) else None
    return s


def delta_seed(period: str) -> str:
    return f"{EXPERIMENT_ID}:{period}:delta"


def delta_interval(a, c, period: str, *, n_boot: int = N_BOOT_DELTA) -> tuple[float | None, float | None]:
    """Descriptive 95 % percentile interval of mean(C) - mean(A) from independent resamples (spec §9).
    PCG64 seeded from sha256(delta_seed)[:8] big-endian; all A indices drawn first, then all C indices."""
    a = np.asarray(a, dtype=float)
    c = np.asarray(c, dtype=float)
    if len(a) == 0 or len(c) == 0:
        return (None, None)
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(delta_seed(period).encode()).digest()[:8], "big"))
    ia = rng.integers(0, len(a), size=(n_boot, len(a)))
    ic = rng.integers(0, len(c), size=(n_boot, len(c)))
    d = c[ic].mean(axis=1) - a[ia].mean(axis=1)
    return (float(np.quantile(d, 0.025)), float(np.quantile(d, 0.975)))


def cross_tab(disp: pd.DataFrame) -> dict:
    return {a: {c: int(((disp["A_disposition"] == a) & (disp["C_disposition"] == c)).sum()) for c in C_DISPOSITIONS}
            for a in A_DISPOSITIONS}


def _grp(x: pd.Series) -> dict:
    x = pd.Series(x, dtype=float)
    return {"n": int(len(x)), "mean_net_r": _f(x.mean()) if len(x) else None,
            "median_net_r": _f(x.median()) if len(x) else None}


def group_stats(disp: pd.DataFrame) -> dict:
    a_ex = disp["A_disposition"] == "executed"
    c_ex = disp["C_disposition"] == "executed"
    cap = disp["A_capacity_skip"].astype(bool)
    a_lock = disp["A_disposition"] == "symbol_already_open"
    c_lock = disp["C_disposition"] == "symbol_lock"
    return {
        "executed_both": _grp(disp.loc[a_ex & c_ex, "net_r"]),
        "executed_A_only": _grp(disp.loc[a_ex & ~c_ex, "net_r"]),
        "executed_C_only": _grp(disp.loc[~a_ex & c_ex, "net_r"]),
        "capacity_skip_C_executed": _grp(disp.loc[cap & c_ex, "net_r"]),
        "capacity_skip_C_symbol_lock": _grp(disp.loc[cap & c_lock, "net_r"]),
        "capacity_skipped_candidates": _grp(disp.loc[cap, "net_r"]),
        "symbol_lock_A": int(a_lock.sum()),
        "symbol_lock_C": int(c_lock.sum()),
        "symbol_lock_both": int((a_lock & c_lock).sum()),
        "degenerate": int((disp["C_disposition"] == "degenerate_setup").sum()),
    }


def _skips(disp: pd.DataFrame, cond: str) -> dict:
    col = disp[f"{cond}_disposition"]
    return {k: int(v) for k, v in sorted(col[col != "executed"].value_counts().items())}


def sign_flip(mean_a: float, mean_c: float) -> bool:
    return bool(mean_a * mean_c < 0)


def comparison_period(disp: pd.DataFrame, period: str, *, n_sessions: int, exposure: np.ndarray,
                      a_dollar: dict, n_boot: int = N_BOOT_DELTA) -> dict:
    a = disp.loc[disp["A_disposition"] == "executed", "net_r"].astype(float)
    c = disp.loc[disp["C_disposition"] == "executed", "net_r"].astype(float)
    n_deg = int((disp["C_disposition"] == "degenerate_setup").sum())
    open_a = open_positions(disp, "A", n_sessions)
    open_c = open_positions(disp, "C", n_sessions)
    sa, sc = condition_stats(a), condition_stats(c)
    common = {"n_signals": int(len(disp)), "n_degenerate": n_deg}
    out_a = {**sa, **common, "n_executed": int(len(a)), "skipped_by_reason": _skips(disp, "A"),
             "max_open_positions": int(open_a.max()) if n_sessions else 0,
             "mean_open_positions": _f(open_a.mean()) if n_sessions else None,
             "n_size_reduced": int((disp["A_size_reduced"] == True).sum()),  # noqa: E712
             "dollar_metrics_from_baseline": dict(a_dollar)}
    out_c = {**sc, **common, "n_executed": int(len(c)), "skipped_by_reason": _skips(disp, "C"),
             "max_open_positions": int(open_c.max()) if n_sessions else 0,
             "mean_open_positions": _f(open_c.mean()) if n_sessions else None,
             "implied_gross_exposure_NON_TRADABLE": {
                 "max": _f(exposure.max()) if len(exposure) else None,
                 "mean": _f(exposure.mean()) if len(exposure) else None,
                 "note": EXPOSURE_NOTE}}
    delta = None if sa["mean_r"] is None or sc["mean_r"] is None else sc["mean_r"] - sa["mean_r"]
    lo, hi = delta_interval(a.to_numpy(), c.to_numpy(), period, n_boot=n_boot)
    return {
        "A": out_a, "C": out_c, "delta": delta,
        "sign_flip": None if delta is None else sign_flip(sa["mean_r"], sc["mean_r"]),
        "abs_delta_ge_m": None if delta is None else abs(delta) >= M,
        "delta_interval95_descriptive": {"lo": lo, "hi": hi, "n_boot": n_boot, "seed": delta_seed(period),
                                         "decision_use": False, "note": DELTA_NOTE},
        "cross_tab": cross_tab(disp),
        "groups": group_stats(disp),
    }


# ---------------------------------------------------------------- decision

def decision_inputs(comparison: dict) -> dict:
    return {p: {"mean_A": v["A"]["mean_r"], "mean_C": v["C"]["mean_r"],
                "n_A": v["A"]["n_executed"], "n_C": v["C"]["n_executed"]}
            for p, v in comparison.items() if p in PERIODS}


def decide(inputs: dict, *, integrity_ok: bool) -> str:
    """Spec §11, first match wins."""
    if integrity_ok is not True or set(inputs) != set(PERIODS):
        return LABELS[0]
    for v in inputs.values():
        if v["mean_A"] is None or v["mean_C"] is None or not v["n_A"] or not v["n_C"]:
            return LABELS[0]
    if any(sign_flip(v["mean_A"], v["mean_C"]) for v in inputs.values()):
        return LABELS[1]
    if any(abs(v["mean_C"] - v["mean_A"]) >= M for v in inputs.values()):
        return LABELS[2]
    return LABELS[3]


def recompute_label(comparison_json: bytes, *, integrity_ok: bool) -> str:
    """J10: the label from comparison.json alone."""
    return decide(decision_inputs(json.loads(comparison_json.decode("utf-8"))), integrity_ok=integrity_ok)
