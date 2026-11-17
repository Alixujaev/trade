"""tests/test_experiment_analysis.py: post-pilot analysis on a known synthetic 2 x 3 grid (hand-computed values).

Grid (tickers A, B x dates d1, d2, d3; regimes d1=BULL, d2=BULL, d3=BEAR):
          d1             d2            d3
    A     TARGET_HIT(g)  INVALIDATED   EXPIRED
    B     TARGET_HIT     ERROR(DATA_VALIDATION)  MISSING_DATA
(g) = gap open. Case F on A/d2.
"""

from __future__ import annotations

import json

import pytest

from thesis.canonical import canonical_bytes
from thesis.experiment_analysis import TITLE, analyze


def row(t, d, reg, c, err=None, gap=False, cf=False):
    return {"ticker": t, "date": d, "regime": reg, "classification": c, "error_category": err,
            "gap_open": None if c == "ERROR" else gap, "case_f": None if c == "ERROR" else cf}


ROWS = [row("A", "d1", "BULL", "TARGET_HIT", gap=True), row("A", "d2", "BULL", "INVALIDATED", cf=True),
        row("A", "d3", "BEAR", "EXPIRED"), row("B", "d1", "BULL", "TARGET_HIT"),
        row("B", "d2", "BULL", "ERROR", err="DATA_VALIDATION"), row("B", "d3", "BEAR", "MISSING_DATA")]


def test_coverage_and_mechanics():
    r = analyze(ROWS)
    assert TITLE.endswith("NOT STRATEGY PERFORMANCE")
    assert r["coverage"] == {"n": 6, "completed": 5, "completion_rate": pytest.approx(5 / 6), "errors": 1,
                             "error_by_category": {"DATA_VALIDATION": 1}, "missing_data": 1, "insufficient_data": 0,
                             "non_final": 1, "final": 4}
    m = r["mechanics"]
    assert m["final"] == 4 and m["counts"] == {"AMBIGUOUS": 0, "EXPIRED": 1, "INVALIDATED": 1, "TARGET_HIT": 2}
    assert m["rates"]["TARGET_HIT"] == 0.5 and m["rates"]["INVALIDATED"] == 0.25 and m["rates"]["EXPIRED"] == 0.25
    assert m["gap_open_rate"] == 0.25 and m["case_f_count"] == 1


def test_ticker_date_regime_effects():
    e = analyze(ROWS)["effects"]
    A, B = e["ticker"]["A"], e["ticker"]["B"]
    assert (A["n"], A["errors"], A["final"], A["outcome_rates"]["TARGET_HIT"]) == (3, 0, 3, pytest.approx(1 / 3))
    assert A["outcome_rate_deviation"]["TARGET_HIT"] == pytest.approx(1 / 3 - 0.5)
    assert A["error_rate_deviation"] == pytest.approx(0 - 1 / 6)
    assert (B["n"], B["errors"], B["non_final"], B["final"]) == (3, 1, 1, 1)
    assert B["outcome_rates"]["TARGET_HIT"] == 1.0 and B["outcome_rate_deviation"]["TARGET_HIT"] == 0.5
    assert B["error_rate"] == pytest.approx(1 / 3)
    d1, d2, d3 = (e["date"][k] for k in ("d1", "d2", "d3"))
    assert d1["outcome_rates"]["TARGET_HIT"] == 1.0 and d1["gap_open_rate"] == 0.5
    assert (d2["errors"], d2["final"], d2["outcome_rates"]["INVALIDATED"]) == (1, 1, 1.0)
    assert (d3["non_final"], d3["final"], d3["outcome_rates"]["EXPIRED"]) == (1, 1, 1.0)
    bull, bear = e["regime"]["BULL"], e["regime"]["BEAR"]
    assert (bull["n"], bull["errors"], bull["final"]) == (4, 1, 3)
    assert bull["outcome_rates"]["TARGET_HIT"] == pytest.approx(2 / 3)
    assert bull["outcome_rates"]["INVALIDATED"] == pytest.approx(1 / 3)
    assert (bear["n"], bear["final"], bear["outcome_rates"]["EXPIRED"]) == (2, 1, 1.0)


def test_two_way_matrix_and_exclusions():
    r = analyze(ROWS)
    assert r["ticker_by_date"] == {"tickers": ["A", "B"], "dates": ["d1", "d2", "d3"],
                                   "cells": [["TARGET_HIT", "INVALIDATED", "EXPIRED"],
                                             ["TARGET_HIT", "ERROR", "MISSING_DATA"]]}
    assert r["date_regime"] == {"d1": "BULL", "d2": "BULL", "d3": "BEAR"}
    # ERROR / non-final rows never enter outcome rates: dropping them changes nothing in the mechanics
    finals = [x for x in ROWS if x["classification"] not in ("ERROR", "MISSING_DATA")]
    assert analyze(finals)["mechanics"]["rates"] == r["mechanics"]["rates"]


def test_deterministic_output():
    a, b = analyze(ROWS), analyze(list(reversed(ROWS)))
    assert canonical_bytes(a) == canonical_bytes(b) and a["sha256"] == b["sha256"]
    assert json.loads(canonical_bytes(a))["title"] == TITLE


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        analyze(ROWS + [ROWS[0]])
    with pytest.raises(ValueError, match="date-level"):
        analyze(ROWS[:-1] + [row("B", "d3", "BULL", "MISSING_DATA")])
    with pytest.raises(ValueError, match="error_category"):
        analyze([row("A", "d1", "BULL", "ERROR")])
    with pytest.raises(ValueError, match="classification"):
        analyze([row("A", "d1", "BULL", "WIN")])
