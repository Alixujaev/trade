"""backtest/baseline_report.py: baseline statistics for the V1 breakout-retest baseline (spec §5, §7, §8).

Pure functions over the engine's own outputs (PortfolioResult, PortfolioCandidate) and DataFrames derived from
them. Nothing here generates, filters, removes or changes a trade. Win/loss is classified by the price-only R
(`r`, spec §7); `net_r` = pnl / planned risk dollars is the cost-inclusive reporting quantity (spec §5).
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

SEED = "breakout-retest-baseline-v1"
N_BOOT = 10_000
SMALL_SAMPLE = 10
MIN_TRADES = 30
REJECT_CI_HI = 0.05


def _f(x) -> float | None:
    """float or None (empty / NaN / inf) -> JSON-safe scalar."""
    if x is None:
        return None
    x = float(x)
    return x if np.isfinite(x) else None


def sanitize(obj):
    """Recursively replace non-finite floats with None (artifacts are written with allow_nan=False)."""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        return _f(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


def bootstrap_mean_ci(x: np.ndarray, *, seed: str = SEED, n_boot: int = N_BOOT) -> tuple[float | None, float | None]:
    """Trade-level percentile bootstrap 95% CI of the mean; seeded from `seed` (sha256 -> uint64)."""
    x = np.asarray(x, dtype=float)
    if len(x) == 0:
        return (None, None)
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(seed.encode()).digest()[:8], "big"))
    means = x[rng.integers(0, len(x), size=(n_boot, len(x)))].mean(axis=1)
    return (float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975)))


def trade_stats(tr: pd.DataFrame) -> dict:
    r = tr["r"]
    wins, losses = tr[r > 0], tr[r < 0]
    n = len(tr)
    return {
        "n_trades": n,
        "n_wins": len(wins),
        "n_losses": len(losses),
        "n_breakeven": int((r == 0).sum()),
        "n_net_wins": int((tr["net_r"] > 0).sum()),
        "win_rate": _f(len(wins) / n) if n else None,
        "avg_win_r": _f(wins["r"].mean()) if len(wins) else None,
        "avg_loss_r": _f(losses["r"].mean()) if len(losses) else None,
        "median_win_r": _f(wins["r"].median()) if len(wins) else None,
        "median_loss_r": _f(losses["r"].median()) if len(losses) else None,
        "largest_win_r": _f(wins["r"].max()) if len(wins) else None,
        "largest_loss_r": _f(losses["r"].min()) if len(losses) else None,
        "avg_win_usd": _f(wins["pnl"].mean()) if len(wins) else None,
        "avg_loss_usd": _f(losses["pnl"].mean()) if len(losses) else None,
        "median_win_usd": _f(wins["pnl"].median()) if len(wins) else None,
        "median_loss_usd": _f(losses["pnl"].median()) if len(losses) else None,
        "largest_win_usd": _f(tr["pnl"].max()) if n else None,
        "largest_loss_usd": _f(tr["pnl"].min()) if n else None,
        "avg_hold_sessions": _f(tr["hold_sessions"].mean()) if n else None,
        "max_hold_sessions": int(tr["hold_sessions"].max()) if n else None,
        "avg_hold_days": _f(tr["hold_days"].mean()) if n else None,
        "max_hold_days": _f(tr["hold_days"].max()) if n else None,
        "exits_by_reason": {k: int(v) for k, v in sorted(tr["exit_reason"].value_counts().items())},
        "target_source_mix": {str(k): int(v) for k, v in sorted(tr["target_source"].value_counts().items())},
    }


def r_stats(r: pd.Series, *, seed: str = SEED) -> dict:
    r = pd.Series(r, dtype=float)
    n = len(r)
    wins, losses = r[r > 0], r[r < 0]
    avg_w = wins.mean() if len(wins) else None
    avg_l = losses.mean() if len(losses) else None
    winrate_form = None
    if n:
        winrate_form = (len(wins) / n) * (avg_w or 0.0) + (len(losses) / n) * (avg_l or 0.0)
    return {
        "n": n,
        "mean_r": _f(r.mean()) if n else None,
        "expectancy_r": _f(r.mean()) if n else None,
        "expectancy_r_winrate_form": _f(winrate_form),
        "median_r": _f(r.median()) if n else None,
        "total_r": _f(r.sum()),
        "std_r": _f(r.std(ddof=1)) if n > 1 else None,
        "avg_win_r": _f(avg_w),
        "avg_loss_r": _f(avg_l),
        "payoff_ratio": _f(avg_w / abs(avg_l)) if avg_w is not None and avg_l else None,
        "profit_factor_r": _f(wins.sum() / abs(losses.sum())) if len(losses) else None,
        "mean_r_ci95": list(bootstrap_mean_ci(r.to_numpy(), seed=seed)),
    }


def drawdown_stats(equity: pd.Series) -> dict:
    """Max drawdown (%, peak->trough), its peak/trough/recovery sessions, and the longest underwater run."""
    v = equity.to_numpy(dtype=float)
    if len(v) == 0:
        return {"max_drawdown_pct": 0.0, "peak_session": None, "trough_session": None, "recovery_session": None,
                "drawdown_sessions": 0, "recovery_sessions": None, "longest_underwater_sessions": 0}
    peak = np.maximum.accumulate(v)
    dd = v / peak - 1.0
    trough = int(np.argmin(dd))
    peak_i = int(np.flatnonzero(v[: trough + 1] == peak[trough])[-1])
    rec = np.flatnonzero(v[trough:] >= peak[trough])
    rec_i = trough + int(rec[0]) if dd[trough] < 0 and len(rec) else (None if dd[trough] < 0 else trough)
    under = dd < 0
    longest = run = 0
    for u in under:
        run = run + 1 if u else 0
        longest = max(longest, run)
    day = lambda i: None if i is None else equity.index[i].date().isoformat()  # noqa: E731
    return {
        "max_drawdown_pct": float(-dd[trough] * 100.0),
        "peak_session": day(peak_i),
        "trough_session": day(trough),
        "recovery_session": day(rec_i),
        "drawdown_sessions": trough - peak_i,
        "recovery_sessions": None if rec_i is None else rec_i - trough,
        "longest_underwater_sessions": longest,
    }


def streaks(r: pd.Series) -> dict:
    """Longest consecutive r>0 and r<0 runs in the given (exit) order; r == 0 breaks both."""
    best_w = best_l = w = l = 0
    for x in pd.Series(r, dtype=float):
        w = w + 1 if x > 0 else 0
        l = l + 1 if x < 0 else 0
        best_w, best_l = max(best_w, w), max(best_l, l)
    return {"max_win_streak": best_w, "max_loss_streak": best_l}


def r_drawdown(r: pd.Series) -> float:
    """Largest peak-to-trough fall of cumulative R (cumulative starts at 0), in R."""
    cum = np.concatenate([[0.0], np.cumsum(pd.Series(r, dtype=float).to_numpy())])
    return float((np.maximum.accumulate(cum) - cum).max())


def breakdown(tr: pd.DataFrame, key: str) -> list[dict]:
    """Diagnostic per-group stats (never used to select)."""
    rows = []
    for k, g in tr.groupby(key, sort=True):
        rows.append({
            key: k if isinstance(k, str) else str(k),
            "n": len(g),
            "win_rate": _f((g["r"] > 0).mean()),
            "expectancy_r": _f(g["r"].mean()),
            "total_r": _f(g["r"].sum()),
            "net_expectancy_r": _f(g["net_r"].mean()),
            "total_net_r": _f(g["net_r"].sum()),
            "max_r_drawdown": r_drawdown(g["r"]),
            "small_sample": len(g) < SMALL_SAMPLE,
        })
    return rows


def classify(segments: dict[str, dict], *, integrity_ok: bool) -> str:
    """Spec §8 mechanical part. KEEP_FOR_ITERATION still needs a named failure mode (human step, report §3-4)."""
    if not integrity_ok or any(s["net_trades"] < MIN_TRADES for s in segments.values()):
        return "NEEDS_DIAGNOSTIC"
    if all(
        s["gross_mean_r"] is not None and s["gross_mean_r"] <= 0
        and s["gross_ci_hi"] is not None and s["gross_ci_hi"] <= REJECT_CI_HI
        for s in segments.values()
    ):
        return "REJECT"
    return "KEEP_FOR_ITERATION"
