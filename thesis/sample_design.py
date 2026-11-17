"""thesis/sample_design.py: feasibility of N independent, non-overlapping replay dates (pure; no network; no replay).

SAMPLE-DESIGN FEASIBILITY ONLY. Nothing here runs a replay, fetches data or measures strategy performance.

Rules (identical to thesis/experiment_design.py::select_sessions / build_design for robustness-v1):
- a market date is a FULL XNYS session (close - open == 6h30); market_time = 17:00 America/New_York;
- expiry = close of the 10th XNYS session after market_time (thesis.replay.fixture_expiry);
- expiry <= close of the protocol boundary session (2026-06-02); a design is refused, never truncated;
- windows do not overlap: every selected session is strictly after the previous selected expiry session, i.e. the
  spans [market date .. expiry session] are disjoint (the robustness-v1 rule);
- every (ticker, date) must be evaluable from the recorded coverage: the market date and its 10 outcome sessions
  lie inside the ticker's covered sessions with no missing session, and at least `min_history` sessions precede it.

Selection for a target N (generalises the robustness-v1 "one seeded pick per quarter" to N equal session blocks):
the session positions [first .. boundary] (all XNYS sessions, half days included) are split into N contiguous blocks
block_k = [floor(k*M/N), floor((k+1)*M/N)); in block k the candidates are FULL sessions whose expiry session also lies
inside block k; the pick is candidates[int(sha256(f"{seed}|N={N}|block={k}"), 16) % len(candidates)]. Because each
pick's whole span stays inside its own block, windows can never overlap. A block without candidates makes the design
infeasible (reported, never patched).

Maximum capacity: greedy earliest-expiry selection over all eligible sessions. All spans are exactly horizon+1
sessions long, so earliest-finishing-first is optimal for interval scheduling (exchange argument): no valid design
has more dates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
from typing import Any, Iterable, Mapping, Sequence

from thesis.calendar import xnys_schedule
from thesis.experiment_design import FULL_SESSION, MARKET_TIME_OF_DAY, NEW_YORK

TITLE = "REPLAY SAMPLE-DESIGN FEASIBILITY — NOT STRATEGY PERFORMANCE"


class FeasibilityError(ValueError):
    pass


@dataclass(frozen=True)
class Calendar:
    """All XNYS sessions [first .. boundary]: (session date, open_utc, close_utc), in order."""
    sessions: tuple[tuple[date, datetime, datetime], ...]

    @classmethod
    def build(cls, first: date, boundary: date) -> "Calendar":
        s = xnys_schedule(first, boundary)
        if not s or s[-1].session != boundary:
            raise FeasibilityError(f"boundary {boundary} is not an XNYS session")
        return cls(tuple((x.session, x.open_utc, x.close_utc) for x in s))

    def is_full(self, i: int) -> bool:
        return self.sessions[i][2] - self.sessions[i][1] == FULL_SESSION


def market_time(day: date) -> datetime:
    return datetime.combine(day, MARKET_TIME_OF_DAY, tzinfo=NEW_YORK)


def eligible_positions(cal: Calendar, horizon: int) -> list[int]:
    """Positions i of FULL sessions whose expiry (session i + horizon) is inside the calendar (<= boundary)."""
    if horizon < 1:
        raise FeasibilityError("horizon must be >= 1")
    n = len(cal.sessions)
    return [i for i in range(n) if i + horizon < n and cal.is_full(i)]


def greedy_max(cal: Calendar, horizon: int) -> list[int]:
    out, nxt = [], 0
    for i in eligible_positions(cal, horizon):
        if i >= nxt:
            out.append(i)
            nxt = i + horizon + 1                       # strictly after the expiry session
    return out


def block_design(cal: Calendar, n: int, *, seed: str, horizon: int) -> tuple[list[int] | None, list[int]]:
    """Returns (positions or None, indices of blocks without candidates)."""
    if n < 1:
        raise FeasibilityError("n must be >= 1")
    m = len(cal.sessions)
    picks, empty = [], []
    for k in range(n):
        lo, hi = k * m // n, (k + 1) * m // n
        cand = [i for i in range(lo, hi) if i + horizon < hi and cal.is_full(i)]
        if not cand:
            empty.append(k)
            continue
        h = int(hashlib.sha256(f"{seed}|N={n}|block={k}".encode("utf-8")).hexdigest(), 16)
        picks.append(cand[h % len(cand)])
    return (None if empty else picks), empty


def check_design(cal: Calendar, positions: Sequence[int], *, horizon: int, boundary_close: datetime,
                 coverage: Mapping[str, Mapping[str, Any]], min_history: int, history_start: date,
                 expiry_fn=None) -> dict[str, Any]:
    """Independent validation of a selected design. expiry_fn(market_time, horizon) -> expiry (UTC); defaults to
    the calendar-position expiry; pass thesis.replay.fixture_expiry to cross-check the production rule."""
    pos = list(positions)
    if len(set(pos)) != len(pos):
        raise FeasibilityError("duplicate dates in design")
    if pos != sorted(pos):
        raise FeasibilityError("design dates must be in chronological order")
    days = [cal.sessions[i][0] for i in pos]
    exp = []
    for i in pos:
        if expiry_fn is not None:
            exp.append(expiry_fn(market_time(cal.sessions[i][0]), horizon))
        elif i + horizon < len(cal.sessions):
            exp.append(cal.sessions[i + horizon][2])
        else:
            exp.append(None)
    exp_days = [e.astimezone(NEW_YORK).date() if e else None for e in exp]
    boundary_viol = [d.isoformat() for d, e in zip(days, exp) if e is None or e > boundary_close]
    overlaps = sum(1 for a in range(len(pos)) for b in range(a + 1, len(pos))
                   if exp_days[a] is None or days[b] <= exp_days[a])
    half_days = [d.isoformat() for i, d in zip(pos, days) if not cal.is_full(i)]
    gaps = [pos[j + 1] - pos[j] for j in range(len(pos) - 1)]
    # ticker x date evaluability from recorded coverage
    missing = []
    for t in sorted(coverage):
        c = coverage[t]
        first, last = date.fromisoformat(c["first_session"]), date.fromisoformat(c["last_session"])
        if c.get("missing_sessions", 0) and "missing_sessions_list" not in c:
            unknown_gaps = True                         # a gap count without the dates: every pair is unprovable
        else:
            unknown_gaps = False
        miss = {date.fromisoformat(x) for x in c.get("missing_sessions_list", [])}
        start = max(first, history_start)
        lo = next((k for k, s in enumerate(cal.sessions) if s[0] >= start), len(cal.sessions))
        pre = _pre_calendar_sessions(cal, first, history_start)
        for i, d in zip(pos, days):
            need = [cal.sessions[j][0] for j in range(i, min(i + horizon + 1, len(cal.sessions)))]
            hist = max(0, i - lo) + pre                 # covered sessions strictly before the market date
            if (unknown_gaps or d < first or len(need) != horizon + 1 or need[-1] > last
                    or any(start <= x <= need[-1] for x in miss) or hist < min_history):
                missing.append([t, d.isoformat()])
    return {"n": len(pos), "first_date": days[0].isoformat() if days else None,
            "last_date": days[-1].isoformat() if days else None,
            "last_expiry": exp[-1].isoformat() if exp and exp[-1] else None,
            "min_gap_sessions": min(gaps) if gaps else None, "max_gap_sessions": max(gaps) if gaps else None,
            "overlap_count": overlaps, "boundary_violations": boundary_viol, "half_day_market_dates": half_days,
            "missing_ticker_date": missing, "ticker_date_pairs": len(pos) * len(coverage),
            "per_year": _per_year(days)}


_PRE: dict = {}


def _pre_calendar_sessions(cal: Calendar, first: date, history_start: date) -> int:
    """XNYS sessions in [max(first, history_start), calendar start) - history that precedes the design calendar."""
    start = max(first, history_start)
    cal0 = cal.sessions[0][0]
    if start >= cal0:
        return 0
    key = (start, cal0)
    if key not in _PRE:
        _PRE[key] = len(xnys_schedule(start, cal0 - timedelta(days=1)))
    return _PRE[key]


def _per_year(days: Iterable[date]) -> dict[str, int]:
    out: dict[str, int] = {}
    for d in days:
        out[str(d.year)] = out.get(str(d.year), 0) + 1
    return dict(sorted(out.items()))


def feasibility(*, first: date, boundary: date, horizon: int, seed: str, candidates: Iterable[int],
                coverage: Mapping[str, Mapping[str, Any]], min_history: int, history_start: date,
                expiry_fn=None) -> dict[str, Any]:
    cal = Calendar.build(first, boundary)
    bclose = cal.sessions[-1][2]
    elig = eligible_positions(cal, horizon)
    if not elig:
        raise FeasibilityError("no eligible sessions")
    gmax = greedy_max(cal, horizon)
    chk = dict(horizon=horizon, boundary_close=bclose, coverage=coverage, min_history=min_history,
               history_start=history_start, expiry_fn=expiry_fn)
    greedy_check = check_design(cal, gmax, **chk)
    block_max = 0
    for n in range(len(gmax), 0, -1):
        if block_design(cal, n, seed=seed, horizon=horizon)[0] is not None:
            block_max = n
            break
    rows = []
    for n in sorted(set(candidates)):
        picks, empty = block_design(cal, n, seed=seed, horizon=horizon)
        row: dict[str, Any] = {"target": n, "capacity_feasible": n <= len(gmax)}
        if picks is None:
            row.update({"feasible": False, "selected": 0, "empty_blocks": len(empty)})
        else:
            c = check_design(cal, picks, **chk)
            ok = (len(picks) == n and c["overlap_count"] == 0 and not c["boundary_violations"]
                  and not c["missing_ticker_date"] and not c["half_day_market_dates"])
            row.update({"feasible": ok, "selected": len(picks), "empty_blocks": 0, **c,
                        "dates": [cal.sessions[i][0].isoformat() for i in picks],
                        "block_length_sessions": [len(cal.sessions) // n, -(-len(cal.sessions) // n)]})
        rows.append(row)
    return {
        "title": TITLE,
        "rules": {"first_session_floor": first.isoformat(), "boundary_session": boundary.isoformat(),
                  "boundary_close_utc": bclose.isoformat(), "horizon_sessions": horizon,
                  "market_time": "17:00 America/New_York", "full_sessions_only": True,
                  "non_overlap": "next market date strictly after previous expiry session",
                  "min_history_sessions": min_history, "history_start": history_start.isoformat(),
                  "selection_seed": seed},
        "available": {"calendar_sessions": len(cal.sessions),
                      "half_day_sessions": sum(1 for i in range(len(cal.sessions)) if not cal.is_full(i)),
                      "eligible_dates": len(elig), "earliest_eligible": cal.sessions[elig[0]][0].isoformat(),
                      "latest_eligible": cal.sessions[elig[-1]][0].isoformat(),
                      "latest_eligible_expiry_utc": cal.sessions[elig[-1] + horizon][2].isoformat()},
        "capacity": {"maximum_independent_dates": len(gmax), "method": "greedy earliest-expiry (optimal)",
                     "upper_bound_sessions_over_span": len(cal.sessions) // (horizon + 1),
                     "greedy_design_check": {k: v for k, v in greedy_check.items() if k != "missing_ticker_date"}
                     | {"missing_ticker_date_count": len(greedy_check["missing_ticker_date"])},
                     "stratified_block_algorithm_max": block_max},
        "candidates": rows,
    }
