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
from datetime import date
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


# ---------------------------------------------------------------------------------------------------------------------
# Descriptive breakdowns (pure). Percentages state their denominator explicitly; nothing here is a win rate.

SMALL_N = 10                     # groups with fewer replays are flagged small_n (descriptive caution only)
_PCT_DP = 4


def _pct(num: int, den: int) -> float | None:
    return round(100.0 * num / den, _PCT_DP) if den else None


def _year_quarter(d: str) -> tuple[str, str]:
    try:
        x = date.fromisoformat(d)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"date must be an ISO date for time breakdowns, got {d!r}") from exc
    return str(x.year), f"{x.year}Q{(x.month - 1) // 3 + 1}"


def _dist(rows: list[dict]) -> dict[str, Any]:
    n = len(rows)
    c = Counter(r["classification"] for r in rows)
    final = sum(c[k] for k in FINAL)
    return {"n": n, "small_n": n < SMALL_N, "counts": {k: c[k] for k in CLASSES},
            "percent_of_n": {k: _pct(c[k], n) for k in CLASSES},
            "final": final, "percent_of_final": {k: _pct(c[k], final) for k in FINAL}}


def _group(rows: list[dict], keyf) -> dict[str, Any]:
    g: dict[str, list[dict]] = {}
    for r in rows:
        g.setdefault(keyf(r), []).append(r)
    return {k: _dist(g[k]) for k in sorted(g)}


def _dispersion(groups: dict[str, Any], outcome: str, pooled: dict[str, Any]) -> dict[str, Any]:
    vals = {k: v["percent_of_n"][outcome] for k, v in groups.items() if v["n"]}
    xs = sorted(vals.values())
    mean = sum(xs) / len(xs)
    sd = (sum((x - mean) ** 2 for x in xs) / len(xs)) ** 0.5
    p = pooled["counts"][outcome] / pooled["n"]
    ns = sorted({v["n"] for v in groups.values()})
    return {"outcome": outcome, "denominator": "replays per group (n)", "groups": len(xs),
            "min_percent": xs[0], "min_groups": sorted(k for k, v in vals.items() if v == xs[0]),
            "max_percent": xs[-1], "max_groups": sorted(k for k, v in vals.items() if v == xs[-1]),
            "range_pp": round(xs[-1] - xs[0], _PCT_DP), "mean_percent": round(mean, _PCT_DP),
            "sd_pp_across_groups": round(sd, _PCT_DP), "group_sizes": ns,
            # descriptive yardstick only: sampling sd of a share at the pooled rate, for one common group size
            "binomial_sd_pp_at_pooled_rate": (round(100.0 * (p * (1 - p) / ns[0]) ** 0.5, _PCT_DP)
                                              if len(ns) == 1 else None)}


def breakdowns(rows: Iterable[dict]) -> dict[str, Any]:
    """Overall / ticker / year / quarter / regime / ticker x regime distributions over ALL replays (denominator n),
    with FINAL-only shares alongside. Requires ISO dates. Descriptive only."""
    rs = _validate(rows)
    for r in rs:
        _year_quarter(r["date"])
    overall = _dist(rs)
    ticker = _group(rs, lambda r: r["ticker"])
    tr: dict[str, dict[str, list]] = {}
    for r in rs:
        tr.setdefault(r["ticker"], {}).setdefault(str(r["regime"]), []).append(r)
    return {
        "denominators": {"percent_of_n": "all replays in the group (n)",
                         "percent_of_final": "FINAL outcomes in the group (TARGET_HIT+INVALIDATED+EXPIRED+AMBIGUOUS)"},
        "small_n_threshold": SMALL_N,
        "overall": overall, "ticker": ticker,
        "year": _group(rs, lambda r: _year_quarter(r["date"])[0]),
        "quarter": _group(rs, lambda r: _year_quarter(r["date"])[1]),
        "regime": _group(rs, lambda r: str(r["regime"])),
        "ticker_regime": {t: {g: _dist(v[g]) for g in sorted(v)} for t, v in sorted(tr.items())},
        "ticker_dispersion": {k: _dispersion(ticker, k, overall) for k in ("TARGET_HIT", "INVALIDATED", "EXPIRED")},
    }


# ---------------------------------------------------------------------------------------------------------------------
# AMBIGUOUS cases (pure): show from the bars why the daily resolving bar cannot order the two levels.

AMBIGUOUS_FIELDS = frozenset({"ticker", "thesis_id", "market_time", "expires_at", "direction", "entry", "invalidation",
                              "target", "resolving_session", "reason", "gap_open", "bars"})


