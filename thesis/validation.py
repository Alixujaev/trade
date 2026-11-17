"""thesis/validation.py: explicit validation of a v1 thesis, sealing and integrity verification.

validate_thesis collects every violation and raises one ThesisValidationError listing them all. Nothing is coerced:
invalid trading logic is rejected, never repaired (e.g. a wrong expected_rr is an error, not a recomputation).

Limitation: "ticker exists" is checked as a well-formed US equity symbol that matches the snapshot's ticker. Whether
the symbol is listed cannot be verified offline; that requires the data source that produced the snapshot.
"""

from __future__ import annotations

from datetime import date, datetime
import math
import re
import uuid
from zoneinfo import ZoneInfo

from thesis.canonical import thesis_sha256
from thesis.model import (ADJUSTMENTS, ASSET_TYPE_US_EQUITY, SCHEMA_VERSION, TIMEFRAME_1D, AgentInfo, Bar, Direction,
                          Evidence, InputSnapshot, Prediction, Thesis, ThesisRecord)

TICKER_RE = re.compile(r"^[A-Z][A-Z0-9]{0,5}([.\-][A-Z]{1,2})?$")
RR_TOLERANCE = 0.01
NEW_YORK = ZoneInfo("America/New_York")


class ThesisValidationError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = tuple(errors)
        super().__init__("invalid thesis: " + "; ".join(errors))


