"""backtest/baseline_report.py: baseline statistics for the V1 breakout-retest baseline (spec §5, §7, §8).

Pure functions over the engine's own outputs (PortfolioResult, PortfolioCandidate) and DataFrames derived from
them. Nothing here generates, filters, removes or changes a trade. Win/loss is classified by the price-only R
(`r`, spec §7); `net_r` = pnl / planned risk dollars is the cost-inclusive reporting quantity (spec §5).
"""

from __future__ import annotations

import hashlib
from datetime import date

import numpy as np
import pandas as pd

from backtest.metrics import max_drawdown_pct
from strategy.trend import compute_trend_regime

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
        "largest_win_usd": _f(wins["pnl"].max()) if len(wins) else None,
        "largest_loss_usd": _f(losses["pnl"].min()) if len(losses) else None,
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


TRADE_COLUMNS = [
    "symbol", "entry_ts", "exit_ts", "entry_k", "exit_k", "entry_price", "exit_price", "stop_price", "target_price",
    "target_source", "exit_reason", "shares", "r", "net_r", "pnl", "planned_risk", "realized_equity_at_entry",
    "risk_pct_at_entry", "hold_sessions", "hold_days", "mae_r", "mfe_r", "spy_regime",
]


def regime_names(spy_df: pd.DataFrame) -> pd.Series:
    """Existing EMA 20/50/200 regime (strategy/trend.py) on SPY, as names; backward-looking only."""
    return compute_trend_regime(spy_df).map(lambda x: x.name)


def build_trade_frame(result, candidates, regime: pd.Series) -> pd.DataFrame:
    """One row per closed trade, joined to its engine candidate (stop/target) by (symbol, entry_ts)."""
    cand = {(c.symbol, c.entry_ts): c for c in candidates}
    ts_to_k = {ts: k for k, ts in enumerate(result.timeline)}
    base = []
    for t, sym in zip(result.trades, result.trade_symbols):
        c = cand[(sym, t.entry_ts)]
        planned = t.shares * (t.entry_price - c.stop_price)
        base.append({
            "symbol": sym, "entry_ts": t.entry_ts, "exit_ts": t.exit_ts,
            "entry_k": ts_to_k[t.entry_ts], "exit_k": ts_to_k[t.exit_ts],
            "entry_price": t.entry_price, "exit_price": t.exit_price, "stop_price": c.stop_price,
            "target_price": c.setup.target_price, "target_source": c.setup.target_source,
            "exit_reason": t.exit_reason, "shares": t.shares, "r": t.r_multiple, "net_r": t.pnl / planned,
            "pnl": t.pnl, "planned_risk": planned,
            "hold_sessions": t.exit_index_pos - t.entry_index_pos, "hold_days": t.hold_duration_days,
            "mae_r": t.mae_r, "mfe_r": t.mfe_r, "spy_regime": regime.get(t.entry_ts, "UNKNOWN"),
        })
    tr = pd.DataFrame(base, columns=[c for c in TRADE_COLUMNS if c not in ("realized_equity_at_entry",
                                                                             "risk_pct_at_entry")])
    # Engine sizes on REALIZED equity: initial + pnl of trades exited in earlier sessions (entries precede exits
    # within a session, so same-session exits are excluded).
    realized = [
        result.initial_capital + float(tr.loc[tr["exit_k"] < k, "pnl"].sum()) for k in tr["entry_k"]
    ]
    tr["realized_equity_at_entry"] = realized
    tr["risk_pct_at_entry"] = tr["planned_risk"] / tr["realized_equity_at_entry"] if len(tr) else []
    tr = tr[TRADE_COLUMNS]
    return tr.sort_values(["exit_ts", "entry_ts", "symbol"], kind="mergesort").reset_index(drop=True)


