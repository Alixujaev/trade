"""backtest/regime_dependence.py: time / SPY-regime dependence diagnostic for the V1 breakout-retest baseline
(`regime-dependence-v1`). Pure functions; descriptive and exploratory. Frozen BEFORE the run:

Trend regime (SPY, daily closes of the pinned snapshot), for a trade entering at session t, using ONLY sessions
strictly before t (the entry/signal session's own close is excluded):
    c = last prior close; SMA50 / SMA200 = means of the last 50 / 200 prior closes;
    BULLISH  iff c > SMA200 and SMA50 > SMA200;  BEARISH iff c < SMA200 and SMA50 < SMA200;  else NEUTRAL;
    fewer than 200 prior closes, or a NaN in the 200-window -> UNLABELED (counted, never imputed).
The existing `strategy/trend.py` regime (EMA 20/50/200, same-bar close, warmup -> NEUTRAL) has different semantics and
is NOT reused. Volatility regime: no frozen leakage-free definition exists in the repository -> NOT RUN.

Decision rule (thresholds reuse existing project values: n >= 30 = baseline spec §8; 0.10 R = portfolio-constraint
materiality m; episode = concentration-robustness 2020 window):
- a dimension is EVALUABLE iff in both P1 and P2 at least two labeled regimes have n >= 30;
- it SUPPORTS dependence iff evaluable and, among regimes with n >= 30: (a) max - min mean NET R >= 0.10 in P1 and in
  P2, (b) the lowest-mean regime is the same in P1 and P2, (c) with 2020-episode trades removed from P1, (a) and the
  same lowest regime still hold in P1 (n >= 30 per regime);
- time variation is CLEAR iff in P1 or P2, among calendar years with n >= 30, max - min annual mean >= 0.10;
- removal is STABLE iff removing any single labeled regime leaves mean NET R > 0 in both periods;
- label, first match: INTEGRITY_FAILURE -> REGIME_DEPENDENCE_SUPPORTED (any dimension supports) -> INCONCLUSIVE (no
  dimension evaluable) -> INCONCLUSIVE (removal not stable) -> TIME_CONCENTRATION_ONLY (time clear) ->
  REGIME_DEPENDENCE_NOT_SUPPORTED.
"Best regime removal" is post-hoc (selected on outcomes) and never enters the label.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

import backtest.concentration_robustness as cr
from backtest.baseline_report import bootstrap_mean_ci, r_stats, sanitize

EXPERIMENT_ID = "regime-dependence-v1"
SMA_FAST, SMA_SLOW = 50, 200
MIN_N = 30
MATERIAL_R = 0.10
EPISODE = cr.EPISODE_2020
TREND_REGIMES = ("BULLISH", "NEUTRAL", "BEARISH")
VOLATILITY_STATUS = "VOLATILITY_REGIME_NOT_RUN — NO_FROZEN_LEAKAGE_FREE_DEFINITION"
LABELS = ("INTEGRITY_FAILURE", "REGIME_DEPENDENCE_SUPPORTED", "INCONCLUSIVE", "TIME_CONCENTRATION_ONLY",
          "REGIME_DEPENDENCE_NOT_SUPPORTED")


def json_bytes(obj) -> bytes:
    return (json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False, default=str) + "\n").encode("utf-8")


# ---------------------------------------------------------------- labels

def trend_label(spy_close: pd.Series, entry_ts: pd.Timestamp) -> dict:
    prior = spy_close[spy_close.index < entry_ts]
    out = {"trend_regime": "UNLABELED", "asof": None, "sma50": None, "sma200": None,
           "close_over_sma200": None, "sma50_over_sma200": None}
    if len(prior) < SMA_SLOW:
        return out
    w = prior.iloc[-SMA_SLOW:].to_numpy(dtype=float)
    if np.isnan(w).any():
        return out
    c, s50, s200 = float(w[-1]), float(w[-SMA_FAST:].mean()), float(w.mean())
    regime = ("BULLISH" if c > s200 and s50 > s200 else "BEARISH" if c < s200 and s50 < s200 else "NEUTRAL")
    return {"trend_regime": regime, "asof": prior.index[-1], "sma50": s50, "sma200": s200,
            "close_over_sma200": c / s200 - 1, "sma50_over_sma200": s50 / s200 - 1}


def label_trades(tr: pd.DataFrame, spy_close: pd.Series) -> pd.DataFrame:
    tr = tr.sort_values(["entry_ts", "symbol"], kind="mergesort").reset_index(drop=True)
    labs = [trend_label(spy_close, t) for t in tr["entry_ts"]]
    out = tr[["symbol", "entry_ts", "exit_ts", "net_r"]].copy()
    for k in ("trend_regime", "asof", "close_over_sma200", "sma50_over_sma200"):
        out[k] = [lab[k] for lab in labs]
    return out


# ---------------------------------------------------------------- tables

def _row(x) -> dict:
    x = np.asarray(x, dtype=float)
    lo, hi = bootstrap_mean_ci(x)
    n = len(x)
    return {"n": int(n), "mean": float(x.mean()) if n else None, "median": float(np.median(x)) if n else None,
            "win_rate": float((x > 0).mean()) if n else None, "total": float(x.sum()),
            "profit_factor_r": r_stats(pd.Series(x))["profit_factor_r"] if n else None, "ci_lo": lo, "ci_hi": hi}


def annual_table(tr: pd.DataFrame) -> list[dict]:
    tr = tr.sort_values(["entry_ts", "symbol"], kind="mergesort")
    y = tr["entry_ts"].dt.year.astype(str)
    return [{"period": p, **_row(g)} for p, g in tr["net_r"].groupby(y, sort=True)]


def regime_table(lab: pd.DataFrame, col: str) -> dict:
    lab = lab.sort_values(["entry_ts", "symbol"], kind="mergesort")
    return {r: _row(lab.loc[lab[col] == r, "net_r"]) for r in (*TREND_REGIMES, "UNLABELED")}


def regime_removal(lab: pd.DataFrame, col: str) -> dict:
    lab = lab.sort_values(["entry_ts", "symbol"], kind="mergesort")
    t = regime_table(lab, col)
    present = [r for r in TREND_REGIMES if t[r]["n"]]
    best = max(present, key=lambda r: (t[r]["mean"], r)) if present else None
    return {"removed": {r: cr.stats(lab.loc[lab[col] != r, "net_r"]) for r in present},
            "best_regime_posthoc": best,
            "note": "best regime is selected on outcomes: post-hoc sensitivity, never part of the decision"}


def _spearman(a, b) -> float | None:
    m = pd.notna(a) & pd.notna(b)
    if m.sum() < 3:
        return None
    ra, rb = pd.Series(a[m]).rank().to_numpy(), pd.Series(b[m]).rank().to_numpy()
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def analyze_period(tr: pd.DataFrame, spy_close: pd.Series) -> dict:
    tr = tr.sort_values(["entry_ts", "symbol"], kind="mergesort").reset_index(drop=True)
    lab = label_trades(tr, spy_close)
    ep = cr.episode(tr, *EPISODE)
    ed, xd = lab["entry_ts"].dt.date, lab["exit_ts"].dt.date
    in_ep = ((ed >= EPISODE[0]) & (ed <= EPISODE[1])) | ((xd >= EPISODE[0]) & (xd <= EPISODE[1]))
    years = lab["entry_ts"].dt.year.astype(str)
    return {
        "n": int(len(tr)), "overall": _row(tr["net_r"]),
        "annual": annual_table(tr),
        "leave_one_year_out": cr.leave_one_out(tr, "year"),
        "rolling": cr.rolling_summary(tr),
        "monthly": cr.period_table(tr, "month"),
        "trend": {"table": regime_table(lab, "trend_regime"), "removal": regime_removal(lab, "trend_regime"),
                  "table_excluding_2020_episode": regime_table(lab[~in_ep], "trend_regime"),
                  "year_x_regime": {y: {r: int(((years == y) & (lab.trend_regime == r)).sum())
                                        for r in (*TREND_REGIMES, "UNLABELED")} for y in sorted(years.unique())},
                  "episode_x_regime": {r: int((in_ep & (lab.trend_regime == r)).sum())
                                       for r in (*TREND_REGIMES, "UNLABELED")}},
        "episode_2020": ep,
        "continuous_descriptive": {
            "spearman_net_r_vs_close_over_sma200": _spearman(lab["close_over_sma200"].astype(float), lab["net_r"]),
            "spearman_net_r_vs_sma50_over_sma200": _spearman(lab["sma50_over_sma200"].astype(float), lab["net_r"]),
            "note": "descriptive only; never used to define a regime boundary"},
        "volatility": VOLATILITY_STATUS,
    }


# ---------------------------------------------------------------- decision

def _eligible(t: dict) -> dict:
    return {r: v for r, v in t.items() if r in TREND_REGIMES and v["n"] >= MIN_N and v["mean"] is not None}


def _spread_low(t: dict):
    e = _eligible(t)
    if len(e) < 2:
        return None, None
    means = {r: v["mean"] for r, v in e.items()}
    return max(means.values()) - min(means.values()), min(means, key=lambda r: (means[r], r))


def assess_dimension(p1: dict, p2: dict, p1_ex_episode: dict) -> dict:
    s1, l1 = _spread_low(p1)
    s2, l2 = _spread_low(p2)
    sx, lx = _spread_low(p1_ex_episode)
    evaluable = s1 is not None and s2 is not None
    supports = bool(evaluable and s1 >= MATERIAL_R and s2 >= MATERIAL_R and l1 == l2
                    and sx is not None and sx >= MATERIAL_R and lx == l1)
    return {"evaluable": evaluable, "supports": supports, "spread_P1": s1, "spread_P2": s2,
            "lowest_P1": l1, "lowest_P2": l2, "spread_P1_ex_episode": sx, "lowest_P1_ex_episode": lx}


def time_variation_clear(annual_tables: list[list[dict]]) -> bool:
    for t in annual_tables:
        m = [r["mean"] for r in t if r["n"] >= MIN_N]
        if len(m) >= 2 and max(m) - min(m) >= MATERIAL_R:
            return True
    return False


def decide(*, integrity_ok: bool, dimensions: list[dict], time_clear: bool, removal_stable: bool) -> str:
    if integrity_ok is not True:
        return "INTEGRITY_FAILURE"
    if any(d["supports"] for d in dimensions):
        return "REGIME_DEPENDENCE_SUPPORTED"
    if not any(d["evaluable"] for d in dimensions) or not removal_stable:
        return "INCONCLUSIVE"
    if time_clear:
        return "TIME_CONCENTRATION_ONLY"
    return "REGIME_DEPENDENCE_NOT_SUPPORTED"
