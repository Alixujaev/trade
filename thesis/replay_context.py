"""thesis/replay_context.py: the hashed record that labels a thesis as a HISTORICAL REPLAY and keeps the two clocks apart.

- market_time      the hypothetical moment the thesis would have been created. It bounds every piece of information
                   in the thesis and its MarketInputSnapshot (Thesis.created_at == MarketInputSnapshot.created_at ==
                   market_time).
- research_time    when the experiment actually ran and the data were retrieved. It is never a substitute for
                   market_time; it only bounds retrieval timestamps (fetched_at / retrieved_at).
- data_as_of       close instant of the last bar in the snapshot (<= market_time).
- outcome window   (market_time, outcome_window_end]: the resolver only reads sessions opening after market_time and
                   closing by outcome_window_end (== Thesis.expires_at).

historical_data_mode is always RECONSTRUCTED: the bars come from the provider's CURRENT historical dataset. Alpaca's
`asof` maps the symbol to an entity; it is not data versioning, so the values are not proven to be what was known at
market_time. A thesis references this record by SHA-256 through one Evidence item (kind "replay").
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime
import uuid

from thesis.canonical import sha256_hex
from thesis.model import Evidence, Thesis
from thesis.serde import _dt, _str

REPLAY_SCHEMA_VERSION = "historical-replay/1.0"
HISTORICAL_REPLAY = "HISTORICAL_REPLAY"
RECONSTRUCTED = "reconstructed_from_current_historical_dataset"
REPLAY_EVIDENCE_KIND = "replay"
REPLAY_EVIDENCE_NAME = "replay_context_sha256"
DEFAULT_LIMITATIONS = (
    "bars were retrieved at research_time from the provider's current historical dataset; values are not proven to "
    "equal what was known at market_time (no point-in-time data versioning)",
    "Alpaca asof is symbol/entity mapping only and was evaluated at the fetch boundary, not at market_time",
    "corporate actions are not applied (raw bars)",
)


class ReplayContextError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = tuple(errors)
        super().__init__("invalid replay context: " + "; ".join(errors))


@dataclass(frozen=True)
class ReplayContext:
    replay_id: str
    schema_version: str
    mode: str                      # HISTORICAL_REPLAY
    historical_data_mode: str      # RECONSTRUCTED
    market_time: datetime
    research_time: datetime
    data_as_of: datetime
    outcome_window_start: datetime  # exclusive; == market_time
    outcome_window_end: datetime    # inclusive; == Thesis.expires_at
    ticker: str
    snapshot_sha256: str
    data_source: str
    limitations: tuple[str, ...]


def _aware(x) -> bool:
    return isinstance(x, datetime) and x.tzinfo is not None and x.utcoffset() is not None


def validate_replay_context(c: ReplayContext) -> None:
    e: list[str] = []
    try:
        if str(uuid.UUID(c.replay_id)) != c.replay_id:
            e.append("replay_id must be a canonical lowercase UUID")
    except (ValueError, TypeError, AttributeError):
        e.append("replay_id must be a UUID string")
    if c.schema_version != REPLAY_SCHEMA_VERSION:
        e.append(f"schema_version must be {REPLAY_SCHEMA_VERSION}")
    if c.mode != HISTORICAL_REPLAY:
        e.append(f"mode must be {HISTORICAL_REPLAY}")
    if c.historical_data_mode != RECONSTRUCTED:
        e.append(f"historical_data_mode must be {RECONSTRUCTED!r} (perfect reconstruction is never claimed)")
    times = ("market_time", "research_time", "data_as_of", "outcome_window_start", "outcome_window_end")
    bad = [t for t in times if not _aware(getattr(c, t))]
    e.extend(f"{t} must be a timezone-aware datetime" for t in bad)
    if not bad:
        if c.research_time < c.market_time:
            e.append("research_time must not be before market_time")
        if c.data_as_of > c.market_time:
            e.append("data_as_of must not be after market_time")
        if c.outcome_window_start != c.market_time:
            e.append("outcome_window_start must equal market_time")
        if not c.outcome_window_end > c.outcome_window_start:
            e.append("outcome_window_end must be after outcome_window_start")
    if not isinstance(c.snapshot_sha256, str) or len(c.snapshot_sha256) != 64:
        e.append("snapshot_sha256 must be a SHA-256 hex digest")
    if not c.ticker or not c.data_source:
        e.append("ticker and data_source are required")
    if not c.limitations or not all(isinstance(x, str) and x for x in c.limitations):
        e.append("limitations must be a non-empty tuple of strings")
    if e:
        raise ReplayContextError(e)


def replay_context_sha256(c: ReplayContext) -> str:
    return sha256_hex(c)


def replay_reference(c: ReplayContext) -> Evidence:
    return Evidence(kind=REPLAY_EVIDENCE_KIND, name=REPLAY_EVIDENCE_NAME, value=replay_context_sha256(c),
                    source=REPLAY_SCHEMA_VERSION, as_of=c.market_time, note=c.replay_id)


def replay_references(t: Thesis) -> list[Evidence]:
    return [x for x in t.evidence if x.kind == REPLAY_EVIDENCE_KIND and x.name == REPLAY_EVIDENCE_NAME]


def replay_context_from_obj(o) -> ReplayContext:
    want = {f.name for f in fields(ReplayContext)}
    if not isinstance(o, dict) or set(o) != want:
        raise ValueError("replay_context fields missing or unexpected")
    if not isinstance(o["limitations"], list):
        raise ValueError("replay_context.limitations must be an array")
    return ReplayContext(
        replay_id=_str(o["replay_id"], "replay_id"), schema_version=_str(o["schema_version"], "schema_version"),
        mode=_str(o["mode"], "mode"), historical_data_mode=_str(o["historical_data_mode"], "historical_data_mode"),
        market_time=_dt(o["market_time"], "market_time"), research_time=_dt(o["research_time"], "research_time"),
        data_as_of=_dt(o["data_as_of"], "data_as_of"),
        outcome_window_start=_dt(o["outcome_window_start"], "outcome_window_start"),
        outcome_window_end=_dt(o["outcome_window_end"], "outcome_window_end"), ticker=_str(o["ticker"], "ticker"),
        snapshot_sha256=_str(o["snapshot_sha256"], "snapshot_sha256"), data_source=_str(o["data_source"], "data_source"),
        limitations=tuple(_str(x, "limitations[]") for x in o["limitations"]))


def check_thesis_against_context(t: Thesis, c: ReplayContext) -> list[str]:
    """Consistency between a thesis and its replay context (used by the journal and the pipeline)."""
    e: list[str] = []
    refs = replay_references(t)
    if len(refs) != 1 or refs[0].value != replay_context_sha256(c):
        e.append("thesis must carry exactly one replay reference equal to the replay context sha256")
    if t.created_at != c.market_time:
        e.append("thesis created_at must equal replay market_time")
    if t.expires_at != c.outcome_window_end:
        e.append("thesis expires_at must equal replay outcome_window_end")
    if t.ticker != c.ticker:
        e.append("thesis ticker differs from the replay ticker")
    mi = [x for x in t.evidence if x.kind == "market_input" and x.name == "market_input_snapshot_sha256"]
    if len(mi) != 1 or mi[0].value != c.snapshot_sha256:
        e.append("thesis market input reference must equal replay snapshot_sha256")
    return e
