"""thesis/experiment_design.py: deterministic, pure experiment designs for replay pipeline-validation pilots.

robustness-v1 (PIPELINE VALIDATION, not strategy performance):
- universe  = config.day_universe.FROZEN_DAY_UNIVERSE (25 symbols), benchmark SPY;
- one FULL XNYS session per calendar quarter 2019Q1 .. 2025Q4 (28 quarters), chosen as
      eligible[int(sha256(f"{seed}|{YYYY}Q{q}").hexdigest(), 16) % len(eligible)]
  where eligible = full sessions of the quarter strictly after the previous pick's expiry session (non-overlapping
  outcome windows for every ticker);
- market_time = 17:00 America/New_York on the picked session; expiry = thesis.replay.fixture_expiry (10 sessions);
- every expiry must be <= the protocol data boundary (close of acquisition.v2.contract.STAGE_H_LAST_SESSION,
  2026-06-02); otherwise the design is refused (DesignError), never truncated.

No dates are hard-coded here; they are derived from the pinned XNYS calendar (thesis.calendar) and the seed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import hashlib
from zoneinfo import ZoneInfo

from acquisition.v2.contract import STAGE_H_LAST_SESSION
from config.day_universe import FROZEN_DAY_UNIVERSE
from thesis.calendar import xnys_schedule
from thesis.replay import fixture_expiry

NEW_YORK = ZoneInfo("America/New_York")
PROTOCOL_BOUNDARY_SESSION: date = STAGE_H_LAST_SESSION          # protocol v2: sessions from 2026-06-03 never used
FULL_SESSION = timedelta(hours=6, minutes=30)
MARKET_TIME_OF_DAY = time(17, 0)

ROBUSTNESS_V1 = "robustness-v1"
ROBUSTNESS_V1_SEED = "replay-robustness-pilot-v1"
ROBUSTNESS_V1_QUARTERS = ((2019, 1), (2025, 4))
ROBUSTNESS_V1_HORIZON = 10
ROBUSTNESS_V1_HISTORY_START = date(2018, 1, 2)
ROBUSTNESS_V1_BENCHMARKS = ("SPY",)
ROBUSTNESS_V1_N_DATES = 28
ROBUSTNESS_V1_N_TICKERS = 25


class DesignError(ValueError):
    pass


def protocol_boundary_close(session: date = PROTOCOL_BOUNDARY_SESSION) -> datetime:
    """The XNYS close instant (UTC) of the protocol boundary session."""
    s = xnys_schedule(session, session)
    if len(s) != 1 or s[0].session != session:
        raise DesignError(f"protocol boundary {session} is not an XNYS session")
    return s[0].close_utc


@dataclass(frozen=True)
class ExperimentDesign:
    name: str
    seed: str
    universe: tuple[str, ...]
    benchmarks: tuple[str, ...]
    quarters: tuple[str, ...]            # "YYYYQq", one per selected session
    sessions: tuple[date, ...]
    market_times: tuple[datetime, ...]   # 17:00 America/New_York
    expiries: tuple[datetime, ...]       # UTC close of the horizon-th session after market_time
    horizon_sessions: int
    history_start: date
    boundary_session: date


def _quarters(first: tuple[int, int], last: tuple[int, int]):
    y, q = first
    while (y, q) <= last:
        yield y, q
        y, q = (y + 1, 1) if q == 4 else (y, q + 1)


def _pick_index(seed: str, year: int, quarter: int, n: int) -> int:
    return int(hashlib.sha256(f"{seed}|{year}Q{quarter}".encode("utf-8")).hexdigest(), 16) % n


def select_sessions(seed: str, first_quarter: tuple[int, int], last_quarter: tuple[int, int],
                    horizon: int) -> tuple[tuple[str, date, datetime, datetime], ...]:
    """[(quarter label, session, market_time, expiry)] - one full session per quarter, non-overlapping windows."""
    if first_quarter > last_quarter:
        raise DesignError("first_quarter is after last_quarter")
    out: list[tuple[str, date, datetime, datetime]] = []
    prev_expiry_day: date | None = None
    for y, q in _quarters(first_quarter, last_quarter):
        q_first, q_last = date(y, 3 * q - 2, 1), (date(y + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1))
        eligible = [s for s in xnys_schedule(q_first, q_last)
                    if s.close_utc - s.open_utc == FULL_SESSION
                    and (prev_expiry_day is None or s.session > prev_expiry_day)]
        if not eligible:
            raise DesignError(f"{y}Q{q}: no eligible full session after the previous expiry {prev_expiry_day}")
        s = eligible[_pick_index(seed, y, q, len(eligible))]
        mt = datetime.combine(s.session, MARKET_TIME_OF_DAY, tzinfo=NEW_YORK)
        if mt <= s.close_utc:
            raise DesignError(f"{s.session}: market_time is not after the session close")
        exp = fixture_expiry(mt, horizon)
        prev_expiry_day = exp.astimezone(NEW_YORK).date()
        out.append((f"{y}Q{q}", s.session, mt, exp))
    return tuple(out)


def build_design(*, name: str, seed: str, universe, benchmarks, first_quarter, last_quarter, horizon: int,
                 history_start: date, boundary_session: date = PROTOCOL_BOUNDARY_SESSION) -> ExperimentDesign:
    picks = select_sessions(seed, first_quarter, last_quarter, horizon)
    boundary = protocol_boundary_close(boundary_session)
    late = [f"{q}:{e.isoformat()}" for q, _, _, e in picks if e > boundary]
    if late:
        raise DesignError(f"expiries after the protocol data boundary {boundary.isoformat()}: {late} "
                          f"(the design is refused, not truncated)")
    uni = tuple(sorted(universe))
    if len(set(uni)) != len(uni):
        raise DesignError("duplicate tickers in the universe")
    if set(uni) & set(benchmarks):
        raise DesignError("a benchmark is also a universe ticker")
    return ExperimentDesign(name=name, seed=seed, universe=uni, benchmarks=tuple(benchmarks),
                            quarters=tuple(p[0] for p in picks), sessions=tuple(p[1] for p in picks),
                            market_times=tuple(p[2] for p in picks), expiries=tuple(p[3] for p in picks),
                            horizon_sessions=horizon, history_start=history_start, boundary_session=boundary_session)


def robustness_v1(boundary_session: date = PROTOCOL_BOUNDARY_SESSION) -> ExperimentDesign:
    d = build_design(name=ROBUSTNESS_V1, seed=ROBUSTNESS_V1_SEED, universe=FROZEN_DAY_UNIVERSE,
                     benchmarks=ROBUSTNESS_V1_BENCHMARKS, first_quarter=ROBUSTNESS_V1_QUARTERS[0],
                     last_quarter=ROBUSTNESS_V1_QUARTERS[1], horizon=ROBUSTNESS_V1_HORIZON,
                     history_start=ROBUSTNESS_V1_HISTORY_START, boundary_session=boundary_session)
    if len(d.market_times) != ROBUSTNESS_V1_N_DATES or len(d.universe) != ROBUSTNESS_V1_N_TICKERS:
        raise DesignError(f"robustness-v1 must have {ROBUSTNESS_V1_N_DATES} dates x {ROBUSTNESS_V1_N_TICKERS} "
                          f"tickers, got {len(d.market_times)} x {len(d.universe)}")
    return d


def replay_keys(design: ExperimentDesign) -> tuple[tuple[str, datetime], ...]:
    """(ticker, market_time) in run_batch order (manifest universe x market_times, both sorted)."""
    return tuple((t, mt) for t in design.universe for mt in sorted(design.market_times))
