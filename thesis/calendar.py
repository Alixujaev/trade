"""thesis/calendar.py: XNYS session schedule (open/close instants, early closes) from local calendar rules.

Uses exchange_calendars (already a pinned dependency, as in acquisition/v2/sessions.py). No market data, no network.
"""

from __future__ import annotations

from datetime import date, timedelta

from thesis.model import Session

CALENDAR_NAME = "XNYS"


def xnys_schedule(first: date, last: date) -> tuple[Session, ...]:
    import exchange_calendars as xcals
    import pandas as pd
    cal = xcals.get_calendar(CALENDAR_NAME, start=(first - timedelta(days=7)).isoformat(),
                             end=(last + timedelta(days=7)).isoformat())
    sched = cal.schedule.loc[pd.Timestamp(first):pd.Timestamp(last)]
    return tuple(Session(ix.date(), row["open"].to_pydatetime(), row["close"].to_pydatetime())
                 for ix, row in sched.iterrows())
