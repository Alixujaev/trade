"""tests/test_experiment_breakdowns.py: breakdowns / AMBIGUOUS extraction / integrity audit (synthetic; no network).

Grid (tickers A, B x ISO dates; regimes per date):
              2020-01-15 BULL   2020-02-14 BULL   2020-05-15 BEAR   2021-03-01 BEAR
    A         TARGET_HIT        INVALIDATED       EXPIRED           AMBIGUOUS
    B         TARGET_HIT        INVALIDATED       INVALIDATED       MISSING_DATA
"""

from __future__ import annotations

import pytest

from thesis.canonical import canonical_bytes
from thesis.experiment_analysis import AUDIT_FIELDS, ambiguous_cases, audit_replays, breakdowns

D = ("2020-01-15", "2020-02-14", "2020-05-15", "2021-03-01")
REG = {"2020-01-15": "BULL", "2020-02-14": "BULL", "2020-05-15": "BEAR", "2021-03-01": "BEAR"}
GRID = {"A": ("TARGET_HIT", "INVALIDATED", "EXPIRED", "AMBIGUOUS"),
        "B": ("TARGET_HIT", "INVALIDATED", "INVALIDATED", "MISSING_DATA")}


def row(t, d, c):
    return {"ticker": t, "date": d, "regime": REG[d], "classification": c, "error_category": None,
            "gap_open": False, "case_f": False}


ROWS = [row(t, d, c) for t, cs in GRID.items() for d, c in zip(D, cs)]


# 3. percentage calculation (explicit denominators)
def test_overall_percentages_have_explicit_denominators():
    b = breakdowns(ROWS)
    o = b["overall"]
    assert o["n"] == 8 and o["final"] == 7
    assert o["counts"]["INVALIDATED"] == 3 and o["percent_of_n"]["INVALIDATED"] == 37.5
    assert o["percent_of_n"]["MISSING_DATA"] == 12.5 and o["percent_of_n"]["ERROR"] == 0.0
    assert o["percent_of_final"]["TARGET_HIT"] == pytest.approx(100 * 2 / 7, abs=1e-4)
    assert sum(o["percent_of_n"].values()) == pytest.approx(100.0)
    assert set(b["denominators"]) == {"percent_of_n", "percent_of_final"}


# 4. grouping correctness
def test_ticker_year_quarter_regime_and_cross_groups():
    b = breakdowns(ROWS)
    assert list(b["ticker"]) == ["A", "B"] and b["ticker"]["B"]["counts"]["INVALIDATED"] == 2
    assert b["ticker"]["A"]["percent_of_n"]["TARGET_HIT"] == 25.0 and b["ticker"]["A"]["small_n"]
    assert {k: v["n"] for k, v in b["year"].items()} == {"2020": 6, "2021": 2}
    assert {k: v["n"] for k, v in b["quarter"].items()} == {"2020Q1": 4, "2020Q2": 2, "2021Q1": 2}
    assert b["quarter"]["2020Q1"]["counts"]["TARGET_HIT"] == 2
    assert b["regime"]["BEAR"]["counts"] == {"ERROR": 0, "INSUFFICIENT_DATA": 0, "MISSING_DATA": 1, "AMBIGUOUS": 1,
                                             "EXPIRED": 1, "INVALIDATED": 1, "TARGET_HIT": 0}
    tr = b["ticker_regime"]
    assert tr["A"]["BULL"]["counts"]["TARGET_HIT"] == 1 and tr["B"]["BEAR"]["counts"]["INVALIDATED"] == 1
    assert sum(c["n"] for t in tr.values() for c in t.values()) == 8
    disp = b["ticker_dispersion"]["INVALIDATED"]
    assert (disp["min_percent"], disp["min_groups"], disp["max_percent"], disp["max_groups"]) == (25.0, ["A"], 50.0, ["B"])
    assert disp["range_pp"] == 25.0 and disp["group_sizes"] == [4]


# 2. deterministic output
def test_breakdowns_deterministic_under_row_order():
    assert canonical_bytes(breakdowns(ROWS)) == canonical_bytes(breakdowns(list(reversed(ROWS))))


# 1 + 6. duplicate / empty / invalid input rejection
def test_invalid_inputs_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        breakdowns(ROWS + [ROWS[0]])
    with pytest.raises(ValueError, match="no rows"):
        breakdowns([])
    with pytest.raises(ValueError, match="ISO date"):
        breakdowns([dict(ROWS[0], date="d1")])
    with pytest.raises(ValueError, match="fields"):
        breakdowns([{"ticker": "A"}])


# 5. AMBIGUOUS extraction
def bars(*hl):
    return [{"session": f"2020-01-{16 + i:02d}", "open": o, "high": h, "low": low, "close": c}
            for i, (o, h, low, c) in enumerate(hl)]


