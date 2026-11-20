"""backtest/loss_clustering.py: Loss Clustering Diagnostic v1 primitives.

Spec: docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md (frozen at dd6cc31). Pure and deterministic: no network,
no market data, no file writes. Loss = net_r < 0; win = net_r > 0; net_r == 0 is neither and breaks a losing streak.
"""

from __future__ import annotations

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
