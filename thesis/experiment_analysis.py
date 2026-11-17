"""thesis/experiment_analysis.py: post-pilot PIPELINE VALIDATION analysis of a replay experiment (pure, deterministic).

NOT STRATEGY PERFORMANCE. The fixture thesis (last close +/- ATR multiples) only exercises the replay pipeline; the
outcome mechanics below describe what the resolver did, not an edge, a return, or a win rate of any strategy.

Input: one row per (ticker, date) replay:
    {"ticker", "date" (ISO), "regime", "classification", "error_category", "gap_open", "case_f"}
classification: ERROR, MISSING_DATA, INSUFFICIENT_DATA (non-final) or TARGET_HIT, INVALIDATED, EXPIRED, AMBIGUOUS
(final). ERROR and non-final rows are excluded from every outcome rate; outcome rates are over FINAL rows only.

Separation of effects (crossed ticker x date design): per-ticker summaries average over dates, per-date summaries
average over tickers, per-regime summaries pool the dates carrying that (date-level) regime label; data-quality
failures (ERROR by category, MISSING_DATA, INSUFFICIENT_DATA) are reported separately from outcome mechanics.
"""

from __future__ import annotations

from collections import Counter
import hashlib
from typing import Any, Iterable

from thesis.canonical import canonical_bytes

TITLE = "PIPELINE VALIDATION ANALYSIS — NOT STRATEGY PERFORMANCE"
DISCLAIMER = ("Fixture outcome mechanics of the replay pipeline. Not a win rate, return, Sharpe, edge or any measure "
              "of strategy performance.")
ERROR = "ERROR"
NON_FINAL = ("INSUFFICIENT_DATA", "MISSING_DATA")
FINAL = ("AMBIGUOUS", "EXPIRED", "INVALIDATED", "TARGET_HIT")
CLASSES = (ERROR,) + NON_FINAL + FINAL
ROW_FIELDS = frozenset({"ticker", "date", "regime", "classification", "error_category", "gap_open", "case_f"})
_DP = 10


def _rate(num: int, den: int) -> float | None:
    return round(num / den, _DP) if den else None


def _validate(rows: Iterable[dict]) -> list[dict]:
    out, seen = [], set()
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or set(r) != ROW_FIELDS:
            raise ValueError(f"row {i}: fields must be exactly {sorted(ROW_FIELDS)}")
        if r["classification"] not in CLASSES:
            raise ValueError(f"row {i}: unknown classification {r['classification']!r}")
        if (r["classification"] == ERROR) != (r["error_category"] is not None):
            raise ValueError(f"row {i}: error_category must be set exactly for ERROR rows")
        key = (r["ticker"], r["date"])
        if key in seen:
            raise ValueError(f"row {i}: duplicate (ticker, date) {key}")
        seen.add(key)
        out.append(r)
    if not out:
        raise ValueError("no rows")
    return sorted(out, key=lambda r: (r["ticker"], r["date"]))


def _summary(rows: list[dict], grand: dict | None = None) -> dict[str, Any]:
    n = len(rows)
    c = Counter(r["classification"] for r in rows)
    errors = c[ERROR]
    non_final = sum(c[k] for k in NON_FINAL)
    final = sum(c[k] for k in FINAL)
    s: dict[str, Any] = {
        "n": n, "errors": errors, "error_rate": _rate(errors, n),
        "missing_data": c["MISSING_DATA"], "insufficient_data": c["INSUFFICIENT_DATA"], "non_final": non_final,
        "final": final, "outcome_counts": {k: c[k] for k in FINAL},
        "outcome_rates": {k: _rate(c[k], final) for k in FINAL},
        "gap_open_rate": _rate(sum(1 for r in rows if r["classification"] in FINAL and r["gap_open"]), final),
    }
    if grand is not None:
        s["error_rate_deviation"] = (round(s["error_rate"] - grand["error_rate"], _DP)
                                     if s["error_rate"] is not None else None)
        s["outcome_rate_deviation"] = {k: (round(s["outcome_rates"][k] - grand["outcome_rates"][k], _DP)
                                           if s["outcome_rates"][k] is not None
                                           and grand["outcome_rates"][k] is not None else None) for k in FINAL}
    return s


def _by(rows: list[dict], key: str, grand: dict) -> dict[str, Any]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r[key]), []).append(r)
    return {g: _summary(groups[g], grand) for g in sorted(groups)}


def analyze(rows: Iterable[dict]) -> dict[str, Any]:
    rs = _validate(rows)
    n = len(rs)
    errors = [r for r in rs if r["classification"] == ERROR]
    completed = n - len(errors)
    grand = _summary(rs)
    regimes_per_date: dict[str, set] = {}
    for r in rs:
        regimes_per_date.setdefault(r["date"], set()).add(r["regime"])
    if any(len(v) != 1 for v in regimes_per_date.values()):
        raise ValueError("regime is a date-level label: every row of a date must carry the same regime")
    tickers = sorted({r["ticker"] for r in rs})
    dates = sorted(regimes_per_date)
    cell = {(r["ticker"], r["date"]): r["classification"] for r in rs}
    result: dict[str, Any] = {
        "title": TITLE, "disclaimer": DISCLAIMER,
        "coverage": {"n": n, "completed": completed, "completion_rate": _rate(completed, n), "errors": len(errors),
                     "error_by_category": dict(sorted(Counter(r["error_category"] for r in errors).items())),
                     "missing_data": grand["missing_data"], "insufficient_data": grand["insufficient_data"],
                     "non_final": grand["non_final"], "final": grand["final"]},
        "mechanics": {"final": grand["final"], "counts": grand["outcome_counts"], "rates": grand["outcome_rates"],
                      "gap_open_rate": grand["gap_open_rate"],
                      "case_f_count": sum(1 for r in rs if r["classification"] != ERROR and r["case_f"])},
        "effects": {"ticker": _by(rs, "ticker", grand), "date": _by(rs, "date", grand),
                    "regime": _by(rs, "regime", grand)},
        "date_regime": {d: next(iter(regimes_per_date[d])) for d in dates},
        "ticker_by_date": {"tickers": tickers, "dates": dates,
                           "cells": [[cell.get((t, d)) for d in dates] for t in tickers]},
    }
    result["sha256"] = hashlib.sha256(canonical_bytes(result)).hexdigest()
    return result