def session_frame(result, trades: pd.DataFrame, closes: dict[str, pd.Series], regime: pd.Series) -> pd.DataFrame:
    """Per-session equity, open positions (engine's peak-heat sample), open risk, gross exposure, utilization."""
    timeline = pd.DatetimeIndex(result.timeline)
    n = len(timeline)
    open_pos = np.zeros(n, dtype=int)
    open_risk = np.zeros(n)
    exposure = np.zeros(n)
    realized_after = np.full(n, result.initial_capital, dtype=float)
    ff = {s: closes[s].reindex(timeline).ffill().to_numpy(dtype=float) for s in set(trades["symbol"])}
    for row in trades.itertuples(index=False):
        open_pos[row.entry_k: row.exit_k + 1] += 1
        open_risk[row.entry_k: row.exit_k + 1] += row.planned_risk
        exposure[row.entry_k: row.exit_k] += row.shares * ff[row.symbol][row.entry_k: row.exit_k]
        realized_after[row.exit_k:] += row.pnl
    equity = np.asarray(result.equity_curve, dtype=float)
    realized_before = np.concatenate([[result.initial_capital], realized_after[:-1]]) if n else realized_after
    return pd.DataFrame({
        "session": timeline,
        "equity": result.equity_curve,
        "open_positions": open_pos,
        "open_risk": open_risk,
        "realized_equity_before_entries": realized_before,
        "gross_exposure": exposure,
        "utilization": np.divide(exposure, equity, out=np.zeros(n), where=equity > 0),
        "spy_regime": [regime.get(ts, "UNKNOWN") for ts in timeline],
    })


def risk_stats(trades: pd.DataFrame, sessions: pd.DataFrame, result) -> dict:
    ps = sessions[sessions["open_positions"] > 0]
    pos_sessions_by_ticker = {
        s: int((g["exit_k"] - g["entry_k"] + 1).sum()) for s, g in trades.groupby("symbol", sort=True)
    }
    by_regime = sessions.groupby("spy_regime")["open_positions"].sum()
    total_ps = int(sessions["open_positions"].sum())
    open_risk_pct = sessions["open_risk"] / sessions["realized_equity_before_entries"]
    return {
        "risk_pct_per_trade_rule": 0.01,
        "mean_risk_pct_at_entry": _f(trades["risk_pct_at_entry"].mean()) if len(trades) else None,
        "max_risk_pct_at_entry": _f(trades["risk_pct_at_entry"].max()) if len(trades) else None,
        "n_trades_risk_below_rule": int((trades["risk_pct_at_entry"] < 0.01 - 1e-9).sum()),
        "max_open_risk_usd": _f(sessions["open_risk"].max()),
        "max_open_risk_pct": _f(open_risk_pct.max()),
        "max_simultaneous_positions": int(sessions["open_positions"].max()) if len(sessions) else 0,
        "avg_simultaneous_positions_engine": result.metrics.get("avg_concurrent_positions"),
        "utilization_mean_all_sessions": _f(sessions["utilization"].mean()),
        "utilization_mean_invested_sessions": _f(ps["utilization"].mean()) if len(ps) else None,
        "utilization_max": _f(sessions["utilization"].max()),
        "share_of_sessions_invested": _f(len(ps) / len(sessions)) if len(sessions) else None,
        "position_sessions_by_ticker": pos_sessions_by_ticker,
        "position_sessions_by_spy_regime": {str(k): int(v) for k, v in sorted(by_regime.items())},
        "position_sessions_total": total_ps,
        "skipped_by_reason": result.metrics.get("skipped_by_reason", {}),
    }


def fill_realism(trades: pd.DataFrame, frames: dict[str, pd.DataFrame]) -> dict:
    """Diagnostic only (spec §5): stop exits whose exit bar OPENED below the stop, re-priced at that open."""
    stops = trades[trades["exit_reason"] == "stop"]
    rows = []
    for row in stops.itertuples(index=False):
        o = float(frames[row.symbol].loc[row.exit_ts, "open"])
        if o < row.stop_price:
            rows.append((row.r, (o - row.entry_price) / (row.entry_price - row.stop_price)))
    booked = sum(r for r, _ in rows)
    at_open = sum(r2 for _, r2 in rows)
    return {
        "n_stop_exits": len(stops),
        "n_gap_through": len(rows),
        "share_gap_through": _f(len(rows) / len(stops)) if len(stops) else None,
        "mean_r_if_filled_at_open_gap_trades": _f(at_open / len(rows)) if rows else None,
        "total_r_shortfall": _f(at_open - booked) if rows else 0.0,
        "note": "entries fill at the signal bar's own close; not measurable from daily bars",
    }