def ambiguous_cases(details: Iterable[dict]) -> list[dict]:
    """details: per-replay dicts carrying "classification" plus AMBIGUOUS_FIELDS for AMBIGUOUS rows; "bars" are the
    outcome-basis bars [{session, open, high, low, close}] (ISO session strings). Returns AMBIGUOUS cases, sorted."""
    out = []
    for d in details:
        if d.get("classification") != "AMBIGUOUS":
            continue
        miss = AMBIGUOUS_FIELDS - set(d)
        if miss:
            raise ValueError(f"ambiguous case missing fields {sorted(miss)}")
        if d["direction"] == "LONG":
            def tgt(b): return b["high"] >= d["target"]
            def inv(b): return b["low"] <= d["invalidation"]
        elif d["direction"] == "SHORT":
            def tgt(b): return b["low"] <= d["target"]
            def inv(b): return b["high"] >= d["invalidation"]
        else:
            raise ValueError(f"unknown direction {d['direction']!r}")
        bars = sorted(d["bars"], key=lambda b: b["session"])
        res = [b for b in bars if b["session"] == d["resolving_session"]]
        if len(res) != 1:
            raise ValueError(f"{d['ticker']} {d['market_time']}: resolving bar not found exactly once")
        rb = res[0]
        before = [b for b in bars if b["session"] < d["resolving_session"]]
        at_open = {"high": rb["open"], "low": rb["open"]}
        earlier = any(tgt(b) or inv(b) for b in before)
        case = {k: d[k] for k in sorted(AMBIGUOUS_FIELDS - {"bars"})}
        case.update({
            "resolving_bar": rb, "bars_before_resolution": before,
            "target_touched_in_resolving_bar": tgt(rb), "invalidation_touched_in_resolving_bar": inv(rb),
            "earlier_bar_touched_a_level": earlier, "open_beyond_a_level": tgt(at_open) or inv(at_open),
            "consistent_with_ambiguous_rule": tgt(rb) and inv(rb) and not earlier})
        out.append(case)
    return sorted(out, key=lambda x: (x["market_time"], x["ticker"]))


# ---------------------------------------------------------------------------------------------------------------------
# Mechanics / integrity audit (pure): counts over per-replay facts gathered by the caller. Every check reports a count
# (0 when clean) and PASS/FAIL.

AUDIT_FIELDS = frozenset({"replay_id", "ticker", "market_time", "date", "classification", "regime", "missing_metadata",
                          "verified", "verify_error", "reference_errors", "split_guard_statuses",
                          "outcome_basis_issues"})


def audit_replays(records: Iterable[dict], *, expected_keys: Iterable[tuple[str, str]],
                  split_normalizations_per_replay: int, run_level_errors: Iterable[str] = ()) -> dict[str, Any]:
    recs = list(records)
    if not recs:
        raise ValueError("no audit records")
    for i, r in enumerate(recs):
        if not isinstance(r, dict) or set(r) != AUDIT_FIELDS:
            raise ValueError(f"audit record {i}: fields must be exactly {sorted(AUDIT_FIELDS)}")

    def dup(keyf):
        c = Counter(keyf(r) for r in recs)
        return sorted([list(k) if isinstance(k, tuple) else k for k, v in c.items() if v > 1])

    exp = {tuple(k) for k in expected_keys}
    got = {(r["ticker"], r["market_time"]) for r in recs}
    regimes: dict[str, set] = {}
    for r in recs:
        regimes.setdefault(r["date"], set()).add(r["regime"])
    checks = {
        "duplicate_replay_ids": dup(lambda r: r["replay_id"]),
        "duplicate_ticker_market_time_keys": dup(lambda r: (r["ticker"], r["market_time"])),
        "duplicate_ticker_date_keys": dup(lambda r: (r["ticker"], r["date"])),
        "expected_keys_missing": sorted(map(list, exp - got)),
        "unexpected_keys": sorted(map(list, got - exp)),
        "missing_required_metadata": [[r["ticker"], r["market_time"], r["missing_metadata"]]
                                      for r in recs if r["missing_metadata"]],
        "regime_missing_or_unknown": [[r["ticker"], r["market_time"]] for r in recs
                                      if r["regime"] in (None, "", "UNKNOWN")],
        "inconsistent_regime_dates": sorted(d for d, v in regimes.items() if len(v) != 1),
        "verification_failures": [[r["ticker"], r["market_time"], r["verify_error"]] for r in recs
                                  if not r["verified"] or r["verify_error"]],
        "reference_or_hash_mismatches": [[r["ticker"], r["market_time"], r["reference_errors"]] for r in recs
                                         if r["reference_errors"]],
        "split_normalization_anomalies": [[r["ticker"], r["market_time"], r["split_guard_statuses"]] for r in recs
                                          if len(r["split_guard_statuses"]) != split_normalizations_per_replay
                                          or any(s != "PASS" for s in r["split_guard_statuses"])],
        "outcome_basis_anomalies": [[r["ticker"], r["market_time"], r["outcome_basis_issues"]] for r in recs
                                    if r["outcome_basis_issues"]],
        "run_level_reference_errors": sorted(run_level_errors),
    }
    out = {k: {"count": len(v), "status": "PASS" if not v else "FAIL", "items": v[:20]} for k, v in checks.items()}
    return {"n_records": len(recs), "n_expected": len(exp),
            "split_guards_checked": sum(len(r["split_guard_statuses"]) for r in recs),
            "split_guards_pass": sum(s == "PASS" for r in recs for s in r["split_guard_statuses"]),
            "checks": out, "status": "PASS" if all(v["status"] == "PASS" for v in out.values()) else "FAIL"}
