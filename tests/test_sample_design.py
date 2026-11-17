"""tests/test_sample_design.py: sample-design feasibility (pinned XNYS calendar only; no network, no replay)."""

from __future__ import annotations

from datetime import date

import pytest

from thesis.replay import fixture_expiry
from thesis.sample_design import (Calendar, FeasibilityError, block_design, check_design, eligible_positions,
                                  feasibility, greedy_max, market_time)

FIRST, BOUNDARY, H = date(2024, 1, 2), date(2024, 12, 31), 10
TICKERS = ("AAA", "BBB")


def cov(**over):
    c = {t: {"first_session": "2023-01-03", "last_session": "2024-12-31", "missing_sessions": 0,
             "missing_sessions_list": []} for t in TICKERS}
    for t, v in over.items():
        c[t] = {**c[t], **v}
    return c


@pytest.fixture(scope="module")
def cal():
    return Calendar.build(FIRST, BOUNDARY)


def chk(cal, pos, coverage=None, **kw):
    return check_design(cal, pos, horizon=H, boundary_close=cal.sessions[-1][2], coverage=coverage or cov(),
                        min_history=200, history_start=date(2023, 1, 3), **kw)


def test_ten_session_horizon_matches_production_expiry(cal):
    for i in eligible_positions(cal, H)[::17]:
        d = cal.sessions[i][0]
        assert fixture_expiry(market_time(d), H) == cal.sessions[i + H][2]


def test_no_overlapping_windows_and_greedy_is_maximal(cal):
    g = greedy_max(cal, H)
    c = chk(cal, g)
    assert c["overlap_count"] == 0 and c["min_gap_sessions"] >= H + 1
    assert len(g) == len(cal.sessions) // (H + 1) or len(g) == len(cal.sessions) // (H + 1) - 1
    # adding any further eligible date creates an overlap or a boundary violation
    extra = next(i for i in eligible_positions(cal, H) if i not in g)
    with_extra = sorted(g + [extra])
    assert chk(cal, with_extra)["overlap_count"] > 0
    # a window ending ON the next market date overlaps (strict rule)
    assert chk(cal, [g[0], g[0] + H])["overlap_count"] == 1
    assert chk(cal, [g[0], g[0] + H + 1])["overlap_count"] == 0


def test_boundary_enforced(cal):
    last = len(cal.sessions) - 1
    assert all(i + H <= last for i in eligible_positions(cal, H))
    c = chk(cal, [last - H + 1])                       # its expiry would fall after the boundary session
    assert c["boundary_violations"] == [cal.sessions[last - H + 1][0].isoformat()]
    ok = chk(cal, [last - H])
    assert ok["boundary_violations"] == [] and ok["last_expiry"] == cal.sessions[last][2].isoformat()


def test_block_design_is_deterministic_and_valid(cal):
    a, _ = block_design(cal, 12, seed="s", horizon=H)
    b, _ = block_design(cal, 12, seed="s", horizon=H)
    c, _ = block_design(cal, 12, seed="other", horizon=H)
    assert a == b and a != c and len(a) == 12
    assert chk(cal, a)["overlap_count"] == 0 and all(cal.is_full(i) for i in a)


def test_candidate_feasibility_and_capacity(cal):
    cap = len(greedy_max(cal, H))
    r = feasibility(first=FIRST, boundary=BOUNDARY, horizon=H, seed="s", candidates=(5, cap, cap + 1),
                    coverage=cov(), min_history=200, history_start=date(2023, 1, 3))
    rows = {x["target"]: x for x in r["candidates"]}
    assert r["capacity"]["maximum_independent_dates"] == cap
    assert rows[5]["feasible"] and rows[5]["selected"] == 5 and rows[5]["overlap_count"] == 0
    assert not rows[cap + 1]["feasible"] and not rows[cap + 1]["capacity_feasible"]
    assert r == feasibility(first=FIRST, boundary=BOUNDARY, horizon=H, seed="s", candidates=(cap + 1, cap, 5),
                            coverage=cov(), min_history=200, history_start=date(2023, 1, 3))


def test_duplicate_and_unordered_dates_rejected(cal):
    g = greedy_max(cal, H)
    with pytest.raises(FeasibilityError, match="duplicate"):
        chk(cal, [g[0], g[0]])
    with pytest.raises(FeasibilityError, match="chronological"):
        chk(cal, [g[1], g[0]])
    with pytest.raises(FeasibilityError):
        block_design(cal, 0, seed="s", horizon=H)
    with pytest.raises(FeasibilityError):
        Calendar.build(FIRST, date(2024, 12, 25))          # not a session


def test_missing_ticker_date_rejected(cal):
    g = greedy_max(cal, H)[:3]
    d1 = cal.sessions[g[1]][0]
    gap_in_window = cal.sessions[g[1] + 3][0].isoformat()
    c = chk(cal, g, cov(BBB={"missing_sessions": 1, "missing_sessions_list": [gap_in_window]}))
    # a gap inside date 1's outcome window flags date 1, and (conservatively) every later date whose history
    # contains the gap; date 0 (before the gap) stays evaluable
    assert c["missing_ticker_date"] == [["BBB", d1.isoformat()], ["BBB", cal.sessions[g[2]][0].isoformat()]]
    late = chk(cal, g, cov(AAA={"first_session": cal.sessions[g[2]][0].isoformat()}))   # listed too late
    assert ["AAA", cal.sessions[g[0]][0].isoformat()] in late["missing_ticker_date"]
    c_unknown = cov()
    c_unknown["AAA"] = {"first_session": "2023-01-03", "last_session": "2024-12-31", "missing_sessions": 2}
    unknown = chk(cal, g, c_unknown)                  # gap count without dates: every AAA pair is unprovable
    assert unknown["missing_ticker_date"] == [["AAA", cal.sessions[i][0].isoformat()] for i in g]
    assert chk(cal, g)["missing_ticker_date"] == []
    short_hist = check_design(cal, g, horizon=H, boundary_close=cal.sessions[-1][2], coverage=cov(),
                              min_history=400, history_start=date(2023, 1, 3))
    assert len(short_hist["missing_ticker_date"]) == 2 * len(g)   # < 400 covered sessions before every date