def amb(ticker="A", classification="AMBIGUOUS", **over):
    d = {"classification": classification, "ticker": ticker, "thesis_id": "t-" + ticker,
         "market_time": "2020-01-15T22:00:00.000000Z", "expires_at": "2020-01-29T21:00:00.000000Z",
         "direction": "LONG", "entry": 100.0, "invalidation": 95.0, "target": 110.0,
         "resolving_session": "2020-01-17", "reason": "target and invalidation both traded in one daily bar",
         "gap_open": False, "bars": bars((100, 104, 97, 101), (101, 111, 94, 99), (99, 100, 98, 99))}
    d.update(over)
    return d


def test_ambiguous_extraction_explains_the_resolving_bar():
    out = ambiguous_cases([amb("B", "TARGET_HIT"), amb("A")])
    assert len(out) == 1
    (a,) = out
    assert a["ticker"] == "A" and a["resolving_bar"]["session"] == "2020-01-17"
    assert a["target_touched_in_resolving_bar"] and a["invalidation_touched_in_resolving_bar"]
    assert not a["earlier_bar_touched_a_level"] and not a["open_beyond_a_level"]
    assert a["consistent_with_ambiguous_rule"] and [b["session"] for b in a["bars_before_resolution"]] == ["2020-01-16"]


def test_ambiguous_extraction_flags_inconsistency_and_rejects_bad_input():
    (a,) = ambiguous_cases([amb(bars=bars((100, 111, 97, 101), (101, 111, 94, 99)))])   # earlier bar hit target
    assert a["earlier_bar_touched_a_level"] and not a["consistent_with_ambiguous_rule"]
    with pytest.raises(ValueError, match="resolving bar"):
        ambiguous_cases([amb(resolving_session="2020-02-01")])
    with pytest.raises(ValueError, match="missing fields"):
        ambiguous_cases([{"classification": "AMBIGUOUS", "ticker": "A"}])
    assert ambiguous_cases([]) == []


# integrity audit
def rec(t, mt, rid, **over):
    r = {"replay_id": rid, "ticker": t, "market_time": mt, "date": mt[:10], "classification": "EXPIRED",
         "regime": "BULL", "missing_metadata": [], "verified": True, "verify_error": None, "reference_errors": [],
         "split_guard_statuses": ["PASS", "PASS"], "outcome_basis_issues": []}
    r.update(over)
    assert set(r) == AUDIT_FIELDS
    return r


KEYS = [("A", "2020-01-15T22:00Z"), ("B", "2020-01-15T22:00Z")]


def test_audit_clean_reports_explicit_zero_counts():
    au = audit_replays([rec("A", KEYS[0][1], "1"), rec("B", KEYS[1][1], "2")], expected_keys=KEYS,
                       split_normalizations_per_replay=2)
    assert au["status"] == "PASS" and au["split_guards_pass"] == au["split_guards_checked"] == 4
    assert all(v == {"count": 0, "status": "PASS", "items": []} for v in au["checks"].values())


def test_audit_detects_each_anomaly():
    recs = [rec("A", KEYS[0][1], "1"), rec("A", KEYS[0][1], "1", regime="BEAR"),
            rec("C", "2020-01-15T22:00Z", "3", missing_metadata=["execution.thesis_id"], verified=False,
                verify_error="ArtifactIntegrityError: x", reference_errors=["execution.outcome_sha256 != verified bundle"],
                split_guard_statuses=["PASS", "FAIL"], outcome_basis_issues=["2 outcome_basis records (expected 1)"])]
    au = audit_replays(recs, expected_keys=KEYS, split_normalizations_per_replay=2, run_level_errors=["bad manifest"])
    c = {k: v["count"] for k, v in au["checks"].items()}
    assert au["status"] == "FAIL"
    assert c == {"duplicate_replay_ids": 1, "duplicate_ticker_market_time_keys": 1, "duplicate_ticker_date_keys": 1,
                 "expected_keys_missing": 1, "unexpected_keys": 1, "missing_required_metadata": 1,
                 "regime_missing_or_unknown": 0, "inconsistent_regime_dates": 1, "verification_failures": 1,
                 "reference_or_hash_mismatches": 1, "split_normalization_anomalies": 1, "outcome_basis_anomalies": 1,
                 "run_level_reference_errors": 1}
    with pytest.raises(ValueError, match="no audit records"):
        audit_replays([], expected_keys=KEYS, split_normalizations_per_replay=2)
    with pytest.raises(ValueError, match="fields"):
        audit_replays([{"ticker": "A"}], expected_keys=KEYS, split_normalizations_per_replay=2)