def _entry_time_risk_cap_ok(trades: pd.DataFrame, cap_pct: float = 0.10) -> bool:
    """Mirror of the engine's `_plan_entry` cap (portfolio.py: open_risk + planned_risk <= cap * equity), checked at
    entry time only. Open risk at a trade's entry = planned risk of positions entered in an earlier session and not
    yet exited (exits run AFTER entries, so same-session exits still count), plus positions entered earlier in the
    same session (engine order: symbol-sorted). Equity = realized equity at entry (`realized_equity_at_entry`)."""
    for row in trades.itertuples(index=False):
        earlier = trades[
            ((trades["entry_k"] < row.entry_k) & (trades["exit_k"] >= row.entry_k))
            | ((trades["entry_k"] == row.entry_k) & (trades["symbol"] < row.symbol))
        ]
        if float(earlier["planned_risk"].sum()) + row.planned_risk > cap_pct * row.realized_equity_at_entry + 1e-6:
            return False
    return True


def reconcile(result, trades: pd.DataFrame, sessions: pd.DataFrame, *, entry_start: date, entry_end: date) -> dict:
    eq = result.equity_curve
    tol = 1e-6 * result.initial_capital
    pnl_sum = float(trades["pnl"].sum())
    entry_days = trades["entry_ts"].map(lambda t: t.date())
    return {
        "pnl_sum_equals_final_minus_initial": bool(abs(pnl_sum - (result.final_capital - result.initial_capital)) <= tol),
        "final_mtm_equals_final_capital": bool(not eq or abs(eq[-1] - result.final_capital) <= tol),
        "trade_count_matches_engine": len(trades) == result.metrics["num_trades"],
        "concurrency_matches_engine": sessions["open_positions"].tolist() == list(result.concurrency_samples),
        "max_drawdown_matches_engine": bool(
            abs(drawdown_stats(pd.Series(eq, index=pd.DatetimeIndex(result.timeline)))["max_drawdown_pct"]
                - max_drawdown_pct(eq)) <= 1e-9) if eq else True,
        "exits_after_entries": bool((trades["exit_ts"] > trades["entry_ts"]).all()),
        "entries_inside_window": bool(((entry_days >= entry_start) & (entry_days <= entry_end)).all()),
        "risk_per_trade_within_rule": bool((trades["risk_pct_at_entry"] <= 0.01 + 1e-9).all()),
        "open_risk_within_cap": _entry_time_risk_cap_ok(trades),
        "max_positions_within_cap": bool((sessions["open_positions"] <= 10).all()),
        "only_full_legs": bool(all(t.leg == "full" for t in result.trades)),
    }


def segment_metrics(result, trades, sessions, frames, benchmarks, *, entry_start: date, entry_end: date) -> dict:
    tr = trades.copy()
    tr["year"] = tr["entry_ts"].map(lambda t: str(t.year))
    tr["quarter"] = tr["entry_ts"].map(lambda t: f"{t.year}Q{(t.month - 1) // 3 + 1}")
    tr["direction"] = "LONG"
    eq = pd.Series(result.equity_curve, index=pd.DatetimeIndex(result.timeline))
    m = result.metrics
    return sanitize({
        "engine": dict(m),
        "trades": trade_stats(tr),
        "r": r_stats(tr["r"]),
        "net_r": r_stats(tr["net_r"]),
        "profit_factor_usd": _f(tr.loc[tr.pnl > 0, "pnl"].sum() / abs(tr.loc[tr.pnl < 0, "pnl"].sum()))
        if (tr.pnl < 0).any() else None,
        "equity": {
            "initial_capital": result.initial_capital, "final_capital": result.final_capital,
            "total_return_pct": _f(m["total_return_pct"]), "cagr_pct": _f(m["cagr_pct"]),
            "sharpe": _f(m["sharpe"]), "sortino": _f(m["sortino"]), **drawdown_stats(eq),
        },
        "streaks": streaks(tr["r"]),
        "risk": risk_stats(tr, sessions, result),
        "breakdowns": {
            "ticker": breakdown(tr, "symbol"), "year": breakdown(tr, "year"), "quarter": breakdown(tr, "quarter"),
            "spy_regime": breakdown(tr, "spy_regime"), "direction": breakdown(tr, "direction"),
        },
        "fill_realism": fill_realism(tr, frames),
        "benchmarks": {b.name: b.metrics for b in benchmarks},
        "reconciliation": reconcile(result, tr, sessions, entry_start=entry_start, entry_end=entry_end),
    })
