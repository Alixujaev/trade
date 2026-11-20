"""backtest/loss_clustering.py: Loss Clustering Diagnostic v1 primitives.

Spec: docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md (frozen at dd6cc31). Pure and deterministic: no network,
no market data, no file writes. Loss = net_r < 0; win = net_r > 0; net_r == 0 is neither and breaks a losing streak.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

WINDOW = 20
NY = "America/New_York"
SEQUENCE_COLUMNS = ("source_row", "period", "symbol", "entry_ts", "exit_ts", "r", "net_r", "win", "loss",
                    "spy_regime")


def load_sequence(path: Path, period: str) -> pd.DataFrame:
    """One period's trade sequence in SOURCE ROW ORDER (exit order); spy_regime read verbatim."""
    raw = pd.read_csv(path)
    seq = pd.DataFrame({
        "source_row": np.arange(len(raw), dtype=int),
        "period": period,
        "symbol": raw["symbol"].astype(str),
        "entry_ts": pd.to_datetime(raw["entry_ts"], utc=True),
        "exit_ts": pd.to_datetime(raw["exit_ts"], utc=True),
        "r": raw["r"].astype(float),
        "net_r": raw["net_r"].astype(float),
        "spy_regime": raw["spy_regime"].astype(str),
    })
    seq["win"] = seq["net_r"] > 0
    seq["loss"] = seq["net_r"] < 0
    return seq[list(SEQUENCE_COLUMNS)]


def outcome_counts(seq: pd.DataFrame) -> dict:
    return {"n_trades": int(len(seq)), "n_wins": int(seq["win"].sum()), "n_losses": int(seq["loss"].sum()),
            "n_zero": int((seq["net_r"] == 0).sum())}


def loss_runs(loss) -> list[int]:
    """Lengths of the maximal runs of consecutive True values, in order."""
    runs: list[int] = []
    cur = 0
    for x in np.asarray(loss, dtype=bool):
        if x:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return runs


def s1(runs: list[int]) -> int:
    return max(runs, default=0)


def count_ge(runs: list[int], k: int) -> int:
    return sum(1 for x in runs if x >= k)


def s2(runs: list[int]) -> int:
    return count_ge(runs, 5)


def s3(loss, window: int = WINDOW) -> int | None:
    a = np.asarray(loss, dtype=int)
    if len(a) < window:
        return None
    c = np.concatenate([[0], np.cumsum(a)])
    return int((c[window:] - c[:-window]).max())


def streak_summary(loss) -> dict:
    a = np.asarray(loss, dtype=bool)
    runs = loss_runs(a)
    n = len(a)
    return {
        "n_trades": n,
        "n_losses": int(a.sum()),
        "loss_rate": float(a.sum() / n) if n else None,
        "n_runs": len(runs),
        "run_length_distribution": {str(k): v for k, v in sorted(Counter(runs).items())},
        "longest": s1(runs),
        "mean_length": float(np.mean(runs)) if runs else None,
        "median_length": float(np.median(runs)) if runs else None,
        "n_runs_ge3": count_ge(runs, 3),
        "n_runs_ge5": count_ge(runs, 5),
        "n_runs_ge10": count_ge(runs, 10),
        "S1": s1(runs),
        "S2": s2(runs),
        "S3": s3(a),
    }


def rolling20(seq: pd.DataFrame, window: int = WINDOW) -> pd.DataFrame:
    """Every block of `window` consecutive trades: positions i..i+window-1 (n - window + 1 rows; empty if n < window)."""
    cols = ["window_start", "window_end", "first_exit_ts", "last_exit_ts", "losses", "win_rate", "mean_net_r"]
    n = len(seq)
    if n < window:
        return pd.DataFrame(columns=cols)
    loss = np.asarray(seq["loss"], dtype=int)
    win = np.asarray(seq["win"], dtype=int)
    net = np.asarray(seq["net_r"], dtype=float)
    cl, cw, cn = (np.concatenate([[0], np.cumsum(x)]) for x in (loss, win, net))
    starts = np.arange(n - window + 1)
    return pd.DataFrame({
        "window_start": starts,
        "window_end": starts + window - 1,
        "first_exit_ts": seq["exit_ts"].to_numpy()[starts],
        "last_exit_ts": seq["exit_ts"].to_numpy()[starts + window - 1],
        "losses": cl[window:] - cl[:-window],
        "win_rate": (cw[window:] - cw[:-window]) / window,
        "mean_net_r": (cn[window:] - cn[:-window]) / window,
    })


def rolling_summary(roll: pd.DataFrame) -> dict:
    if len(roll) == 0:
        return {"n_windows": 0, "n_windows_negative": 0, "longest_negative_window_run": 0,
                "worst_mean_net_r": None, "worst_window_losses": None}
    neg = (roll["mean_net_r"] < 0).to_numpy()
    return {
        "n_windows": int(len(roll)),
        "n_windows_negative": int(neg.sum()),
        "longest_negative_window_run": s1(loss_runs(neg)),
        "worst_mean_net_r": float(roll["mean_net_r"].min()),
        "worst_window_losses": int(roll["losses"].max()),
    }


N_SIM = 20_000
ALPHA = 0.05
P_ZERO_TEXT = "<1/20,000"
PRIMARY = ("S1", "S2", "S3")
LABELS = ("INVALID_METHODOLOGY_OR_DATA", "CLUSTERING_EVIDENCE_SUPPORTED", "WEAK_CLUSTERING_EVIDENCE",
          "NO_MEANINGFUL_CLUSTERING_EVIDENCE")


def seed_int(s: str) -> int:
    return int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big")


