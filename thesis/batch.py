"""thesis/batch.py: deterministic batch HISTORICAL REPLAY — a PIPELINE VALIDATION EXPERIMENT, not a strategy test.

Measures the replay infrastructure (coverage, data quality, missing-data / ambiguity / resolution rates, artifact
integrity) over an explicit ticker x market_time grid. The fixture thesis (thesis/replay.py) exists only to exercise
the pipeline; any R, hit rate or invalidation rate in the report describes the fixture's mechanics, not an edge.

Flow:
  ExperimentManifest (immutable, canonical, SHA-256) -> write_manifest (write-once, read-only file)
  run_batch(manifest_path, expected_manifest_sha256, out_dir, inputs, research_clock):
    verify manifest bytes/hash/validation -> refuse otherwise (nothing runs)
    for ticker in universe (sorted), for market_time in market_times (sorted), sequentially:
        re-verify the manifest file (changed -> abort)
        replay ids = UUIDv5(manifest sha, ticker, market_time, role)    (stable across runs)
        run_replay(... artifact_store) -> verify_replay_bundle(...)
        any exception -> classification ERROR with category + stage (the batch continues)
    semantic result (classification, R, sessions, data quality)  == deterministic for the same manifest + data
    execution metadata (research_time, hashes, durations, messages) kept separately
  writes <out>/semantic_result.json and <out>/execution_metadata.json (canonical, write-once)

No parallelism (ArtifactStore and the journal assume one writer; ordering must be deterministic). No network I/O:
market data come from the injected BatchInputs (e.g. data/alpaca_history.py results).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from typing import Any, Callable
import uuid
from zoneinfo import ZoneInfo

from config.day_universe import MARKET_BENCHMARK_SYMBOLS
from thesis.artifacts import (ArtifactError, ArtifactStore, BundleConsistencyError, verify_replay_bundle)
from thesis.calendar import xnys_schedule
from thesis.canonical import canonical_bytes, sha256_hex
from thesis.evaluation import evaluate
from thesis.journal import ThesisJournal
from thesis.market_input import (DataQuality, FundamentalBlock, InputMode, MarketInputError, PriceSeries,
                                 ShariaEvidence, assess_market_input)
from thesis.model import Outcome, OutcomeStatus
from thesis.replay import (FIXTURE_AGENT, FIXTURE_RISK_ATR, FIXTURE_TARGET_ATR, ReplayError, ReplayIds, run_replay)
from thesis.replay_context import HISTORICAL_REPLAY, RECONSTRUCTED
from thesis.serde import _date, _dt, _int, _list, _str
from thesis.validation import TICKER_RE

NEW_YORK = ZoneInfo("America/New_York")
MANIFEST_SCHEMA_VERSION = "replay-batch-manifest/1.0"
# 1.1 = 1.0 + price basis (adjustment_basis, corporate_action_source, corporate_action_data_quality). 1.0 manifests
# keep their exact fields, canonical bytes and SHA-256 (they are never rewritten); 1.1 is produced only when the price
# basis is declared. Canonical serialization includes every dataclass field, so the new fields enter the hash.
MANIFEST_SCHEMA_VERSION_V11 = "replay-batch-manifest/1.1"
RESULT_SCHEMA_VERSION = "replay-batch-result/1.0"
PURPOSE = "PIPELINE_VALIDATION_EXPERIMENT"
TITLE = "PIPELINE VALIDATION EXPERIMENT — historical replay infrastructure, NOT strategy performance"
DISCLAIMER = ("The fixture thesis (entry = last close, invalidation = entry - 1xATR(14), target = entry + 2xATR(14)) "
              "only exercises the pipeline. Its R, hit and invalidation rates are fixture mechanics on "
              "reconstructed data and must not be read as a trading edge or strategy performance.")
FIXTURE_RULE = (f"{FIXTURE_AGENT.name}/{FIXTURE_AGENT.version}: entry=last_close; "
                f"invalidation=entry-{FIXTURE_RISK_ATR}*ATR(14); target=entry+{FIXTURE_TARGET_ATR}*ATR(14); LONG")
EXPIRY_RULE = "expires at the close of the Nth XNYS session that opens after market_time (N = horizon_sessions)"
ERROR = "ERROR"
CLASSIFICATIONS = tuple(s.value for s in OutcomeStatus) + (ERROR,)
_ID_NAMESPACE = uuid.UUID("0f5a5c4e-8f0b-4b8e-9d55-3c1a6d2e7b90")


class ManifestError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = tuple(errors)
        super().__init__("invalid experiment manifest: " + "; ".join(errors))


class ManifestIntegrityError(RuntimeError):
    """The manifest file is missing, changed, or does not hash to the expected SHA-256."""


# ------------------------------------------------------------------ manifest

@dataclass(frozen=True)
class ExperimentManifest:
    experiment_id: str
    schema_version: str
    purpose: str                       # PIPELINE_VALIDATION_EXPERIMENT
    universe: tuple[str, ...]          # sorted, unique
    benchmarks: tuple[str, ...]        # sorted, unique, subset of config.day_universe.MARKET_BENCHMARK_SYMBOLS
    market_times: tuple[datetime, ...]  # sorted by instant, unique, aware
    replay_mode: str                   # HISTORICAL_REPLAY
    historical_data_mode: str          # reconstructed_from_current_historical_dataset
    horizon_sessions: int
    expiry_rule: str
    fixture_rule: str
    data_source: str                   # PriceSeries.source every retrieved series must carry
    history_start: date                # PriceSeries.coverage_start every retrieved series must carry
    created_at: datetime


@dataclass(frozen=True)
class ExperimentManifestV11(ExperimentManifest):
    """Manifest 1.1: the price basis is part of the experiment identity."""
    adjustment_basis: str                     # "raw" | thesis.model.SPLIT_ADJUSTED_AS_OF_MARKET_TIME
    corporate_action_source: str | None       # e.g. data/alpaca_corporate_actions.py::SOURCE; None for "raw"
    corporate_action_data_quality: str | None  # acquisition/v2/contract.py::CA_DATA_QUALITY value; None for "raw"


def _price_basis_errors(m: "ExperimentManifestV11") -> list[str]:
    from acquisition.v2.contract import CA_DATA_QUALITY
    from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
    e = []
    if m.adjustment_basis not in ("raw", SPLIT_ADJUSTED_AS_OF_MARKET_TIME):
        e.append(f"adjustment_basis must be 'raw' or {SPLIT_ADJUSTED_AS_OF_MARKET_TIME!r}")
    elif m.adjustment_basis == "raw":
        if m.corporate_action_source is not None or m.corporate_action_data_quality is not None:
            e.append("a 'raw' adjustment_basis uses no corporate actions (source/data_quality must be None)")
    else:
        if not isinstance(m.corporate_action_source, str) or not m.corporate_action_source.strip():
            e.append("corporate_action_source is required for split normalization")
        if m.corporate_action_data_quality not in CA_DATA_QUALITY:
            e.append(f"corporate_action_data_quality must be one of {CA_DATA_QUALITY}")
        elif isinstance(m.corporate_action_source, str) and \
                f"data_quality={m.corporate_action_data_quality}" not in m.corporate_action_source:
            e.append("corporate_action_source does not carry the declared data_quality")
    return e


def _session_containing(t: datetime):
    d = t.astimezone(NEW_YORK).date()
    for s in xnys_schedule(d - timedelta(days=1), d + timedelta(days=1)):
        if s.open_utc <= t < s.close_utc:
            return s
    return None


def validate_manifest(m: ExperimentManifest) -> None:
    e: list[str] = []
    if not isinstance(m, ExperimentManifest):
        raise ManifestError(["object is not an ExperimentManifest"])
    try:
        if str(uuid.UUID(m.experiment_id)) != m.experiment_id:
            e.append("experiment_id must be a canonical lowercase UUID")
    except (ValueError, TypeError, AttributeError):
        e.append("experiment_id must be a UUID string")
    want_schema = MANIFEST_SCHEMA_VERSION_V11 if isinstance(m, ExperimentManifestV11) else MANIFEST_SCHEMA_VERSION
    if m.schema_version != want_schema:
        e.append(f"schema_version must be {want_schema}")
    if isinstance(m, ExperimentManifestV11):
        e.extend(_price_basis_errors(m))
    if m.purpose != PURPOSE:
        e.append(f"purpose must be {PURPOSE}")
    if m.replay_mode != HISTORICAL_REPLAY:
        e.append(f"replay_mode must be {HISTORICAL_REPLAY}")
    if m.historical_data_mode != RECONSTRUCTED:
        e.append(f"historical_data_mode must be {RECONSTRUCTED!r}")
    if m.expiry_rule != EXPIRY_RULE or m.fixture_rule != FIXTURE_RULE:
        e.append("expiry_rule / fixture_rule must be the implemented rules (they are not configurable)")
    if not isinstance(m.horizon_sessions, int) or isinstance(m.horizon_sessions, bool) or not 1 <= m.horizon_sessions <= 60:
        e.append("horizon_sessions must be an integer in 1..60")
    if not isinstance(m.data_source, str) or not m.data_source.strip():
        e.append("data_source is required")
    if not isinstance(m.history_start, date) or isinstance(m.history_start, datetime):
        e.append("history_start must be a date")
    created_ok = isinstance(m.created_at, datetime) and m.created_at.tzinfo is not None
    if not created_ok:
        e.append("created_at must be a timezone-aware datetime")
    # universe
    u = m.universe
    if not isinstance(u, tuple) or not u:
        e.append("universe must be a non-empty tuple")
    else:
        bad = [t for t in u if not isinstance(t, str) or not TICKER_RE.match(t)]
        if bad:
            e.append(f"invalid ticker format: {bad}")
        if len(set(u)) != len(u):
            e.append(f"duplicate tickers: {sorted({t for t in u if u.count(t) > 1})}")
        elif not bad and list(u) != sorted(u):
            e.append("universe must be in sorted (canonical) order")
    b = m.benchmarks
    if not isinstance(b, tuple) or len(set(b)) != len(b) or list(b) != sorted(b) or \
            any(x not in MARKET_BENCHMARK_SYMBOLS for x in b):
        e.append(f"benchmarks must be a sorted, unique subset of {MARKET_BENCHMARK_SYMBOLS}")
    # market times
    mts = m.market_times
    if not isinstance(mts, tuple) or not mts:
        e.append("market_times must be a non-empty tuple")
    else:
        naive = [str(t) for t in mts if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None]
        if naive:
            e.append(f"market_times must be timezone-aware datetimes: {naive}")
        else:
            inst = [t.timestamp() for t in mts]
            if len(set(inst)) != len(inst):
                e.append("duplicate market_times (same instant)")
            elif inst != sorted(inst):
                e.append("market_times must be in ascending (canonical) order")
            for t in mts:
                if created_ok and t > m.created_at:
                    e.append(f"market_time {t.isoformat()} is after the manifest created_at (future)")
                if _session_containing(t) is not None:
                    e.append(f"market_time {t.isoformat()} lies inside an open XNYS session; replays use closed "
                             f"sessions only")
                if isinstance(m.history_start, date) and t.astimezone(NEW_YORK).date() <= m.history_start:
                    e.append(f"market_time {t.isoformat()} is not after history_start")
    if e:
        raise ManifestError(e)


def build_manifest(*, experiment_id: str, universe, market_times, horizon_sessions: int, data_source: str,
                   history_start: date, created_at: datetime, benchmarks=("SPY",), adjustment_basis: str | None = None,
                   corporate_action_source: str | None = None,
                   corporate_action_data_quality: str | None = None) -> ExperimentManifest:
    """Canonical ordering (sorted tickers, market times by instant). Duplicates and invalid values are rejected, not
    dropped or repaired. Without a declared adjustment_basis the 1.0 manifest is produced (unchanged); with one, the
    1.1 manifest carrying the price basis."""
    universe, market_times, benchmarks = tuple(universe), tuple(market_times), tuple(benchmarks)
    errs = []
    if len(set(universe)) != len(universe):
        errs.append(f"duplicate tickers: {sorted({t for t in universe if universe.count(t) > 1})}")
    try:
        if len({t.timestamp() for t in market_times}) != len(market_times):
            errs.append("duplicate market_times (same instant)")
        times = tuple(sorted(market_times, key=lambda t: t.timestamp()))
    except (AttributeError, TypeError):
        times = market_times
    if errs:
        raise ManifestError(errs)
    common = dict(
        experiment_id=experiment_id, purpose=PURPOSE,
        universe=tuple(sorted(universe)) if all(isinstance(t, str) for t in universe) else universe,
        benchmarks=tuple(sorted(benchmarks)), market_times=times, replay_mode=HISTORICAL_REPLAY,
        historical_data_mode=RECONSTRUCTED, horizon_sessions=horizon_sessions, expiry_rule=EXPIRY_RULE,
        fixture_rule=FIXTURE_RULE, data_source=data_source, history_start=history_start, created_at=created_at)
    if adjustment_basis is None and corporate_action_source is None and corporate_action_data_quality is None:
        m = ExperimentManifest(schema_version=MANIFEST_SCHEMA_VERSION, **common)
    else:
        m = ExperimentManifestV11(schema_version=MANIFEST_SCHEMA_VERSION_V11, adjustment_basis=adjustment_basis,
                                  corporate_action_source=corporate_action_source,
                                  corporate_action_data_quality=corporate_action_data_quality, **common)
    validate_manifest(m)
    return m


def manifest_sha256(m: ExperimentManifest) -> str:
    return sha256_hex(m)


def manifest_from_obj(o: Any) -> ExperimentManifest:
    """Strict decoding dispatched on schema_version: 1.0 -> ExperimentManifest, 1.1 -> ExperimentManifestV11."""
    if not isinstance(o, dict):
        raise ValueError("manifest is not an object")
    v11 = o.get("schema_version") == MANIFEST_SCHEMA_VERSION_V11
    cls = ExperimentManifestV11 if v11 else ExperimentManifest
    if set(o) != set(cls.__dataclass_fields__):
        raise ValueError("manifest fields missing or unexpected")
    extra = {}
    if v11:
        opt = lambda k: None if o[k] is None else _str(o[k], k)
        extra = {"adjustment_basis": _str(o["adjustment_basis"], "adjustment_basis"),
                 "corporate_action_source": opt("corporate_action_source"),
                 "corporate_action_data_quality": opt("corporate_action_data_quality")}
    return cls(**extra,
        experiment_id=_str(o["experiment_id"], "experiment_id"), schema_version=_str(o["schema_version"], "schema"),
        purpose=_str(o["purpose"], "purpose"),
        universe=tuple(_str(x, "universe[]") for x in _list(o["universe"], "universe")),
        benchmarks=tuple(_str(x, "benchmarks[]") for x in _list(o["benchmarks"], "benchmarks")),
        market_times=tuple(_dt(x, "market_times[]") for x in _list(o["market_times"], "market_times")),
        replay_mode=_str(o["replay_mode"], "replay_mode"),
        historical_data_mode=_str(o["historical_data_mode"], "historical_data_mode"),
        horizon_sessions=_int(o["horizon_sessions"], "horizon_sessions"), expiry_rule=_str(o["expiry_rule"], "x"),
        fixture_rule=_str(o["fixture_rule"], "fixture_rule"), data_source=_str(o["data_source"], "data_source"),
        history_start=_date(o["history_start"], "history_start"), created_at=_dt(o["created_at"], "created_at"))


def _write_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)


def write_manifest(m: ExperimentManifest, path: Path | str) -> str:
    """Validate and write the manifest once (canonical bytes, read-only). Returns its SHA-256."""
    validate_manifest(m)
    data = canonical_bytes(m)
    _write_once(Path(path), data)
    return hashlib.sha256(data).hexdigest()


def load_manifest(path: Path | str, expected_sha256: str) -> ExperimentManifest:
    p = Path(path)
    if not p.exists():
        raise ManifestIntegrityError(f"manifest {p} not found")
    data = p.read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if got != expected_sha256:
        raise ManifestIntegrityError(f"manifest hashes to {got}, expected {expected_sha256} (modified)")
    try:
        m = manifest_from_obj(json.loads(data.decode("utf-8")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ManifestIntegrityError(f"manifest is not decodable: {exc}") from exc
    if canonical_bytes(m) != data:
        raise ManifestIntegrityError("manifest is not in canonical form")
    validate_manifest(m)
    return m


# ------------------------------------------------------------------ inputs and records

@dataclass(frozen=True)
class BatchInputs:
    """Already-retrieved data. price_for(ticker) -> PriceSeries (retrieved at research time, e.g. via
    data/alpaca_history.py); fundamentals_for(ticker, market_time, research_time); sharia_for(ticker, market_time)."""
    price_for: Callable[[str], PriceSeries]
    benchmarks: tuple[PriceSeries, ...]
    fundamentals_for: Callable[[str, datetime, datetime], FundamentalBlock]
    sharia_for: Callable[[str, datetime], ShariaEvidence]
    splits: Any = None                 # thesis.splits.SplitInputs; None = raw replay (unchanged behaviour)


@dataclass(frozen=True)
class ReplaySemantic:
    """Deterministic for the same manifest + data, whatever the research clock."""
    ticker: str
    market_time: datetime
    classification: str               # an OutcomeStatus value or ERROR
    error_category: str | None
    error_stage: str | None
    error_type: str | None
    realized_r: float | None
    resolving_session: date | None
    bars_evaluated: int | None
    missing_sessions: tuple[date, ...]
    data_quality: str | None
    price_quality: str | None
    technical_quality: str | None
    levels_quality: str | None
    levels_count: int | None
    fundamentals_quality: str | None
    sharia_status: str | None
    verified: bool


@dataclass(frozen=True)
class ReplayExecution:
    """Execution metadata; varies with the research clock and the filesystem."""
    ticker: str
    market_time: datetime
    research_time: datetime | None
    thesis_id: str
    context_sha256: str | None
    snapshot_sha256: str | None
    thesis_sha256: str | None
    outcome_sha256: str | None
    artifacts_persisted: int
    duration_s: float
    error_message: str | None


@dataclass(frozen=True)
class BatchResult:
    manifest_sha256: str
    semantic: dict[str, Any]
    execution: dict[str, Any]
    replays: tuple[ReplaySemantic, ...]
    executions: tuple[ReplayExecution, ...]
    semantic_sha256: str


def replay_ids(manifest_sha: str, ticker: str, market_time: datetime) -> ReplayIds:
    key = f"{manifest_sha}|{ticker}|{market_time.astimezone(NEW_YORK).isoformat()}"
    mk = lambda role: str(uuid.uuid5(_ID_NAMESPACE, f"{key}|{role}"))
    return ReplayIds(replay_id=mk("replay"), snapshot_id=mk("snapshot"), thesis_id=mk("thesis"),
                     thesis_event_id=mk("thesis_event"), outcome_event_id=mk("outcome_event"))


class _FirstThen:
    """A research clock that returns a fixed first value, then delegates (run_replay reads it first)."""

    def __init__(self, first: datetime, clock: Callable[[], datetime]):
        self.first, self.clock, self.used = first, clock, False

    def __call__(self) -> datetime:
        if not self.used:
            self.used = True
            return self.first
        return self.clock()


def _category(exc: BaseException, stage: str) -> str:
    if isinstance(exc, BundleConsistencyError):
        return "REFERENCE_MISMATCH"
    if isinstance(exc, ArtifactError):
        return "ARTIFACT_INTEGRITY"
    if stage == "fetch":
        return "DATA_SOURCE"
    if isinstance(exc, (ReplayError, MarketInputError)):
        return "DATA_VALIDATION"
    return "UNEXPECTED"


# ------------------------------------------------------------------ batch

def run_batch(*, manifest_path: Path | str, expected_manifest_sha256: str, out_dir: Path | str, inputs: BatchInputs,
              research_clock: Callable[[], datetime]) -> BatchResult:
    manifest_path, out = Path(manifest_path), Path(out_dir)
    m = load_manifest(manifest_path, expected_manifest_sha256)          # invalid / changed -> nothing runs
    sha = expected_manifest_sha256
    if isinstance(m, ExperimentManifestV11):                       # declared price basis must match the inputs
        from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
        sp = inputs.splits
        if m.adjustment_basis == SPLIT_ADJUSTED_AS_OF_MARKET_TIME and (
                sp is None or getattr(sp, "source", None) != m.corporate_action_source):
            raise ManifestError([f"manifest declares {SPLIT_ADJUSTED_AS_OF_MARKET_TIME} from "
                                 f"{m.corporate_action_source!r}, but the split inputs do not match"])
        if m.adjustment_basis == "raw" and sp is not None:
            raise ManifestError(["manifest declares a raw price basis, but split inputs were supplied"])
    journal_path = out / "journal.jsonl"
    if journal_path.exists() and journal_path.stat().st_size:
        raise ManifestIntegrityError(f"{journal_path} already has events; an experiment output is write-once")
    journal = ThesisJournal(journal_path, clock=research_clock)
    store = ArtifactStore(out / "artifacts")
    bench_syms = tuple(sorted(b.symbol for b in inputs.benchmarks))
    if bench_syms != m.benchmarks:
        raise ManifestError([f"benchmark inputs {bench_syms} differ from manifest benchmarks {m.benchmarks}"])
    prices: dict[str, Any] = {}
    sems: list[ReplaySemantic] = []
    exes: list[ReplayExecution] = []
    research_start = None

    for ticker in m.universe:
        for mt in m.market_times:
            load_manifest(manifest_path, sha)                              # changed during execution -> abort
            ids = replay_ids(sha, ticker, mt)
            t0 = time.perf_counter()
            stage, rt, res, verified = "fetch", None, None, False
            try:
                if ticker not in prices:
                    try:
                        p = inputs.price_for(ticker)
                        if p.source != m.data_source or p.coverage_start != m.history_start or p.symbol != ticker:
                            raise ReplayError(f"retrieved series ({p.symbol}, {p.source}, {p.coverage_start}) does "
                                              f"not match the manifest data_source/history_start")
                        prices[ticker] = p
                    except Exception as exc:                               # noqa: BLE001 - recorded, never hidden
                        prices[ticker] = exc
                if isinstance(prices[ticker], BaseException):
                    raise prices[ticker]
                stage = "replay"
                rt = research_clock()
                research_start = research_start or rt
                if rt < m.created_at:
                    raise ReplayError("research_time is before the manifest created_at")
                res = run_replay(journal=journal, ids=ids, market_time=mt, price=prices[ticker],
                                 benchmarks=inputs.benchmarks, fundamentals=inputs.fundamentals_for(ticker, mt, rt),
                                 sharia=inputs.sharia_for(ticker, mt), horizon_sessions=m.horizon_sessions,
                                 research_clock=_FirstThen(rt, research_clock), artifact_store=store,
                                 splits=inputs.splits)
                stage = "verify"
                verify_replay_bundle(store, journal.replay(), ids.thesis_id)
                verified = True
            except Exception as exc:                                       # noqa: BLE001 - classified as ERROR
                sems.append(ReplaySemantic(ticker, mt, ERROR, _category(exc, stage), stage, type(exc).__name__,
                                           None, None, None, (), None, None, None, None, None, None, None, False))
                exes.append(ReplayExecution(ticker, mt, rt, ids.thesis_id, *_hashes(res, store),
                                            round(time.perf_counter() - t0, 6), f"{type(exc).__name__}: {exc}"))
                continue
            comps = dict(assess_market_input(res.snapshot, mode=InputMode.HISTORICAL_REPLAY,
                                             research_time=res.research_time).components)
            o = res.outcome
            sems.append(ReplaySemantic(
                ticker, mt, o.status.value, None, None, None, o.realized_r, o.resolving_session, o.bars_evaluated,
                o.missing_sessions, res.data_quality.value, comps["price"].value, comps["technical"].value,
                comps["levels"].value, len(res.snapshot.levels.levels), comps["fundamentals"].value,
                res.snapshot.sharia.status, verified))
            exes.append(ReplayExecution(ticker, mt, rt, ids.thesis_id, *_hashes(res, store),
                                        round(time.perf_counter() - t0, 6), None))
    load_manifest(manifest_path, sha)

    semantic = summarize(m, sha, sems)
    semantic_sha = sha256_hex(semantic)
    execution = {
        "schema_version": RESULT_SCHEMA_VERSION, "title": TITLE, "manifest_sha256": sha,
        "semantic_sha256": semantic_sha, "research_time_start": research_start,
        "research_time_end": research_clock(), "replays": [_exec_dict(x) for x in exes],
        "integrity": {"artifacts_persisted": sum(x.artifacts_persisted for x in exes),
                      "journal_events": journal.replay().n_events, "journal_head": journal.replay().head_hash},
        "total_duration_s": round(sum(x.duration_s for x in exes), 6), "parallelism": "none (sequential)"}
    _write_once(out / "semantic_result.json", canonical_bytes(semantic))
    _write_once(out / "execution_metadata.json", canonical_bytes(execution))
    return BatchResult(sha, semantic, execution, tuple(sems), tuple(exes), semantic_sha)


def _hashes(res, store: ArtifactStore) -> tuple:
    if res is None:
        return (None, None, None, None, 0)
    o_sha = sha256_hex(res.outcome)
    shas = {"replay_context": res.replay_context_sha256, "market_input": res.snapshot_sha256,
            "thesis": res.thesis_sha256, "outcome": o_sha}
    persisted = sum(1 for k, v in shas.items() if store.path(k, v).exists())
    return (res.replay_context_sha256, res.snapshot_sha256, res.thesis_sha256, o_sha, persisted)


def _exec_dict(x: ReplayExecution) -> dict:
    return {k: getattr(x, k) for k in ReplayExecution.__dataclass_fields__}


def summarize(m: ExperimentManifest, manifest_sha: str, sems: list[ReplaySemantic]) -> dict[str, Any]:
    """Deterministic batch report. Pipeline quality first; fixture outcome mechanics are labelled as such."""
    n = len(sems)
    by = {c: sum(1 for s in sems if s.classification == c) for c in CLASSIFICATIONS}
    ok = [s for s in sems if s.classification != ERROR]
    errs = [s for s in sems if s.classification == ERROR]
    cats: dict[str, int] = {}
    for s in errs:
        cats[s.error_category] = cats.get(s.error_category, 0) + 1
    non_final = by[OutcomeStatus.MISSING_DATA.value] + by[OutcomeStatus.INSUFFICIENT_DATA.value]
    fixture = evaluate(_outcomes_for_eval(ok))
    return {
        "schema_version": RESULT_SCHEMA_VERSION, "title": TITLE, "purpose": PURPOSE, "disclaimer": DISCLAIMER,
        "manifest_sha256": manifest_sha, "experiment_id": m.experiment_id,
        "coverage": {"requested": len(m.universe) * len(m.market_times), "executed": n, "completed": len(ok),
                     "failed": len(errs), "missing_data": by["MISSING_DATA"],
                     "insufficient_data": by["INSUFFICIENT_DATA"], "error_categories": dict(sorted(cats.items()))},
        "resolution": {"target_hit": by["TARGET_HIT"], "invalidated": by["INVALIDATED"], "expired": by["EXPIRED"],
                       "ambiguous": by["AMBIGUOUS"], "unresolved_non_final": non_final},
        "data_quality": {
            "price_coverage_failures": sum(1 for s in sems if s.price_quality not in (None, "COMPLETE"))
                                       + cats.get("DATA_SOURCE", 0),
            "technical_unavailable_or_partial": sum(1 for s in ok if s.technical_quality != "COMPLETE"),
            "levels_not_complete": sum(1 for s in ok if s.levels_quality != "COMPLETE"),
            "levels_empty": sum(1 for s in ok if s.levels_count == 0),
            "fundamentals_unavailable": sum(1 for s in ok if s.fundamentals_quality == "UNAVAILABLE"),
            "sharia_unknown": sum(1 for s in ok if s.sharia_status == "UNKNOWN"),
            "sharia_unverified": sum(1 for s in ok if s.sharia_status == "UNVERIFIED")},
        "integrity": {"verification_passed": sum(1 for s in sems if s.verified),
                      "verification_failed": cats.get("ARTIFACT_INTEGRITY", 0) + cats.get("REFERENCE_MISMATCH", 0),
                      "reference_mismatch": cats.get("REFERENCE_MISMATCH", 0)},
        "timing": {"market_time_first": m.market_times[0], "market_time_last": m.market_times[-1]},
        "fixture_outcome_mechanics": {
            "interpretation": "NOT STRATEGY PERFORMANCE - fixture mechanics on reconstructed data",
            "n_scored": fixture.n_scored, "mean_r": fixture.mean_r, "median_r": fixture.median_r,
            "target_hit_share": fixture.target_hit_rate, "invalidation_share": fixture.invalidation_rate,
            "expiry_share": fixture.expiry_rate},
        "replays": [{k: getattr(s, k) for k in ReplaySemantic.__dataclass_fields__} for s in sems],
    }


def _outcomes_for_eval(ok: list[ReplaySemantic]):
    """Minimal Outcome objects carrying what evaluate() aggregates (status, R); unresolved ones are never scored."""
    out = []
    for i, s in enumerate(ok):
        out.append(Outcome(thesis_id=f"{i:08d}", thesis_sha256="", status=OutcomeStatus(s.classification),
                           reason="", resolving_session=s.resolving_session, resolving_bar_open_utc=None,
                           resolving_bar_close_utc=None, exit_price=None, realized_r=s.realized_r,
                           realized_return=None, gap_open=False, mfe_r=None, mae_r=None,
                           bars_evaluated=s.bars_evaluated or 0, missing_sessions=s.missing_sessions,
                           ignored_before=0, ignored_after=0))
    return out
