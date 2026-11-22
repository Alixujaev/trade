"""backtest/concentration_robustness.py: exploratory concentration, outlier and parameter-sensitivity diagnostics
for the existing V1 breakout-retest baseline (`concentration-robustness-v1`).

Pure functions on a closed-trade frame (columns `symbol`, `entry_ts`, `exit_ts`, `net_r`), plus the frozen one-at-a-
time perturbation grid. Everything here was fixed BEFORE any diagnostic was run:
- CI = the baseline's percentile bootstrap of the mean (`baseline_report.bootstrap_mean_ci`, same seed, 10,000);
- grid = each numeric keyword argument of `generate_breakout_retest_signals`, baseline x 0.9 and x 1.1 (integers
  rounded half up; if rounding returns the baseline value, step by 1); one argument at a time, all else baseline;
- flags and the label (`decide`) use only the natural zero: "the edge is gone" means mean NET R <= 0.

Not perturbed: `stop_mode` (categorical), `require_trend` (bool), EMA periods (not arguments of the strategy function;
read from config inside `compute_trend_regime`), portfolio and cost parameters (not signal parameters).
Every result is exploratory and descriptive (many comparisons; no p-values). No variant is ever adopted.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
import json

import numpy as np
import pandas as pd

from backtest.baseline_report import bootstrap_mean_ci, sanitize
import config.settings as S

EXPERIMENT_ID = "concentration-robustness-v1"
PERTURBATION = 0.10
PERTURBED_ARGS: dict[str, str] = {
    "lookback": "SWING_LOOKBACK",
    "atr_period": "ATR_PERIOD",
    "volume_ma_period": "VOLUME_MA_PERIOD",
    "volume_ratio_min": "VOLUME_BREAKOUT_RATIO",
    "retest_tolerance_atr_mult": "RETEST_TOLERANCE_ATR_MULT",
    "retest_max_bars": "RETEST_MAX_BARS",
    "confirmation_max_bars": "CONFIRMATION_MAX_BARS",
    "sl_atr_mult": "BREAKOUT_SL_ATR_MULT",
    "tp_r_multiple": "BREAKOUT_TP_R_MULTIPLE",
    "min_rr": "MIN_BREAKOUT_RR",
}
TICKER_KS = (1, 3, 5)
TRADE_KS = (1, 3, 5, 10)
TRIM = 0.10
ROLLING_WINDOW = 100
EPISODE_2020 = (date(2020, 2, 19), date(2020, 3, 23))   # SPY peak -> trough window of the baseline P1 drawdown
FLAG_TICKER_K = 3
FLAG_WINNER_K = 5
MIN_TRADES = 30                                          # baseline spec §8 minimum
LABELS = ("ROBUSTNESS_SUPPORT", "CONCENTRATION_RISK", "PARAMETER_SENSITIVITY_RISK", "MIXED_ROBUSTNESS",
          "INCONCLUSIVE")


def json_bytes(obj) -> bytes:
    return (json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False, default=str) + "\n").encode("utf-8")


def _f(x):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else float(x)


# ---------------------------------------------------------------- grid

def _half_up(x: float) -> int:
    return int(Decimal(repr(x)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def perturb(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise TypeError(f"not a numeric parameter: {v!r}")
    if isinstance(v, int):
        lo, hi = _half_up(v * (1 - PERTURBATION)), _half_up(v * (1 + PERTURBATION))
        return (v - 1 if lo == v else lo), (v + 1 if hi == v else hi)
    return round(v * (1 - PERTURBATION), 10), round(v * (1 + PERTURBATION), 10)


def variant_grid() -> list[dict]:
    grid = [{"id": "baseline", "kwargs": {}}]
    for arg, setting in PERTURBED_ARGS.items():
        base = getattr(S, setting)
        lo, hi = perturb(base)
        for d, val in (("lower", lo), ("upper", hi)):
            grid.append({"id": f"{arg}:{d}", "kwargs": {arg: val}, "setting": setting, "baseline_value": base})
    return grid


# ---------------------------------------------------------------- statistics

def stats(x) -> dict:
    x = np.asarray(x, dtype=float)
    lo, hi = bootstrap_mean_ci(x)
    return {"n": int(len(x)), "mean": _f(x.mean()) if len(x) else None, "total": float(x.sum()),
            "ci_lo": lo, "ci_hi": hi}


def _sorted(tr: pd.DataFrame) -> pd.DataFrame:
    return tr.sort_values(["entry_ts", "symbol"], kind="mergesort").reset_index(drop=True)


def ticker_table(tr: pd.DataFrame) -> list[dict]:
    tr = _sorted(tr)
    total = float(tr["net_r"].sum())
    out = []
    for sym, g in tr.groupby("symbol", sort=True):
        x = g["net_r"].to_numpy(dtype=float)
        out.append({"symbol": sym, "n": int(len(x)), "mean": float(x.mean()), "total": float(x.sum()),
                    "net_win_rate": float((x > 0).mean()),
                    "contribution_share": float(x.sum()) / total if total else None})
    return out


def _ranked_tickers(tr: pd.DataFrame) -> list[str]:
    t = ticker_table(tr)
    return [r["symbol"] for r in sorted(t, key=lambda r: (-r["total"], r["symbol"]))]


def remove_top_tickers(tr: pd.DataFrame, k: int) -> dict:
    removed = _ranked_tickers(tr)[:k]
    return {"removed": removed, **stats(_sorted(tr).loc[lambda d: ~d["symbol"].isin(removed), "net_r"])}


def _key(tr: pd.DataFrame, key: str) -> pd.Series:
    if key == "symbol":
        return tr["symbol"]
    if key == "year":
        return tr["entry_ts"].dt.year.astype(str)
    if key == "month":
        return tr["entry_ts"].dt.strftime("%Y-%m")
    raise ValueError(key)


def leave_one_out(tr: pd.DataFrame, key: str) -> list[dict]:
    tr = _sorted(tr)
    k = _key(tr, key)
    return [{"left_out": g, **stats(tr.loc[k != g, "net_r"])} for g in sorted(k.unique())]


def period_table(tr: pd.DataFrame, freq: str) -> list[dict]:
    tr = _sorted(tr)
    k = _key(tr, freq)
    return [{"period": p, "n": int(len(g)), "mean": float(g.mean()), "total": float(g.sum())}
            for p, g in tr["net_r"].groupby(k, sort=True)]


def concentration(table: list[dict], total: float) -> dict:
    pos = sorted(table, key=lambda r: (-r["total"], r["period"]))
    neg = sorted(table, key=lambda r: (r["total"], r["period"]))
    pick = lambda r: {"period": r["period"], "total": r["total"], "n": r["n"],  # noqa: E731
                      "share_of_total": r["total"] / total if total else None}
    return {"top_positive": pick(pos[0]), "top_negative": pick(neg[0]),
            "n_periods": len(table), "n_negative_periods": sum(r["total"] < 0 for r in table)}


def rolling_summary(tr: pd.DataFrame, window: int = ROLLING_WINDOW) -> dict:
    x = _sorted(tr)["net_r"].to_numpy(dtype=float)
    if len(x) < window:
        return {"window": window, "n_windows": 0, "min": None, "max": None, "share_windows_mean_gt_0": None}
    m = np.convolve(x, np.ones(window) / window, mode="valid")
    return {"window": window, "n_windows": int(len(m)), "min": float(m.min()), "max": float(m.max()),
            "share_windows_mean_gt_0": float((m > 0).mean())}


def episode(tr: pd.DataFrame, start: date, end: date) -> dict:
    tr = _sorted(tr)
    ed, xd = tr["entry_ts"].dt.date, tr["exit_ts"].dt.date
    inside = ((ed >= start) & (ed <= end)) | ((xd >= start) & (xd <= end))
    return {"start": start.isoformat(), "end": end.isoformat(),
            "rule": "entry date or exit date inside [start, end]",
            "inside": stats(tr.loc[inside, "net_r"]), "outside": stats(tr.loc[~inside, "net_r"])}


def trimmed_mean(x, prop: float = TRIM) -> float:
    x = np.sort(np.asarray(x, dtype=float))
    k = int(np.floor(prop * len(x)))
    return float(x[k:len(x) - k].mean())


def trade_contribution(tr: pd.DataFrame, ks=TRADE_KS) -> dict:
    x = np.asarray(tr["net_r"], dtype=float)
    desc, asc = np.sort(x)[::-1], np.sort(x)
    total = float(x.sum())
    share = lambda s: s / total if total else None  # noqa: E731
    return {
        "n": int(len(x)), "total": total, "mean": float(x.mean()), "median": float(np.median(x)),
        "trimmed_mean_10pct": trimmed_mean(x, TRIM),
        "top_winners": {str(k): {"sum": float(desc[:k].sum()), "share_of_total": share(float(desc[:k].sum()))}
                        for k in ks},
        "bottom_losers": {str(k): {"sum": float(asc[:k].sum()), "share_of_total": share(float(asc[:k].sum()))}
                          for k in ks},
        "without_top_winners": {str(k): stats(asc[:len(asc) - k]) for k in ks},
    }


def analyze_trades(tr: pd.DataFrame, *, ticker_ks=TICKER_KS, trade_ks=TRADE_KS,
                   rolling_window: int = ROLLING_WINDOW) -> dict:
    tr = _sorted(tr)
    total = float(tr["net_r"].sum())
    years = period_table(tr, "year")
    months = period_table(tr, "month")
    return {
        "overall": stats(tr["net_r"]),
        "ticker": {"table": ticker_table(tr), "remove_top": {str(k): remove_top_tickers(tr, k) for k in ticker_ks},
                   "leave_one_out": leave_one_out(tr, "symbol"),
                   "n_tickers": int(tr["symbol"].nunique())},
        "time": {"years": years, "year_concentration": concentration(years, total),
                 "months_concentration": concentration(months, total), "n_months": len(months),
                 "leave_one_year_out": leave_one_out(tr, "year"), "rolling": rolling_summary(tr, rolling_window)},
        "trades": trade_contribution(tr, trade_ks),
    }


# ---------------------------------------------------------------- decision (pre-registered)

def flags_for(analysis: dict, variant_means: list[float]) -> dict:
    return {
        "n": analysis["overall"]["n"],
        "mean_without_top3_tickers": analysis["ticker"]["remove_top"][str(FLAG_TICKER_K)]["mean"],
        "min_leave_one_year_out_mean": min(r["mean"] for r in analysis["time"]["leave_one_year_out"]),
        "mean_without_top5_winners": analysis["trades"]["without_top_winners"][str(FLAG_WINNER_K)]["mean"],
        "min_variant_mean": min(variant_means),
    }


def decide(flags: dict, *, integrity_ok: bool) -> str:
    """ROBUSTNESS_SUPPORT if no value <= 0; one family flagged -> that family's label; both -> MIXED."""
    if integrity_ok is not True or set(flags) != {"P1", "P2"} or any(f["n"] < MIN_TRADES for f in flags.values()):
        return "INCONCLUSIVE"
    gone = lambda v: v is None or v <= 0  # noqa: E731
    conc = any(gone(f[k]) for f in flags.values()
               for k in ("mean_without_top3_tickers", "min_leave_one_year_out_mean", "mean_without_top5_winners"))
    param = any(gone(f["min_variant_mean"]) for f in flags.values())
    if conc and param:
        return "MIXED_ROBUSTNESS"
    if conc:
        return "CONCENTRATION_RISK"
    if param:
        return "PARAMETER_SENSITIVITY_RISK"
    return "ROBUSTNESS_SUPPORT"