def bernoulli_matrix(n: int, p: float, seed: str, n_sim: int = N_SIM) -> np.ndarray:
    """(n_sim, n) bool; one rng.random call; True = loss."""
    return np.random.default_rng(seed_int(seed)).random((n_sim, n)) < p


def netr_matrix(values: np.ndarray, seed: str, n_sim: int = N_SIM) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    return v[np.random.default_rng(seed_int(seed)).integers(0, len(v), size=(n_sim, len(v)))]


def sim_streak_stats(m: np.ndarray, window: int = WINDOW) -> dict:
    """Vectorised S1, S2, S3, n_runs_ge3, n_runs_ge10 per row (equal to the scalar functions, see tests)."""
    m = np.asarray(m, dtype=bool)
    n_sim, n = m.shape
    cur = np.zeros(n_sim, dtype=np.int64)
    longest = np.zeros(n_sim, dtype=np.int64)
    ge = {k: np.zeros(n_sim, dtype=np.int64) for k in (3, 5, 10)}
    for j in range(n):
        col = m[:, j]
        ended = (~col) & (cur > 0)
        for k in ge:
            ge[k] += ended & (cur >= k)
        cur = np.where(col, cur + 1, 0)
        longest = np.maximum(longest, cur)
    for k in ge:
        ge[k] += cur >= k                                   # runs that end at the last trade
    s3v = None
    if n >= window:
        c = np.concatenate([np.zeros((n_sim, 1), dtype=np.int64), np.cumsum(m, axis=1, dtype=np.int64)], axis=1)
        s3v = (c[:, window:] - c[:, :-window]).max(axis=1)
    return {"S1": longest, "S2": ge[5], "S3": s3v, "n_runs_ge3": ge[3], "n_runs_ge10": ge[10]}


def worst_rolling_mean(v: np.ndarray, window: int = WINDOW) -> np.ndarray | None:
    v = np.atleast_2d(np.asarray(v, dtype=float))
    if v.shape[1] < window:
        return None
    c = np.concatenate([np.zeros((v.shape[0], 1)), np.cumsum(v, axis=1)], axis=1)
    return (c[:, window:] - c[:, :-window]).min(axis=1) / window


def upper_tail(sims: np.ndarray, obs) -> float:
    return float(np.mean(np.asarray(sims) >= obs))


def lower_tail(sims: np.ndarray, obs) -> float:
    return float(np.mean(np.asarray(sims) <= obs))


def summarize(sims: np.ndarray) -> dict:
    s = np.asarray(sims, dtype=float)
    return {"median": float(np.quantile(s, 0.5)), "q025": float(np.quantile(s, 0.025)),
            "q975": float(np.quantile(s, 0.975))}


def format_p(p: float | None) -> str:
    if p is None:
        return "n/a"
    return P_ZERO_TEXT if p == 0 else f"{p:.5f}"


def monthly(seq: pd.DataFrame) -> pd.DataFrame:
    """Per calendar month of exit_ts in America/New_York; loss_amount = sum |net_r| over losing trades."""
    month = seq["exit_ts"].dt.tz_convert(NY).dt.strftime("%Y-%m")
    df = pd.DataFrame({"month": month, "loss": seq["loss"].to_numpy(), "win": seq["win"].to_numpy(),
                       "net_r": seq["net_r"].to_numpy()})
    df["loss_amount"] = np.where(df["loss"], df["net_r"].abs(), 0.0)
    g = df.groupby("month", sort=True)
    out = pd.DataFrame({"trades": g.size(), "wins": g["win"].sum(), "losses": g["loss"].sum(),
                        "net_r": g["net_r"].sum(), "loss_amount": g["loss_amount"].sum()}).reset_index()
    out["loss_rate"] = out["losses"] / out["trades"]
    return out[["month", "trades", "wins", "losses", "loss_rate", "net_r", "loss_amount"]].astype(
        {"trades": int, "wins": int, "losses": int})


def concentration(mon: pd.DataFrame) -> dict:
    total = float(mon["loss_amount"].sum()) if len(mon) else 0.0
    total_n = int(mon["losses"].sum()) if len(mon) else 0
    ranked = mon.sort_values(["loss_amount", "month"], ascending=[False, True], kind="mergesort")
    top5 = [{"month": r.month, "loss_amount": float(r.loss_amount), "losses": int(r.losses), "trades": int(r.trades),
             "net_r": float(r.net_r)} for r in ranked.head(5).itertuples()]
    share = (lambda a, b: float(a / b) if b else None)
    return {
        "total_loss_amount": total,
        "total_losses": total_n,
        "top5_by_loss_amount": top5,
        "worst1_share_amount": share(ranked["loss_amount"].head(1).sum(), total),
        "worst3_share_amount": share(ranked["loss_amount"].head(3).sum(), total),
        "worst1_share_count": share(ranked["losses"].head(1).sum(), total_n),
        "worst3_share_count": share(ranked["losses"].head(3).sum(), total_n),
    }


def decide(pvals: dict, *, integrity_ok) -> str:
    """Frozen rule, spec §2, evaluated in order."""
    if integrity_ok is not True:
        return LABELS[0]
    hits = {per: sum(1 for s in PRIMARY if pvals[per][s] is not None and pvals[per][s] <= ALPHA)
            for per in ("P1", "P2")}
    if hits["P1"] >= 2 and hits["P2"] >= 2:
        return LABELS[1]
    if hits["P1"] >= 1 or hits["P2"] >= 1:
        return LABELS[2]
    return LABELS[3]


def all_true(obj) -> bool:
    """True only if every leaf is literally True (non-empty containers)."""
    if isinstance(obj, dict):
        return bool(obj) and all(all_true(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return bool(obj) and all(all_true(v) for v in obj)
    return obj is True
