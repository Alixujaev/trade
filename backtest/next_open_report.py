"""backtest/next_open_report.py: next-open experiment diagnostics, integrity predicates, comparison and the frozen
decision rule (spec docs/next-open-entry-experiment-spec-2026-11-20.md §6-§8). Pure functions over the frames
produced by backtest.baseline_report (which is not modified)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from backtest.baseline_report import _f, sanitize
from backtest.next_open import (
    DROP_CLASSES,
    FILL_CLASSES,
    FLAT,
    NO_NEXT_SESSION,
    OPEN_AT_OR_ABOVE_TARGET,
    OPEN_AT_OR_BELOW_STOP,
    RECORD_COLUMNS,
)

THRESHOLD = 0.05          # spec §7: PASS iff NET mean net R > 0.05 R in BOTH P1 and P2. Never changed.
RESIZE_TOL = 1e-9
ALL_CLASSES: tuple[str, ...] = FILL_CLASSES + DROP_CLASSES
_ANNOT = ["signal_ts", "signal_close", "entry_class", "planned_rr_signal", "planned_rr_fill"]


def _intended_shares(trades: pd.DataFrame, risk_pct: float) -> pd.Series:
    """Engine sizing before the cash rule: min(risk_pct * E / (entry - stop), E / entry), E = realized equity."""
    e = trades["realized_equity_at_entry"].astype(float)
    o = trades["entry_price"].astype(float)
    s = trades["stop_price"].astype(float)
    return pd.concat([risk_pct * e / (o - s), e / o], axis=1).min(axis=1)


def cash_resized_mask(trades: pd.DataFrame, *, risk_pct: float = 0.01) -> pd.Series:
    if trades.empty:
        return pd.Series([], dtype=bool)
    return (trades["shares"].astype(float) < _intended_shares(trades, risk_pct) * (1.0 - RESIZE_TOL)).astype(bool)


def annotate_trades(trades: pd.DataFrame, records: list[dict], *, risk_pct: float = 0.01) -> pd.DataFrame:
    """Trades + their originating signal (joined on (symbol, fill_ts == entry_ts)); raises if any trade is untraceable."""
    by_fill: dict[tuple, dict] = {}
    for r in records:
        if r["entry_class"] in FILL_CLASSES:
            key = (r["symbol"], r["fill_ts"])
            if key in by_fill:
                raise ValueError(f"two signals fill at {key}")
            by_fill[key] = r
    extra = []
    for t in trades.itertuples(index=False):
        r = by_fill.get((t.symbol, t.entry_ts))
        if r is None:
            raise ValueError(f"trade {t.symbol} {t.entry_ts} has no next-open signal record")
        extra.append({c: r[c] for c in _ANNOT})
    out = pd.concat([trades.reset_index(drop=True), pd.DataFrame(extra, columns=_ANNOT)], axis=1)
    out["cash_resized"] = cash_resized_mask(out, risk_pct=risk_pct).to_numpy()
    return out


def cash_constraint(trades: pd.DataFrame, skipped: pd.DataFrame, *, risk_pct: float = 0.01) -> dict:
    """Spec §7 (A1): (a) entries opened but shrunk to free cash, with their planned-risk shortfall; (b) cash skips."""
    mask = cash_resized_mask(trades, risk_pct=risk_pct)
    shortfall = 0.0
    if mask.any():
        risk_ps = trades["entry_price"].astype(float) - trades["stop_price"].astype(float)
        shortfall = float(((_intended_shares(trades, risk_pct) - trades["shares"].astype(float)) * risk_ps)[mask].sum())
    return {
        "cash_resized": int(mask.sum()),
        "cash_resized_risk_shortfall_usd": shortfall,
        "cash_skipped": int((skipped["reason"] == "insufficient_capital").sum()) if len(skipped) else 0,
    }


def same_bar_ambiguous(trades: pd.DataFrame, frames: dict[str, pd.DataFrame]) -> int:
    """Exits whose exit bar's range contains both the stop and the target (resolved stop-first by the engine)."""
    n = 0
    for t in trades.itertuples(index=False):
        bar = frames[t.symbol].loc[t.exit_ts]
        if float(bar["low"]) <= t.stop_price and float(bar["high"]) >= t.target_price:
            n += 1
    return n


def entry_summary(records: list[dict]) -> dict:
    """N9 classes; sample attrition (no_next_session) on its own line, never merged with N3/N4 drops."""
    rec = pd.DataFrame(records, columns=RECORD_COLUMNS)
    n = len(rec)
    by_class = {c: int((rec["entry_class"] == c).sum()) for c in ALL_CLASSES}
    fills = rec[rec["entry_class"].isin(FILL_CLASSES)]
    gap = (fills["fill_open"].astype(float) / fills["signal_close"].astype(float) - 1.0) * 1e4
    attr = rec[rec["entry_class"] == NO_NEXT_SESSION]
    return sanitize({
        "n_signals": n,
        "by_class": by_class,
        "n_filled": len(fills),
        "n_dropped_open_vs_levels": by_class[OPEN_AT_OR_BELOW_STOP] + by_class[OPEN_AT_OR_ABOVE_TARGET],
        "fill_gap_bps": {
            "mean": _f(gap.mean()) if len(gap) else None, "median": _f(gap.median()) if len(gap) else None,
            "min": _f(gap.min()) if len(gap) else None, "max": _f(gap.max()) if len(gap) else None,
        },
        "attrition": {
            "n": len(attr),
            "share_of_signals": _f(len(attr) / n) if n else None,
            "signals": [{"symbol": r.symbol, "signal_ts": r.signal_ts.isoformat()} for r in attr.itertuples(index=False)],
        },
    })