class IntegrityError(RuntimeError):
    """The thesis no longer matches the SHA-256 recorded when it was sealed."""


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _text(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def _aware(name: str, x, errors: list[str]) -> bool:
    if not isinstance(x, datetime):
        errors.append(f"{name} must be a datetime")
        return False
    if x.tzinfo is None or x.utcoffset() is None:
        errors.append(f"{name} must be timezone-aware")
        return False
    return True


def bar_errors(prefix: str, bars) -> list[str]:
    """Structural checks shared by the snapshot and the resolver: types, OHLC consistency, strict chronology."""
    errs: list[str] = []
    prev: date | None = None
    for i, b in enumerate(bars):
        p = f"{prefix}[{i}]"
        if not isinstance(b, Bar):
            errs.append(f"{p} must be a Bar")
            continue
        if not isinstance(b.session, date) or isinstance(b.session, datetime):
            errs.append(f"{p}.session must be a date")
            continue
        vals = (b.open, b.high, b.low, b.close)
        if not all(_is_num(v) for v in vals) or not _is_num(b.volume):
            errs.append(f"{p} has a non-finite or non-numeric value")
            continue
        if min(vals) <= 0 or b.volume < 0:
            errs.append(f"{p} has a non-positive price or negative volume")
        if b.high < b.low or b.high < max(b.open, b.close) or b.low > min(b.open, b.close):
            errs.append(f"{p} is not a consistent OHLC bar (high/low do not bound open/close)")
        if prev is not None and b.session <= prev:
            errs.append(f"{p}.session is not strictly after the previous bar (chronological, no duplicates)")
        prev = b.session
    return errs


def validate_thesis(t: Thesis) -> None:
    e: list[str] = []
    if not isinstance(t, Thesis):
        raise ThesisValidationError(["object is not a Thesis"])
    # identity
    if not _text(t.thesis_id):
        e.append("thesis_id is required")
    else:
        try:
            if str(uuid.UUID(t.thesis_id)) != t.thesis_id:
                e.append("thesis_id must be a canonical lowercase UUID string")
        except ValueError:
            e.append("thesis_id must be a UUID string")
    if not _text(t.schema_version):
        e.append("schema_version is required")
    elif t.schema_version != SCHEMA_VERSION:
        e.append(f"schema_version {t.schema_version!r} is not supported (expected {SCHEMA_VERSION!r})")
    if not isinstance(t.thesis_version, int) or isinstance(t.thesis_version, bool) or t.thesis_version < 1:
        e.append("thesis_version must be an integer >= 1")
    if not isinstance(t.ticker, str) or not TICKER_RE.match(t.ticker):
        e.append("ticker must be a non-empty upper-case US equity symbol")
    if t.asset_type != ASSET_TYPE_US_EQUITY:
        e.append(f"asset_type must be {ASSET_TYPE_US_EQUITY}")
    if t.timeframe != TIMEFRAME_1D:
        e.append(f"timeframe must be {TIMEFRAME_1D}")
    # time
    created_ok = _aware("created_at", t.created_at, e)
    expires_ok = _aware("expires_at", t.expires_at, e)
    if created_ok and expires_ok and not t.expires_at > t.created_at:
        e.append("expires_at must be after created_at")
    # snapshot
    s = t.snapshot
    if not isinstance(s, InputSnapshot):
        e.append("snapshot must be an InputSnapshot")
    else:
        if s.ticker != t.ticker:
            e.append("snapshot.ticker must equal ticker")
        if s.timeframe != TIMEFRAME_1D:
            e.append(f"snapshot.timeframe must be {TIMEFRAME_1D}")
        if not _text(s.source):
            e.append("snapshot.source is required")
        if s.adjustment not in ADJUSTMENTS:
            e.append(f"snapshot.adjustment must be one of {ADJUSTMENTS}")
        if _aware("snapshot.data_as_of", s.data_as_of, e):
            if created_ok and s.data_as_of > t.created_at:
                e.append("snapshot.data_as_of must not be after created_at")
        if not isinstance(s.bars, tuple) or not s.bars:
            e.append("snapshot.bars must be a non-empty tuple of bars")
        else:
            e.extend(bar_errors("snapshot.bars", s.bars))
            last = s.bars[-1]
            if (isinstance(last, Bar) and isinstance(s.data_as_of, datetime) and s.data_as_of.tzinfo is not None
                    and isinstance(last.session, date) and last.session > s.data_as_of.astimezone(NEW_YORK).date()):
                e.append("snapshot.bars contain a session after snapshot.data_as_of")
    # evidence
    if not isinstance(t.evidence, tuple) or not t.evidence:
        e.append("evidence must be a non-empty tuple")
    else:
        for i, ev in enumerate(t.evidence):
            p = f"evidence[{i}]"
            if not isinstance(ev, Evidence):
                e.append(f"{p} must be an Evidence")
                continue
            for f in ("kind", "name", "source"):
                if not _text(getattr(ev, f)):
                    e.append(f"{p}.{f} is required")
            if not (isinstance(ev.value, (str, bool)) or _is_num(ev.value)):
                e.append(f"{p}.value must be a string, boolean or finite number")
            if _aware(f"{p}.as_of", ev.as_of, e) and created_ok and ev.as_of > t.created_at:
                e.append(f"{p}.as_of must not be after created_at")
    # prediction
    p = t.prediction
    if not isinstance(p, Prediction):
        e.append("prediction must be a Prediction")
    else:
        if p.direction is not Direction.LONG:
            e.append("prediction.direction must be LONG (the only direction supported in v1)")
        levels = {"entry_reference": p.entry_reference, "invalidation": p.invalidation, "target": p.target}
        bad = [k for k, v in levels.items() if not _is_num(v) or v <= 0]
        for k in bad:
            e.append(f"prediction.{k} must be a finite positive number")
        if not bad:
            if not p.invalidation < p.entry_reference:
                e.append("prediction.invalidation must be below entry_reference for LONG")
            if not p.target > p.entry_reference:
                e.append("prediction.target must be above entry_reference for LONG")
            if p.target == p.invalidation:
                e.append("prediction.target must not equal invalidation")
            if not _is_num(p.expected_rr) or p.expected_rr <= 0:
                e.append("prediction.expected_rr must be a finite positive number")
            elif p.invalidation < p.entry_reference < p.target and abs(p.expected_rr - p.implied_rr) > RR_TOLERANCE:
                e.append(f"prediction.expected_rr {p.expected_rr} does not match the levels' R:R "
                         f"{p.implied_rr:.4f} (tolerance {RR_TOLERANCE})")
        if p.confidence is not None and (not _is_num(p.confidence) or not 0.0 <= p.confidence <= 1.0):
            e.append("prediction.confidence must be None or a number in [0, 1]")
        if not _text(p.rationale):
            e.append("prediction.rationale is required")
        if not _text(p.failure_condition):
            e.append("prediction.failure_condition is required")
    # agent
    if not isinstance(t.agent, AgentInfo) or not _text(t.agent.name) or not _text(t.agent.version):
        e.append("agent.name and agent.version are required")
    if e:
        raise ThesisValidationError(e)


def seal_thesis(t: Thesis) -> ThesisRecord:
    """Validate, then record the SHA-256 of the canonical form. The record is the creation-time integrity anchor."""
    validate_thesis(t)
    return ThesisRecord(thesis=t, sha256=thesis_sha256(t))


def verify_record(record: ThesisRecord) -> None:
    got = thesis_sha256(record.thesis)
    if got != record.sha256:
        raise IntegrityError(f"thesis {record.thesis.thesis_id} was modified after sealing: "
                             f"recorded {record.sha256}, now {got}")
