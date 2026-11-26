"""execution/calendar.py: XNYS session lookups via the existing dependency (exchange_calendars 4.13.2).

No new calendar and no calendar-day arithmetic: D+1 is the next XNYS session (LX-01.3); T1 is the official close of D,
early closes included (OIM-01 time_boundary). Offline: exchange_calendars ships its holiday rules.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta


class NotASession(ValueError):
    """The date is not an XNYS session (weekend / holiday): no bar, no signal."""


def _cal(d: date):
    import exchange_calendars as xcals
    return xcals.get_calendar("XNYS", start=(d - timedelta(days=30)).isoformat(),
                              end=(d + timedelta(days=30)).isoformat())


def require_session(d: date) -> None:
    if not _cal(d).is_session(d.isoformat()):
        raise NotASession(f"{d.isoformat()} is not an XNYS session")


def session_close(d: date) -> datetime:
    """T1: official XNYS close of session d (tz-aware UTC)."""
    require_session(d)
    return _cal(d).session_close(d.isoformat()).to_pydatetime()


def session_open(d: date) -> datetime:
    """Official XNYS regular open of session d (tz-aware UTC)."""
    require_session(d)
    return _cal(d).session_open(d.isoformat()).to_pydatetime()


def next_session(d: date) -> date:
    """D+1: the first XNYS session after session d."""
    require_session(d)
    return _cal(d).next_session(d.isoformat()).date()