def adjust_reconciliation(recon: dict, trades: pd.DataFrame) -> dict:
    """Plan ruling R1: a same-bar exit on the fill bar is valid (N6), so the strict exits_after_entries key is replaced
    by exits_not_before_entries; every other key is kept unchanged."""
    out = {k: v for k, v in recon.items() if k != "exits_after_entries"}
    out["exits_not_before_entries"] = bool((trades["exit_ts"] >= trades["entry_ts"]).all())
    return out


def trace_check(trades: pd.DataFrame, frames: dict[str, pd.DataFrame]) -> dict[str, bool]:
    """Spec §8.6 on annotated trades: entry = open of the fill bar = next row after the signal bar, never the close."""
    if trades.empty:
        return {"entry_price_is_fill_open": True, "fill_is_next_row_after_signal": True,
                "entry_ts_differs_from_signal_ts": True, "no_fill_at_signal_close_unless_flat": True}
    opens = np.array([float(frames[t.symbol].loc[t.entry_ts, "open"]) for t in trades.itertuples(index=False)])
    next_row = [frames[t.symbol].index.get_loc(t.entry_ts) == frames[t.symbol].index.get_loc(t.signal_ts) + 1
                for t in trades.itertuples(index=False)]
    return {
        "entry_price_is_fill_open": bool((trades["entry_price"].astype(float).to_numpy() == opens).all()),
        "fill_is_next_row_after_signal": bool(all(next_row)),
        "entry_ts_differs_from_signal_ts": bool((trades["entry_ts"] != trades["signal_ts"]).all()),
        "no_fill_at_signal_close_unless_flat": bool(
            ((trades["entry_price"] != trades["signal_close"]) | (trades["entry_class"] == FLAT)).all()),
    }


def window_check(trades: pd.DataFrame, entry_start: date, entry_end: date) -> bool:
    """Every entry and exit session lies inside the segment (spec §8.4)."""
    days = pd.concat([trades["entry_ts"], trades["exit_ts"]]).map(lambda t: t.date())
    return bool(((days >= entry_start) & (days <= entry_end)).all())


def provenance_matches(prov: dict, base_prov: dict) -> dict[str, bool]:
    """Spec §8.2/§8.5: snapshot identity, ranges, per-ticker bar hashes and per-ticker signal counts equal the baseline."""
    out = {k: prov.get(k) == base_prov.get(k) for k in (
        "snapshot_id", "manifest_sha256", "tree_sha256", "entry_start", "entry_end", "first_session", "last_session")}
    out["bars_all_sha256"] = all(base_prov["bars_all_sha256"].get(f) == h for f, h in prov["bars_all_sha256"].items())
    out["n_signals"] = all(base_prov["n_signals"].get(t) == n for t, n in prov["n_signals"].items())
    return out


def all_true(obj) -> bool:
    """True only if every leaf is the bool True (None, numbers and False all fail)."""
    if isinstance(obj, dict):
        return all(all_true(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return all(all_true(v) for v in obj)
    return obj is True


def headline(m: dict) -> dict:
    """Spec §7 comparison metrics from one segment x cost metrics.json."""
    return {
        "n_trades": m["trades"]["n_trades"],
        "win_rate": m["trades"]["win_rate"],
        "mean_gross_r": m["r"]["mean_r"],
        "mean_net_r": m["net_r"]["mean_r"],
        "net_r_ci95": m["net_r"]["mean_r_ci95"],
        "profit_factor_r": m["r"]["profit_factor_r"],
        "profit_factor_net_r": m["net_r"]["profit_factor_r"],
        "profit_factor_usd": m["profit_factor_usd"],
        "total_return_pct": m["equity"]["total_return_pct"],
        "cagr_pct": m["equity"]["cagr_pct"],
        "max_drawdown_pct": m["equity"]["max_drawdown_pct"],
        "longest_loss_streak": m["streaks"]["max_loss_streak"],
        "longest_underwater_sessions": m["equity"]["longest_underwater_sessions"],
        "total_cost_r": _f(m["r"]["total_r"] - m["net_r"]["total_r"]),
        "exits_by_reason": m["trades"]["exits_by_reason"],
        "skipped_by_reason": m["risk"]["skipped_by_reason"],
        "gap_through_stops": m["fill_realism"]["n_gap_through"],
        "stop_exits": m["fill_realism"]["n_stop_exits"],
    }


def comparison(base_metrics: dict, exp_metrics: dict, base_diag: dict, exp_diag: dict) -> dict:
    """{segment: {"baseline": headline+diag, "experiment": headline+diag}} — segments never pooled."""
    return {
        seg: {"baseline": {**headline(base_metrics[seg]), **base_diag[seg]},
              "experiment": {**headline(exp_metrics[seg]), **exp_diag[seg]}}
        for seg in exp_metrics
    }


def decide(net_mean_r: dict[str, float | None], *, integrity_ok: bool) -> str:
    """Spec §7, frozen: INVALID if integrity failed; PASS iff mean net R > THRESHOLD in both P1 and P2; else FAIL."""
    if not integrity_ok:
        return "INVALID"
    if set(net_mean_r) != {"P1", "P2"}:
        raise ValueError(f"decision needs exactly P1 and P2, got {sorted(net_mean_r)}")
    return "PASS" if all(v is not None and v > THRESHOLD for v in net_mean_r.values()) else "FAIL"
