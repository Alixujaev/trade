"""tests/test_experiment_design.py: robustness-v1 deterministic selection (pure; no network, no data)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import hashlib
from zoneinfo import ZoneInfo

import pytest

from config.day_universe import FROZEN_DAY_UNIVERSE
from thesis import xnys_schedule
from thesis.experiment_design import (FULL_SESSION, PROTOCOL_BOUNDARY_SESSION, DesignError, build_design,
                                      protocol_boundary_close, replay_keys, robustness_v1, select_sessions)
from thesis.replay import fixture_expiry

NY = ZoneInfo("America/New_York")
# Oracle (independently computed during the readiness review); the module derives these, it does not store them.
EXPECTED = ["2019-01-15", "2019-04-16", "2019-08-22", "2019-10-11", "2020-03-25", "2020-05-14", "2020-07-17",
            "2020-11-10", "2021-01-08", "2021-05-03", "2021-07-30", "2021-11-29", "2022-01-31", "2022-04-27",
            "2022-09-13", "2022-12-15", "2023-02-01", "2023-06-08", "2023-09-28", "2023-12-01", "2024-02-14",
            "2024-04-01", "2024-09-06", "2024-11-14", "2025-02-20", "2025-04-02", "2025-08-25", "2025-12-09"]


def test_exact_selection_and_sizes():
    d = robustness_v1()
    assert [s.isoformat() for s in d.sessions] == EXPECTED
    assert len(d.sessions) == 28 and len(d.universe) == 25 and d.universe == tuple(sorted(FROZEN_DAY_UNIVERSE))
    assert d.benchmarks == ("SPY",) and d.horizon_sessions == 10 and d.history_start == date(2018, 1, 2)
    keys = replay_keys(d)
    assert len(keys) == 700 and len(set(keys)) == 700


def test_deterministic():
    assert robustness_v1() == robustness_v1()


def test_rule_properties():
    d = robustness_v1()
    assert d.quarters == tuple(f"{y}Q{q}" for y in range(2019, 2026) for q in range(1, 5))
    cal = {s.session: s for s in xnys_schedule(date(2019, 1, 1), date(2026, 1, 31))}
    prev = None
    for q, s, mt, e in zip(d.quarters, d.sessions, d.market_times, d.expiries):
        y, qq = int(q[:4]), int(q[-1])
        assert (s.year, (s.month - 1) // 3 + 1) == (y, qq)                       # one pick in its quarter
        assert cal[s].close_utc - cal[s].open_utc == FULL_SESSION                 # full session
        assert mt == datetime.combine(s, time(17), tzinfo=NY) and mt > cal[s].close_utc
        assert e == fixture_expiry(mt, 10) and e <= protocol_boundary_close()
        if prev is not None:
            assert s > prev                                                       # after the previous expiry
        prev = e.astimezone(NY).date()
        eligible = [x for x in sorted(cal) if (x.year, (x.month - 1) // 3 + 1) == (y, qq)
                    and cal[x].close_utc - cal[x].open_utc == FULL_SESSION
                    and (d.sessions.index(s) == 0 or x > d.expiries[d.sessions.index(s) - 1].astimezone(NY).date())]
        i = int(hashlib.sha256(f"replay-robustness-pilot-v1|{q}".encode()).hexdigest(), 16) % len(eligible)
        assert eligible[i] == s                                                   # the stated hash rule


def test_boundary():
    assert PROTOCOL_BOUNDARY_SESSION == date(2026, 6, 2)
    assert protocol_boundary_close() == datetime(2026, 6, 2, 20, 0, tzinfo=timezone.utc)
    with pytest.raises(DesignError, match="refused, not truncated"):
        robustness_v1(boundary_session=date(2025, 12, 22))                        # last expiry is 2025-12-23
    with pytest.raises(DesignError, match="not an XNYS session"):
        protocol_boundary_close(date(2026, 6, 6))                                 # a Saturday


def test_seed_changes_selection_and_validation():
    a = select_sessions("replay-robustness-pilot-v1", (2019, 1), (2025, 4), 10)
    b = select_sessions("another-seed", (2019, 1), (2025, 4), 10)
    assert [x[1] for x in a] != [x[1] for x in b]
    with pytest.raises(DesignError, match="duplicate"):
        build_design(name="x", seed="s", universe=("AAPL", "AAPL"), benchmarks=("SPY",), first_quarter=(2024, 1),
                     last_quarter=(2024, 1), horizon=10, history_start=date(2018, 1, 2))
    with pytest.raises(DesignError, match="benchmark"):
        build_design(name="x", seed="s", universe=("SPY",), benchmarks=("SPY",), first_quarter=(2024, 1),
                     last_quarter=(2024, 1), horizon=10, history_start=date(2018, 1, 2))
