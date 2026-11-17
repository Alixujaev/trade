"""thesis/model.py: immutable domain objects of the Thesis Contract Core (v1).

v1 contract: US equities, LONG only, primary timeframe 1D. Objects are frozen dataclasses (the repository convention,
e.g. journal/types.py::JournalEntry, signals/payload.py::SignalPayload). They carry no behaviour beyond derived values;
validation lives in thesis/validation.py, resolution in thesis/resolver.py.

Time conventions:
- every datetime is timezone-aware; canonical form is UTC (thesis/canonical.py);
- a 1D bar is identified by its XNYS session date (as acquisition/v2/sessions.py labels 1Day bars), and its open/close
  instants come from a Session schedule (thesis/calendar.py), so leakage checks compare real instants.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Union

SCHEMA_VERSION = "thesis-contract/1.0"
RESOLVER_VERSION = "thesis-resolver/1.0"
ASSET_TYPE_US_EQUITY = "US_EQUITY"
TIMEFRAME_1D = "1D"
SPLIT_ADJUSTED_AS_OF_MARKET_TIME = "split_adjusted_as_of_market_time"   # thesis/splits.py (raw + splits ex <= t)
ADJUSTMENTS = ("raw", "split_adjusted", "fully_adjusted", SPLIT_ADJUSTED_AS_OF_MARKET_TIME)

EvidenceValue = Union[str, int, float, bool]


class Direction(str, Enum):
    LONG = "LONG"


class OutcomeStatus(str, Enum):
    TARGET_HIT = "TARGET_HIT"              # target reached first (final)
    INVALIDATED = "INVALIDATED"            # invalidation reached first (final)
    EXPIRED = "EXPIRED"                    # horizon fully observed, neither level reached (final)
    AMBIGUOUS = "AMBIGUOUS"                # both levels inside one daily bar; order unknown (final, unscored)
    MISSING_DATA = "MISSING_DATA"          # an expected session inside the horizon has no bar (not final)
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"  # the series ends before the horizon is fully observed (not final)


FINAL_STATUSES = frozenset({OutcomeStatus.TARGET_HIT, OutcomeStatus.INVALIDATED, OutcomeStatus.EXPIRED,
                            OutcomeStatus.AMBIGUOUS})
SCORED_STATUSES = frozenset({OutcomeStatus.TARGET_HIT, OutcomeStatus.INVALIDATED, OutcomeStatus.EXPIRED})


@dataclass(frozen=True)
class Bar:
    """One closed daily OHLCV bar of an XNYS session."""
    session: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Session:
    """One XNYS trading session with its actual open/close instants (early closes included)."""
    session: date
    open_utc: datetime
    close_utc: datetime


@dataclass(frozen=True)
class Evidence:
    """One fact the thesis relies on. `source` and `as_of` are mandatory (audit trail)."""
    kind: str                  # e.g. "indicator", "level", "trend", "context", "sharia"
    name: str
    value: EvidenceValue
    source: str                # producer or data source, e.g. "indicators.atr.compute_atr"
    as_of: datetime            # when this fact was true / observed; must be <= created_at
    note: str = ""


@dataclass(frozen=True)
class InputSnapshot:
    """Market data the thesis was created from, frozen at creation."""
    ticker: str
    timeframe: str
    source: str                # e.g. "alpaca_sip"
    adjustment: str            # one of ADJUSTMENTS; recorded, never converted
    data_as_of: datetime       # close instant of the last bar included; must be <= created_at
    bars: tuple[Bar, ...]


@dataclass(frozen=True)
class Prediction:
    direction: Direction
    entry_reference: float
    invalidation: float
    target: float
    expected_rr: float         # stated by the author; must equal the R:R implied by the levels (±0.01)
    confidence: float | None   # metadata only, 0..1; never used in resolution
    rationale: str
    failure_condition: str

    @property
    def risk(self) -> float:
        return self.entry_reference - self.invalidation

    @property
    def implied_rr(self) -> float:
        return (self.target - self.entry_reference) / (self.entry_reference - self.invalidation)


@dataclass(frozen=True)
class AgentInfo:
    name: str
    version: str
    model: str | None = None


@dataclass(frozen=True)
class Thesis:
    thesis_id: str             # canonical UUID string
    schema_version: str
    thesis_version: int        # >= 1; a revised view is a new thesis, not an edit
    ticker: str
    asset_type: str
    timeframe: str
    created_at: datetime
    expires_at: datetime       # end of the analysis horizon
    snapshot: InputSnapshot
    evidence: tuple[Evidence, ...]
    prediction: Prediction
    agent: AgentInfo


@dataclass(frozen=True)
class ThesisRecord:
    """A validated thesis with the SHA-256 of its canonical form, taken at creation."""
    thesis: Thesis
    sha256: str


@dataclass(frozen=True)
class Outcome:
    thesis_id: str
    thesis_sha256: str
    status: OutcomeStatus
    reason: str
    resolving_session: date | None
    resolving_bar_open_utc: datetime | None
    resolving_bar_close_utc: datetime | None
    exit_price: float | None   # None when the outcome is not scored
    realized_r: float | None
    realized_return: float | None
    gap_open: bool             # resolved at the bar's open because the open was already beyond a level
    mfe_r: float | None        # (max high - entry) / risk over evaluated bars, None if no bar evaluated
    mae_r: float | None        # (entry - min low) / risk over evaluated bars
    bars_evaluated: int
    missing_sessions: tuple[date, ...]
    ignored_before: int        # supplied bars whose session opened at or before created_at
    ignored_after: int         # supplied bars whose session closed after expires_at
    resolver_version: str = RESOLVER_VERSION

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES


@dataclass(frozen=True)
class Evaluation:
    n_total: int
    n_scored: int              # TARGET_HIT + INVALIDATED + EXPIRED
    n_ambiguous: int
    n_unresolved: int          # MISSING_DATA + INSUFFICIENT_DATA
    status_counts: tuple[tuple[str, int], ...]
    win_rate: float | None     # share of scored outcomes with realized_r > 0
    loss_rate: float | None    # share of scored outcomes with realized_r < 0
    mean_r: float | None       # expectancy in R
    median_r: float | None
    target_hit_rate: float | None
    invalidation_rate: float | None
    expiry_rate: float | None
    mean_mfe_r: float | None
    mean_mae_r: float | None
