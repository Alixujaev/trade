"""tests/test_thesis_contract.py: deterministic Thesis Contract Core (thesis/), synthetic data only.

No market data, network, LLM or storage. Sessions are hand-built (09:30–16:00 ET as 14:30–21:00 UTC in January) except
for one test of the XNYS schedule helper, which uses the local exchange_calendars rules only.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from thesis import (SCHEMA_VERSION, AgentInfo, Bar, Direction, Evidence, InputSnapshot, IntegrityError, OutcomeStatus,
                    Prediction, ResolutionInputError, Session, Thesis, ThesisValidationError, canonical_bytes, evaluate,
                    resolve, seal_thesis, thesis_sha256, validate_thesis, verify_record, xnys_schedule)

UTC = timezone.utc
TID = "0190f2a4-6c1e-7a3b-9d2e-4f5a6b7c8d9e"


def utc(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=UTC)


def session(d: date) -> Session:
    return Session(d, datetime(d.year, d.month, d.day, 14, 30, tzinfo=UTC), datetime(d.year, d.month, d.day, 21, 0, tzinfo=UTC))


WEEKDAYS = [date(2024, 1, d) for d in (2, 3, 4, 5, 8, 9, 10, 11, 12, 16, 17)]   # 2024-01-15 is a holiday
SCHEDULE = tuple(session(d) for d in WEEKDAYS)


def make_thesis(**over) -> Thesis:
    snap_bars = tuple(Bar(d, 100.0, 101.0, 99.0, 100.0, 1_000_000) for d in WEEKDAYS[:4])   # through 2024-01-05
    snapshot = InputSnapshot(ticker="AAPL", timeframe="1D", source="alpaca_sip", adjustment="raw",
                             data_as_of=utc(2024, 1, 5, 21, 0), bars=snap_bars)
    evidence = (Evidence(kind="indicator", name="ATR14", value=2.5, source="indicators.atr.compute_atr",
                         as_of=utc(2024, 1, 5, 21, 0)),
                Evidence(kind="trend", name="daily_trend", value="BULLISH", source="strategy.trend.compute_trend_regime",
                         as_of=utc(2024, 1, 5, 21, 0)))
    prediction = Prediction(direction=Direction.LONG, entry_reference=100.0, invalidation=95.0, target=110.0,
                            expected_rr=2.0, confidence=0.55, rationale="Higher low above rising 50-day average.",
                            failure_condition="A daily trade at or below 95.00 invalidates the thesis.")
    base = Thesis(thesis_id=TID, schema_version=SCHEMA_VERSION, thesis_version=1, ticker="AAPL", asset_type="US_EQUITY",
                  timeframe="1D", created_at=utc(2024, 1, 5, 21, 30), expires_at=utc(2024, 1, 12, 21, 0),
                  snapshot=snapshot, evidence=evidence, prediction=prediction,
                  agent=AgentInfo(name="manual-test", version="0.0.0", model=None))
    return replace(base, **over)


def pred(**over) -> Prediction:
    return replace(make_thesis().prediction, **over)


def bar(d, o, h, l, c):
    return Bar(d, o, h, l, c, 1_000_000)


WINDOW = WEEKDAYS[4:9]          # 2024-01-08 .. 2024-01-12: the five sessions inside the horizon


def flat_bars(days=WINDOW):
    return [bar(d, 100.0, 102.0, 98.0, 101.0) for d in days]


# ------------------------------------------------------------------ validation (tests 1–3, 15–17)

def test_1_valid_long_thesis():
    t = make_thesis()
    validate_thesis(t)                                   # does not raise
    rec = seal_thesis(t)
    assert rec.sha256 == thesis_sha256(t) and len(rec.sha256) == 64


def _errors(t) -> str:
    with pytest.raises(ThesisValidationError) as ei:
        validate_thesis(t)
    return " | ".join(ei.value.errors)


@pytest.mark.parametrize("stop", [100.0, 100.5])
def test_2_invalid_long_stop_at_or_above_entry(stop):
    assert "invalidation must be below entry_reference" in _errors(make_thesis(prediction=pred(invalidation=stop)))


@pytest.mark.parametrize("target", [100.0, 99.0])
def test_3_invalid_long_target_at_or_below_entry(target):
    assert "target must be above entry_reference" in _errors(make_thesis(prediction=pred(target=target)))


def test_target_equal_to_invalidation_rejected():
    msg = _errors(make_thesis(prediction=pred(invalidation=105.0, target=105.0)))
    assert "target must not equal invalidation" in msg


def test_expected_rr_must_match_levels_not_silently_fixed():
    assert "expected_rr" in _errors(make_thesis(prediction=pred(expected_rr=3.0)))


def test_unsupported_direction_rejected():
    assert "direction" in _errors(make_thesis(prediction=pred(direction="SHORT")))


def test_15_invalid_timestamps():
    naive = datetime(2024, 1, 5, 21, 30)
    assert "created_at must be timezone-aware" in _errors(make_thesis(created_at=naive))
    assert "created_at must be a datetime" in _errors(make_thesis(created_at="2024-01-05T21:30:00Z"))
    late_data = replace(make_thesis().snapshot, data_as_of=utc(2024, 1, 6))
    assert "data_as_of must not be after created_at" in _errors(make_thesis(snapshot=late_data))
    future_ev = (replace(make_thesis().evidence[0], as_of=utc(2024, 1, 8)),)
    assert "as_of must not be after created_at" in _errors(make_thesis(evidence=future_ev))


@pytest.mark.parametrize("exp", [utc(2024, 1, 5, 21, 30), utc(2024, 1, 4)])
def test_16_invalid_expiry(exp):
    assert "expires_at must be after created_at" in _errors(make_thesis(expires_at=exp))


@pytest.mark.parametrize("over,needle", [
    ({"thesis_id": ""}, "thesis_id"),
    ({"thesis_id": "not-a-uuid"}, "thesis_id"),
    ({"schema_version": ""}, "schema_version"),
    ({"schema_version": "thesis-contract/9.9"}, "schema_version"),
    ({"thesis_version": 0}, "thesis_version"),
    ({"ticker": ""}, "ticker"),
    ({"ticker": "MSFT"}, "snapshot.ticker"),
    ({"timeframe": "1H"}, "timeframe"),
    ({"asset_type": "CRYPTO"}, "asset_type"),
    ({"evidence": ()}, "evidence"),
    ({"prediction": "x"}, "prediction"),
])
def test_17_invalid_or_missing_required_fields(over, needle):
    assert needle in _errors(make_thesis(**over))


def test_17_missing_snapshot_data_and_evidence_metadata():
    t = make_thesis()
    assert "snapshot.bars" in _errors(replace(t, snapshot=replace(t.snapshot, bars=())))
    assert "snapshot.source" in _errors(replace(t, snapshot=replace(t.snapshot, source="")))
    assert "evidence[0].source" in _errors(replace(t, evidence=(replace(t.evidence[0], source=""),)))
    assert "evidence[0].as_of" in _errors(replace(t, evidence=(replace(t.evidence[0], as_of=None),)))
    assert "rationale" in _errors(replace(t, prediction=pred(rationale="  ")))
    assert "failure_condition" in _errors(replace(t, prediction=pred(failure_condition="")))
    bad_bar = (Bar(date(2024, 1, 5), 100.0, 99.0, 101.0, 100.0, 1),)          # high < low
    assert "snapshot.bars" in _errors(replace(t, snapshot=replace(t.snapshot, bars=bad_bar)))


def test_all_errors_are_reported_together():
    t = make_thesis(ticker="", prediction=pred(invalidation=120.0, target=90.0))
    with pytest.raises(ThesisValidationError) as ei:
        validate_thesis(t)
    assert len(ei.value.errors) >= 3


# ------------------------------------------------------------------ resolution (tests 4–11)

def test_4_target_before_stop():
    bars = flat_bars()
    bars[1] = bar(WINDOW[1], 101.0, 111.0, 100.0, 109.0)          # target touched on 2024-01-09
    bars[2] = bar(WINDOW[2], 100.0, 101.0, 90.0, 92.0)            # stop later: must not matter
    o = resolve(make_thesis(), bars, SCHEDULE)
    assert o.status is OutcomeStatus.TARGET_HIT and o.resolving_session == WINDOW[1]
    assert o.exit_price == 110.0 and o.realized_r == pytest.approx(2.0) and not o.gap_open
    assert o.resolving_bar_close_utc == utc(2024, 1, 9, 21, 0) and o.bars_evaluated == 2


def test_5_stop_before_target():
    bars = flat_bars()
    bars[0] = bar(WINDOW[0], 99.0, 100.0, 94.0, 96.0)
    bars[3] = bar(WINDOW[3], 100.0, 115.0, 99.0, 112.0)
    o = resolve(make_thesis(), bars, SCHEDULE)
    assert o.status is OutcomeStatus.INVALIDATED and o.resolving_session == WINDOW[0]
    assert o.exit_price == 95.0 and o.realized_r == pytest.approx(-1.0)


def test_gap_open_through_stop_uses_open_price():
    bars = flat_bars()
    bars[0] = bar(WINDOW[0], 93.0, 112.0, 92.0, 111.0)            # opens below stop, later trades above target
    o = resolve(make_thesis(), bars, SCHEDULE)
    assert o.status is OutcomeStatus.INVALIDATED and o.gap_open and o.exit_price == 93.0
    assert o.realized_r == pytest.approx(-1.4)


def test_6_expiry_without_target_or_stop():
    o = resolve(make_thesis(), flat_bars(), SCHEDULE)
    assert o.status is OutcomeStatus.EXPIRED and o.resolving_session == WINDOW[-1]
    assert o.exit_price == 101.0 and o.realized_r == pytest.approx(0.2) and o.bars_evaluated == 5
    assert o.mfe_r == pytest.approx(0.4) and o.mae_r == pytest.approx(0.4)


def test_7_same_candle_target_and_stop_is_ambiguous_not_guessed():
    bars = flat_bars()
    bars[2] = bar(WINDOW[2], 100.0, 111.0, 94.0, 100.0)
    o = resolve(make_thesis(), bars, SCHEDULE)
    assert o.status is OutcomeStatus.AMBIGUOUS and o.resolving_session == WINDOW[2]
    assert o.exit_price is None and o.realized_r is None


def test_8_missing_bar_inside_horizon_is_not_a_loss():
    bars = [b for b in flat_bars() if b.session != WINDOW[1]]
    o = resolve(make_thesis(), bars, SCHEDULE)
    assert o.status is OutcomeStatus.MISSING_DATA and o.missing_sessions == (WINDOW[1],)
    assert o.realized_r is None and o.exit_price is None


def test_8_missing_bar_after_resolution_does_not_matter():
    bars = flat_bars()
    bars[0] = bar(WINDOW[0], 100.0, 111.0, 99.0, 110.0)
    bars = [b for b in bars if b.session != WINDOW[3]]
    assert resolve(make_thesis(), bars, SCHEDULE).status is OutcomeStatus.TARGET_HIT


def test_8_series_ending_early_is_insufficient_not_expired():
    o = resolve(make_thesis(), flat_bars()[:3], SCHEDULE)
    assert o.status is OutcomeStatus.INSUFFICIENT_DATA and o.missing_sessions == tuple(WINDOW[3:])
    assert o.realized_r is None


def test_9_empty_bar_series():
    o = resolve(make_thesis(), [], SCHEDULE)
    assert o.status is OutcomeStatus.INSUFFICIENT_DATA and o.bars_evaluated == 0 and o.mfe_r is None


def test_10_bars_before_creation_are_ignored():
    before = [bar(WEEKDAYS[3], 100.0, 120.0, 80.0, 100.0)]        # 2024-01-05 session closed before created_at
    o = resolve(make_thesis(), before + flat_bars(), SCHEDULE)
    assert o.status is OutcomeStatus.EXPIRED and o.ignored_before == 1


def test_10_session_open_before_creation_is_excluded():
    t = make_thesis(created_at=utc(2024, 1, 8, 15, 0))             # created during the 2024-01-08 session
    bars = flat_bars()
    bars[0] = bar(WINDOW[0], 100.0, 120.0, 80.0, 100.0)            # that session must not be used
    o = resolve(t, bars, SCHEDULE)
    assert o.status is OutcomeStatus.EXPIRED and o.ignored_before == 1 and o.bars_evaluated == 4


def test_11_bars_after_expiry_are_ignored():
    after = [bar(WEEKDAYS[9], 100.0, 130.0, 70.0, 100.0)]         # 2024-01-16, after expires_at
    o = resolve(make_thesis(), flat_bars() + after, SCHEDULE)
    assert o.status is OutcomeStatus.EXPIRED and o.ignored_after == 1 and o.resolving_session == WINDOW[-1]


def test_bar_series_errors_are_explicit():
    with pytest.raises(ResolutionInputError):
        resolve(make_thesis(), list(reversed(flat_bars())), SCHEDULE)                  # not chronological
    with pytest.raises(ResolutionInputError):
        resolve(make_thesis(), flat_bars() + [flat_bars()[0]], SCHEDULE)               # duplicate session
    with pytest.raises(ResolutionInputError):
        resolve(make_thesis(), [bar(date(2024, 1, 13), 100, 101, 99, 100)], SCHEDULE)  # not a session
    with pytest.raises(ResolutionInputError):
        resolve(make_thesis(), [bar(WINDOW[0], 100, 99, 101, 100)], SCHEDULE)          # high < low
    with pytest.raises(ResolutionInputError):
        resolve(make_thesis(), flat_bars(), SCHEDULE[:6])                               # schedule misses horizon
    with pytest.raises(ThesisValidationError):
        resolve(make_thesis(ticker=""), flat_bars(), SCHEDULE)                          # invalid thesis


def test_resolution_is_deterministic():
    bars = flat_bars()
    a, b = resolve(make_thesis(), bars, SCHEDULE), resolve(make_thesis(), list(bars), SCHEDULE)
    assert a == b and canonical_bytes(a) == canonical_bytes(b)


# ------------------------------------------------------------------ canonical serialization and hashing (12–14)

def test_12_canonical_serialization_is_deterministic():
    t = make_thesis()
    c = canonical_bytes(t)
    assert c == canonical_bytes(make_thesis())
    assert b": " not in c and b"\n" not in c                       # compact separators
    assert b'"created_at":"2024-01-05T21:30:00.000000Z"' in c


def test_12_equivalent_representations_hash_identically():
    t = make_thesis()
    other_tz = timezone(timedelta(hours=-5))
    same_instant = replace(t, created_at=datetime(2024, 1, 5, 16, 30, tzinfo=other_tz))
    int_prices = replace(t, prediction=pred(entry_reference=100, invalidation=95, target=110, expected_rr=2))
    reordered = replace(t, evidence=tuple(reversed(t.evidence)))
    assert thesis_sha256(same_instant) == thesis_sha256(t)
    assert thesis_sha256(int_prices) == thesis_sha256(t)
    assert thesis_sha256(reordered) == thesis_sha256(t)


def test_13_same_thesis_same_sha256():
    assert thesis_sha256(make_thesis()) == thesis_sha256(make_thesis())
    assert seal_thesis(make_thesis()).sha256 == seal_thesis(make_thesis()).sha256


@pytest.mark.parametrize("over", [
    {"prediction": None}, {"expires_at": utc(2024, 1, 11, 21, 0)}, {"thesis_version": 2}, {"evidence": None},
])
def test_14_meaningful_change_changes_sha256(over):
    t = make_thesis()
    if "prediction" in over:
        over = {"prediction": pred(target=112.0, expected_rr=2.4)}
    if "evidence" in over:
        over = {"evidence": (replace(t.evidence[0], value=2.6),) + t.evidence[1:]}
    assert thesis_sha256(replace(t, **over)) != thesis_sha256(t)


def test_integrity_verification_detects_modification():
    rec = seal_thesis(make_thesis())
    verify_record(rec)                                             # does not raise
    tampered = replace(rec, thesis=replace(rec.thesis, prediction=pred(target=112.0, expected_rr=2.4)))
    with pytest.raises(IntegrityError):
        verify_record(tampered)


def test_non_finite_numbers_cannot_be_serialized():
    with pytest.raises(ValueError):
        canonical_bytes({"x": float("nan")})


# ------------------------------------------------------------------ evaluation

def test_evaluation_counts_and_r_metrics():
    t = make_thesis()
    hit = flat_bars()
    hit[0] = bar(WINDOW[0], 100.0, 111.0, 99.0, 110.0)
    stop = flat_bars()
    stop[0] = bar(WINDOW[0], 100.0, 101.0, 94.0, 96.0)
    amb = flat_bars()
    amb[0] = bar(WINDOW[0], 100.0, 111.0, 94.0, 100.0)
    ids = ["0190f2a4-6c1e-7a3b-9d2e-4f5a6b7c8d9" + c for c in "abcd"]
    outs = [resolve(replace(t, thesis_id=i), b, SCHEDULE)
            for i, b in zip(ids, (hit, stop, flat_bars(), amb))]
    ev = evaluate(outs)
    assert ev.n_total == 4 and ev.n_scored == 3 and ev.n_ambiguous == 1
    assert ev.mean_r == pytest.approx((2.0 - 1.0 + 0.2) / 3) and ev.median_r == pytest.approx(0.2)
    assert ev.win_rate == pytest.approx(2 / 3) and ev.target_hit_rate == pytest.approx(1 / 3)
    assert evaluate(list(reversed(outs))) == ev
    with pytest.raises(ValueError):
        evaluate(outs + outs[:1])                                   # duplicate thesis


# ------------------------------------------------------------------ calendar helper (local rules, no network)

def test_xnys_schedule_holidays_and_early_close():
    s = xnys_schedule(date(2024, 11, 27), date(2024, 12, 2))
    assert [x.session for x in s] == [date(2024, 11, 27), date(2024, 11, 29), date(2024, 12, 2)]
    assert s[1].close_utc == utc(2024, 11, 29, 18, 0)            # day after Thanksgiving: 13:00 ET close
    assert s[0].open_utc == utc(2024, 11, 27, 14, 30)
