"""thesis/replay.py: single-ticker HISTORICAL REPLAY experiment (infrastructure validation, not a strategy).

historical bars (already retrieved, e.g. by data/alpaca_history.py at research time)
 -> price_series_as_of(market_time): only bars that CLOSED by market_time; missing sessions recomputed
 -> MarketInputSnapshot (created_at = market_time) validated in InputMode.HISTORICAL_REPLAY with research_time
 -> ReplayContext (market_time vs research_time, outcome window, RECONSTRUCTED label, limitations), hashed
 -> deterministic FIXTURE thesis (LONG, entry = last close, invalidation = entry - 1*ATR, target = entry + 2*ATR,
    expiry = close of the Nth session opening after market_time). The rule exists only to exercise the pipeline; it
    is not a trading strategy and its results are not performance evidence.
 -> journal THESIS_CREATED (schema 1.1, carries the replay context)
 -> resolver over bars of sessions opening after market_time and closing by expiry
 -> journal OUTCOME_RESOLVED
 -> ReplayResult (no aggregation)

research_time is read once from the injected clock before anything is built; it bounds retrieval timestamps only and
is never used as market_time. No network I/O happens here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from thesis.calendar import xnys_schedule
from thesis.canonical import thesis_sha256
from thesis.journal import ThesisJournal
from thesis.market_input import (DataQuality, FundamentalBlock, InputMode, MarketInputRecord, MarketInputSnapshot,
                                 PriceSeries,
                                 ShariaEvidence, assess_market_input, build_market_input, build_price_series,
                                 market_input_reference, seal_market_input)
from thesis.model import (ASSET_TYPE_US_EQUITY, SCHEMA_VERSION, TIMEFRAME_1D, AgentInfo, Direction, Evidence,
                          InputSnapshot, Outcome, OutcomeStatus, Prediction, Thesis)
from thesis.replay_context import (DEFAULT_LIMITATIONS, HISTORICAL_REPLAY, RECONSTRUCTED, REPLAY_SCHEMA_VERSION,
                                   ReplayContext, check_thesis_against_context, replay_context_sha256,
                                   replay_reference, validate_replay_context)
from thesis.resolver import resolve
from thesis.validation import seal_thesis

NEW_YORK = ZoneInfo("America/New_York")
FIXTURE_AGENT = AgentInfo(name="historical-replay-pipeline-fixture", version="1", model=None)
FIXTURE_RISK_ATR, FIXTURE_TARGET_ATR = 1.0, 2.0


class ReplayError(ValueError):
    pass


@dataclass(frozen=True)
class ReplayIds:
    """Intentionally unique identifiers (everything else in a replay is derived deterministically)."""
    replay_id: str
    snapshot_id: str
    thesis_id: str
    thesis_event_id: str
    outcome_event_id: str


@dataclass(frozen=True)
class ReplayResult:
    thesis_id: str
    replay_mode: str
    historical_data_mode: str
    market_time: datetime
    research_time: datetime
    data_as_of: datetime
    outcome: Outcome
    outcome_status: OutcomeStatus
    realized_r: float | None
    resolving_bar_close_utc: datetime | None
    resolved_at: datetime
    data_quality: DataQuality
    snapshot_sha256: str
    replay_context_sha256: str
    thesis_sha256: str
    limitations: tuple[str, ...]
    snapshot: MarketInputSnapshot      # the exact point-in-time evidence (for audit)
    thesis: Thesis
    context: ReplayContext | None = None
    split_normalizations: tuple = ()   # thesis.splits.SplitNormalization per normalized symbol (empty: raw replay)
    outcome_basis: object = None       # thesis.splits.OutcomeBasisRecord (split mode only)


def price_series_as_of(series: PriceSeries, market_time: datetime) -> PriceSeries:
    """The part of a retrieved series that was observable at market_time: bars whose session CLOSED by market_time.
    Coverage and missing sessions are recomputed for the truncated window; fetched_at (research-time retrieval) is
    kept as it is - it is never back-dated."""
    day = market_time.astimezone(NEW_YORK).date()
    expected = tuple(s.session for s in xnys_schedule(series.coverage_start, min(day, series.coverage_end))
                     if s.close_utc <= market_time)
    if not expected:
        raise ReplayError("no session of the series closed by market_time")
    bars = tuple(b for b in series.bars if b.close_utc <= market_time)
    return build_price_series(symbol=series.symbol, source=series.source, adjustment=series.adjustment,
                              fetched_at=series.fetched_at, bars=bars, expected_sessions=expected)


def fixture_expiry(market_time: datetime, horizon_sessions: int) -> datetime:
    if horizon_sessions < 1:
        raise ReplayError("horizon_sessions must be >= 1")
    day = market_time.astimezone(NEW_YORK).date()
    after = [s for s in xnys_schedule(day, day + timedelta(days=7 + 2 * horizon_sessions))
             if s.open_utc > market_time]
    return after[horizon_sessions - 1].close_utc


def fixture_thesis(*, thesis_id: str, market_time: datetime, expires_at: datetime, record: MarketInputRecord,
                   context: ReplayContext, extra_evidence: tuple[Evidence, ...] = ()) -> Thesis:
    s = record.snapshot
    atr = next((t for t in s.technical if t.subject == s.ticker and t.name == "ATR"), None)
    if atr is None or atr.value is None:
        raise ReplayError("fixture needs a COMPLETE/PARTIAL ATR value in the snapshot")
    last = s.price.bars[-1]
    entry = last.bar.close
    prediction = Prediction(
        direction=Direction.LONG, entry_reference=entry, invalidation=entry - FIXTURE_RISK_ATR * atr.value,
        target=entry + FIXTURE_TARGET_ATR * atr.value, expected_rr=FIXTURE_TARGET_ATR / FIXTURE_RISK_ATR,
        confidence=None,
        rationale="PIPELINE FIXTURE, not a strategy: levels are last close -/+ ATR multiples to exercise replay.",
        failure_condition="A daily trade at or below the invalidation level before expiry.")
    evidence = (market_input_reference(record), replay_reference(context),
                Evidence(kind="indicator", name="ATR", value=atr.value, source=atr.method, as_of=atr.available_at,
                         note=f"params={dict(atr.params)}")) + tuple(extra_evidence)
    snap = InputSnapshot(ticker=s.ticker, timeframe=TIMEFRAME_1D, source=s.price.source, adjustment=s.price.adjustment,
                         data_as_of=s.data_as_of, bars=tuple(b.bar for b in s.price.bars))
    return Thesis(thesis_id=thesis_id, schema_version=SCHEMA_VERSION, thesis_version=1, ticker=s.ticker,
                  asset_type=ASSET_TYPE_US_EQUITY, timeframe=TIMEFRAME_1D, created_at=market_time,
                  expires_at=expires_at, snapshot=snap, evidence=evidence, prediction=prediction, agent=FIXTURE_AGENT)


def run_replay(*, journal: ThesisJournal, ids: ReplayIds, market_time: datetime, price: PriceSeries,
               benchmarks: tuple[PriceSeries, ...], fundamentals: FundamentalBlock, sharia: ShariaEvidence,
               horizon_sessions: int, research_clock: Callable[[], datetime],
               artifact_store=None, splits=None) -> ReplayResult:
    """artifact_store (thesis.artifacts.ArtifactStore, optional): when given, context/snapshot/thesis are persisted
    before THESIS_CREATED and the outcome before OUTCOME_RESOLVED, so journal references never dangle.

    splits (thesis.splits.SplitInputs, optional): when given, the ticker and benchmark series observable at
    market_time are split-normalized "as of market_time" (only splits with ex_date <= market_time) before any
    technical evidence or level is computed; a consistency-guard FAIL refuses the replay (ReplayError). The
    resolver still reads the raw future bars (no split handling inside the outcome window yet)."""
    if not isinstance(market_time, datetime) or market_time.tzinfo is None:
        raise ReplayError("market_time must be timezone-aware")
    research_time = research_clock()
    if research_time.tzinfo is None or research_time < market_time:
        raise ReplayError("research_time must be timezone-aware and not before market_time")

    # 1) point-in-time snapshot at market_time (retrieval bounded by research_time)
    pit_price = price_series_as_of(price, market_time)
    pit_bench = tuple(price_series_as_of(b, market_time) for b in benchmarks)
    split_records: tuple = ()
    split_refs: tuple[Evidence, ...] = ()
    limitations = DEFAULT_LIMITATIONS
    if splits is not None:
        from thesis.splits import (GUARD_PASS, LIMITATION, SPLIT_SCHEMA_VERSION, SplitInputError,
                                   build_split_normalization)
        built = []
        try:
            for series in (pit_price,) + pit_bench:
                built.append(build_split_normalization(series, splits, market_time=market_time,
                                                       research_time=research_time))
        except SplitInputError as exc:
            raise ReplayError(f"split normalization refused: {exc}") from exc
        failed = [(r.symbol, r.guard) for r, _ in built if r.guard.status != GUARD_PASS]
        if failed:
            raise ReplayError(f"split consistency guard FAIL: {failed}")
        split_records = tuple(r for r, _ in built)
        pit_price, pit_bench = built[0][1], tuple(n for _, n in built[1:])
        from thesis.canonical import sha256_hex as _sha
        split_refs = tuple(Evidence(kind="split_normalization", name=f"split_normalization_sha256:{r.symbol}",
                                    value=_sha(r), source=SPLIT_SCHEMA_VERSION, as_of=market_time,
                                    note=f"applied={len(r.applied)} excluded_after_market_time="
                                         f"{len(r.excluded_after_market_time)}") for r in split_records)
        from thesis.splits import (OUTCOME_BASIS_SCHEMA_VERSION, OUTCOME_POLICY_KIND, OUTCOME_POLICY_NAME,
                                   OUTCOME_POLICY_TEXT, OUTCOME_POLICY_VALUE)
        if splits.identity_review is not None:          # committed identity reviews were needed: provenance link
            from thesis.ca_review import CA_REVIEW_EVIDENCE_KIND, CA_REVIEW_SCHEMA_VERSION
            rv = splits.identity_review
            split_refs = split_refs + (Evidence(
                kind=CA_REVIEW_EVIDENCE_KIND, name="ca_identity_review_sha256", value=_sha(rv),
                source=CA_REVIEW_SCHEMA_VERSION, as_of=market_time,
                note=f"ca_snapshot_sha256={rv.snapshot_sha256}; reviewed_items={len(rv.items)}; records="
                     + ",".join(sorted(i.review_record_id or "-" for i in rv.items))),)
        split_refs = split_refs + (Evidence(kind=OUTCOME_POLICY_KIND, name=OUTCOME_POLICY_NAME,
                                            value=OUTCOME_POLICY_VALUE, source=OUTCOME_BASIS_SCHEMA_VERSION,
                                            as_of=market_time, note=OUTCOME_POLICY_TEXT),)
        limitations = tuple(x for x in DEFAULT_LIMITATIONS if not x.startswith("corporate actions are not applied"))             + (f"split-normalized as of market_time: {LIMITATION}",
               "dividends and other corporate actions are not applied",
               f"outcome-window policy: {OUTCOME_POLICY_TEXT}")
    snap = build_market_input(snapshot_id=ids.snapshot_id, ticker=price.symbol, created_at=market_time,
                              price=pit_price, benchmarks=pit_bench, fundamentals=fundamentals, sharia=sharia,
                              mode=InputMode.HISTORICAL_REPLAY, research_time=research_time)
    record = seal_market_input(snap, mode=InputMode.HISTORICAL_REPLAY, research_time=research_time)
    quality = assess_market_input(snap, mode=InputMode.HISTORICAL_REPLAY, research_time=research_time).overall

    # 2) replay context and fixture thesis
    expires_at = fixture_expiry(market_time, horizon_sessions)
    context = ReplayContext(replay_id=ids.replay_id, schema_version=REPLAY_SCHEMA_VERSION, mode=HISTORICAL_REPLAY,
                            historical_data_mode=RECONSTRUCTED, market_time=market_time, research_time=research_time,
                            data_as_of=snap.data_as_of, outcome_window_start=market_time,
                            outcome_window_end=expires_at, ticker=price.symbol, snapshot_sha256=record.sha256,
                            data_source=price.source, limitations=limitations)
    validate_replay_context(context)
    thesis = fixture_thesis(thesis_id=ids.thesis_id, market_time=market_time, expires_at=expires_at, record=record,
                            context=context, extra_evidence=split_refs)
    problems = check_thesis_against_context(thesis, context)
    if problems:
        raise ReplayError("; ".join(problems))
    sealed = seal_thesis(thesis)
    if artifact_store is not None:
        from thesis.artifacts import persist_replay_artifacts
        for r in split_records:
            artifact_store.put(r)
        if splits is not None and splits.identity_review is not None:
            artifact_store.put(splits.ca_snapshot)
            artifact_store.put(splits.identity_review)
        persist_replay_artifacts(artifact_store, context=context, snapshot=snap, thesis=thesis)
    journal.append_thesis(sealed, event_id=ids.thesis_event_id, replay_context=context)

    # 3) outcome from bars strictly after market_time, within the expiry window
    first_day = market_time.astimezone(NEW_YORK).date()
    last_day = expires_at.astimezone(NEW_YORK).date()
    schedule = xnys_schedule(first_day, last_day)
    window_days = {s.session for s in schedule}
    # Price-basis invariant: the resolver only receives bars on the thesis market-time basis. The existing split guard
    # runs over the RAW outcome window (session before the first outcome session .. expiry): every split with ex_date
    # in (market_time, expiry] must match its observed jump and no unexplained scale change may remain; otherwise the
    # replay fails explicitly instead of resolving mixed-basis bars (raw replays included).
    from thesis.splits import (GUARD_PASS as _GUARD_PASS, build_outcome_basis, check_split_consistency,
                               outcome_window_events, to_market_time_basis)
    guard_sched = xnys_schedule(first_day - timedelta(days=10), last_day)
    first_idx = next(i for i, s in enumerate(guard_sched) if s.open_utc > market_time)
    guard_sessions = tuple(s.session for s in guard_sched[max(first_idx - 1, 0):])
    guard_set = set(guard_sessions)
    raw_window = build_price_series(symbol=price.symbol, source=price.source, adjustment=price.adjustment,
                                    fetched_at=price.fetched_at,
                                    bars=tuple(b for b in price.bars if b.bar.session in guard_set),
                                    expected_sessions=guard_sessions)
    window_events = (outcome_window_events(splits.events_for(price.symbol), market_time, expires_at)
                     if splits is not None else ())
    window_guard = check_split_consistency(raw_window, window_events)
    if window_guard.status != _GUARD_PASS:
        raise ReplayError(f"outcome-window price-basis guard FAIL; the resolver would compare mixed-basis bars and "
                          f"thesis levels: {window_guard}")
    future = [b.bar for b in price.bars if b.bar.session in window_days]
    if window_events:
        future = list(to_market_time_basis(future, window_events)[0])
    outcome = resolve(thesis, future, schedule)
    outcome_basis = None
    if splits is not None:
        from thesis.canonical import sha256_hex as _sha256
        outcome_basis = build_outcome_basis(raw_window=raw_window, window_events=window_events,
                                            market_time=market_time, expires_at=expires_at,
                                            thesis_sha256=thesis_sha256(thesis), outcome_sha256=_sha256(outcome),
                                            guard=window_guard)
    resolved_at = research_clock()
    if artifact_store is not None:
        if outcome_basis is not None:
            artifact_store.put(outcome_basis)
        artifact_store.put(outcome)
    journal.append_outcome(outcome, resolved_at=resolved_at, event_id=ids.outcome_event_id)

    return ReplayResult(
        thesis_id=thesis.thesis_id, replay_mode=HISTORICAL_REPLAY, historical_data_mode=RECONSTRUCTED,
        market_time=market_time, research_time=research_time, data_as_of=snap.data_as_of, outcome=outcome,
        outcome_status=outcome.status, realized_r=outcome.realized_r,
        resolving_bar_close_utc=outcome.resolving_bar_close_utc, resolved_at=resolved_at, data_quality=quality,
        snapshot_sha256=record.sha256, replay_context_sha256=replay_context_sha256(context),
        thesis_sha256=thesis_sha256(thesis), limitations=context.limitations, snapshot=snap, thesis=thesis, context=context,
        split_normalizations=split_records, outcome_basis=outcome_basis)
