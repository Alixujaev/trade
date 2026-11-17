"""thesis/resolver.py: deterministic outcome resolution of a v1 (LONG, 1D) thesis from supplied daily bars.

Window (leakage boundary): only sessions with open_utc > created_at and close_utc <= expires_at are evaluated. A
session that opened at or before creation could carry information from before the thesis, and a session that closes
after expiry is outside the horizon; bars of such sessions are counted (ignored_before / ignored_after) and never used.

Per evaluated bar, in session order (risk = entry_reference - invalidation):
1. open <= invalidation  -> INVALIDATED at the open (gap_open). The open is the first print, so the order is known.
2. open >= target        -> TARGET_HIT at the open (gap_open).
3. low <= invalidation and high >= target -> AMBIGUOUS. Daily bars cannot tell which level traded first, and the
   repository has no lower-timeframe ordering for these bars, so the order is not guessed (no stop-first assumption).
4. low <= invalidation   -> INVALIDATED at the invalidation level.
5. high >= target        -> TARGET_HIT at the target level.
If an expected session inside the window has no bar before any resolution -> MISSING_DATA when later bars exist,
INSUFFICIENT_DATA when the series simply ends; neither is scored or treated as a loss. If every window session has a
bar and no level was reached -> EXPIRED at the close of the last window session.

MFE/MAE use every evaluated bar up to and including the resolving bar: MFE_R = (max high - entry) / risk,
MAE_R = (entry - min low) / risk. With daily bars the resolving bar's full range is included (an upper bound).
Prices are used as supplied: the bars must be on the same adjustment basis as the levels (no corporate-action
adjustment is applied in v1).
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

from thesis.model import Bar, Outcome, OutcomeStatus, Session, Thesis
from thesis.canonical import thesis_sha256
from thesis.validation import bar_errors, validate_thesis

NEW_YORK = ZoneInfo("America/New_York")


class ResolutionInputError(ValueError):
    """The bar series or the session schedule cannot be used to resolve the thesis."""


def _check_schedule(t: Thesis, schedule: Sequence[Session]) -> dict[date, Session]:
    if not schedule:
        raise ResolutionInputError("session schedule is empty")
    prev = None
    for s in schedule:
        if not isinstance(s, Session) or s.open_utc.tzinfo is None or s.close_utc.tzinfo is None:
            raise ResolutionInputError("schedule entries must be Sessions with timezone-aware open/close")
        if not s.close_utc > s.open_utc or (prev is not None and s.session <= prev):
            raise ResolutionInputError(f"schedule is not strictly chronological or has a bad session at {s.session}")
        prev = s.session
    if schedule[0].session > t.created_at.astimezone(NEW_YORK).date() or \
            schedule[-1].session < t.expires_at.astimezone(NEW_YORK).date():
        raise ResolutionInputError("session schedule does not cover the thesis horizon (created_at .. expires_at)")
    return {s.session: s for s in schedule}


def resolve(t: Thesis, bars: Iterable[Bar], schedule: Sequence[Session]) -> Outcome:
    validate_thesis(t)
    bars = list(bars)
    errs = bar_errors("bars", bars)
    if errs:
        raise ResolutionInputError("; ".join(errs))
    sched = _check_schedule(t, schedule)
    unknown = [b.session for b in bars if b.session not in sched]
    if unknown:
        raise ResolutionInputError(f"bars for dates that are not sessions in the schedule: {unknown}")

    window = [s for s in schedule if s.open_utc > t.created_at and s.close_utc <= t.expires_at]
    in_window = {s.session for s in window}
    by_session = {b.session: b for b in bars if b.session in in_window}
    ignored_before = sum(1 for b in bars if sched[b.session].open_utc <= t.created_at)
    ignored_after = sum(1 for b in bars if sched[b.session].close_utc > t.expires_at
                        and sched[b.session].open_utc > t.created_at)

    p = t.prediction
    entry, inval, target, risk = p.entry_reference, p.invalidation, p.target, p.risk
    sha = thesis_sha256(t)
    hi = lo = None
    n = 0

    def out(status, reason, s: Session | None = None, exit_price=None, gap=False, missing=()):
        return Outcome(
            thesis_id=t.thesis_id, thesis_sha256=sha, status=status, reason=reason,
            resolving_session=s.session if s else None, resolving_bar_open_utc=s.open_utc if s else None,
            resolving_bar_close_utc=s.close_utc if s else None, exit_price=exit_price,
            realized_r=None if exit_price is None else (exit_price - entry) / risk,
            realized_return=None if exit_price is None else exit_price / entry - 1.0, gap_open=gap,
            mfe_r=None if hi is None else (hi - entry) / risk, mae_r=None if lo is None else (entry - lo) / risk,
            bars_evaluated=n, missing_sessions=tuple(missing), ignored_before=ignored_before,
            ignored_after=ignored_after)

    if not window:
        return out(OutcomeStatus.INSUFFICIENT_DATA, "the horizon contains no complete trading session")
    for i, s in enumerate(window):
        b = by_session.get(s.session)
        if b is None:
            missing = [w.session for w in window[i:] if w.session not in by_session]
            if any(w.session in by_session for w in window[i + 1:]):
                return out(OutcomeStatus.MISSING_DATA, f"no bar for expected session {s.session}", missing=missing)
            return out(OutcomeStatus.INSUFFICIENT_DATA, f"bar series ends before the horizon (next: {s.session})",
                       missing=missing)
        n += 1
        hi = b.high if hi is None else max(hi, b.high)
        lo = b.low if lo is None else min(lo, b.low)
        if b.open <= inval:
            return out(OutcomeStatus.INVALIDATED, "opened at or below invalidation", s, b.open, gap=True)
        if b.open >= target:
            return out(OutcomeStatus.TARGET_HIT, "opened at or above target", s, b.open, gap=True)
        stop_hit, target_hit = b.low <= inval, b.high >= target
        if stop_hit and target_hit:
            return out(OutcomeStatus.AMBIGUOUS, "target and invalidation both traded in one daily bar; order unknown", s)
        if stop_hit:
            return out(OutcomeStatus.INVALIDATED, "low reached invalidation", s, inval)
        if target_hit:
            return out(OutcomeStatus.TARGET_HIT, "high reached target", s, target)
    last = window[-1]
    return out(OutcomeStatus.EXPIRED, "horizon ended without target or invalidation", last, by_session[last.session].close)
