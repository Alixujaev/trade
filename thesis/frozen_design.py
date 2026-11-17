"""thesis/frozen_design.py: the frozen 120-date replay experiment design (pure; no network; no replay).

Frozen BEFORE any replay or data fetch, independently of future results. NOT a strategy: the experiment uses the
existing fixture thesis (thesis.replay.fixture_thesis: last close +/- ATR multiples); every metric below is a
descriptive replay-outcome / robustness statistic, never a win rate, return, edge or profitability claim.

Selection (thesis/sample_design.py::block_design, the stratified generalisation of robustness-v1's one-seeded-pick-
per-quarter rule): all XNYS sessions from the first session of 2019Q1 to the protocol boundary session (2026-06-02)
are split into N=120 contiguous blocks; in each block the candidates are FULL sessions whose 10-session expiry lies in
the same block; pick = candidates[int(sha256(f"{seed}|N=120|block={k}"), 16) % len(candidates)].

Frozen artifact = canonical JSON (thesis.canonical) of the spec plus "design_hash" = SHA-256 of the canonical bytes
of the spec WITHOUT "design_hash". verify_frozen() re-derives everything (hash, canonical form, regeneration from the
rules, production expiries, non-overlap, boundary, counts) and returns the ExperimentDesign a run must consume.
"""

from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import uuid

from config.day_universe import FROZEN_DAY_UNIVERSE
from config.settings import EMA_SLOW_PERIOD
from thesis.canonical import canonical_bytes
from thesis.experiment_design import (PROTOCOL_BOUNDARY_SESSION, ROBUSTNESS_V1_BENCHMARKS, ROBUSTNESS_V1_HISTORY_START,
                                      ROBUSTNESS_V1_HORIZON, ExperimentDesign, protocol_boundary_close)
from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
from thesis.replay import fixture_expiry
from thesis.sample_design import Calendar, block_design, market_time

NAME = "replay-design-120-v1"
SCHEMA = "frozen-replay-design/1.0"
SEED = "replay-sample-design-v1"
N_DATES = 120
FIRST_SESSION_FLOOR = date(2019, 1, 1)               # first day of robustness-v1's first quarter (2019Q1)
DATA_SOURCE = "alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw"
SELECTION_ALGORITHM = "stratified-block-seeded-pick/1"
_DESIGN_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "trade/thesis/experiment_design")   # = pilot design namespace

PRIMARY_METRIC = {
    "name": "TARGET_VS_INVALIDATED",
    "formula": "TARGET_HIT / (TARGET_HIT + INVALIDATED)",
    "numerator": ["TARGET_HIT"],
    "denominator": ["TARGET_HIT", "INVALIDATED"],
    "excluded_from_denominator": ["EXPIRED", "AMBIGUOUS", "MISSING_DATA", "INSUFFICIENT_DATA", "ERROR"],
    "estimator": "pooled ratio of sums over all replays; uncertainty by date-level cluster bootstrap "
                 "(thesis/date_cluster_analysis.py)",
    "interpretation": "descriptive replay-outcome/robustness metric of the fixture thesis; NOT a win rate, "
                      "profitability or edge claim",
}
SECONDARY_METRICS = [
    {"name": "TARGET_HIT_SHARE", "formula": "TARGET_HIT / all replays"},
    {"name": "INVALIDATED_SHARE", "formula": "INVALIDATED / all replays"},
    {"name": "EXPIRED_SHARE", "formula": "EXPIRED / all replays"},
    {"name": "AMBIGUOUS_SHARE", "formula": "AMBIGUOUS / all replays"},
    {"name": "TARGET_VS_INVALIDATED_BY_DATE", "formula": "per date: TARGET_HIT / (TARGET_HIT + INVALIDATED)"},
    {"name": "DATE_CLUSTERED_CI95", "formula": "date-level bootstrap percentile 95% CI of every metric above "
                                              "(dates resampled with all tickers; seed recorded in the analysis)"},
]


class FrozenDesignError(ValueError):
    pass


def experiment_id(name: str = NAME, seed: str = SEED) -> str:
    return str(uuid.uuid5(_DESIGN_NAMESPACE, f"{name}|{seed}"))


def _iso(dt: datetime) -> str:
    return json.loads(canonical_bytes(dt))


def generate() -> dict:
    """The complete design spec (with design_hash). Pure and deterministic: pinned calendar + constants only."""
    cal = Calendar.build(FIRST_SESSION_FLOOR, PROTOCOL_BOUNDARY_SESSION)
    picks, empty = block_design(cal, N_DATES, seed=SEED, horizon=ROBUSTNESS_V1_HORIZON)
    if picks is None:
        raise FrozenDesignError(f"blocks without candidates: {empty}")
    m = len(cal.sessions)
    dates = []
    for k, i in enumerate(picks):
        d = cal.sessions[i][0]
        mt = market_time(d)
        dates.append({"block": k, "block_sessions": [cal.sessions[k * m // N_DATES][0].isoformat(),
                                                      cal.sessions[(k + 1) * m // N_DATES - 1][0].isoformat()],
                      "session": d.isoformat(), "market_time": _iso(mt),
                      "expiry": _iso(fixture_expiry(mt, ROBUSTNESS_V1_HORIZON))})
    universe = sorted(FROZEN_DAY_UNIVERSE)
    spec = {
        "schema_version": SCHEMA, "name": NAME, "experiment_id": experiment_id(),
        "purpose": "REPLAY_OUTCOME_ROBUSTNESS_EXPERIMENT (fixture thesis; NOT strategy performance)",
        "frozen_before_results": True,
        "seed": SEED,
        "universe": universe, "benchmarks": list(ROBUSTNESS_V1_BENCHMARKS),
        "market_time": "17:00 America/New_York (after the XNYS close of the selected session)",
        "outcome_horizon_sessions": ROBUSTNESS_V1_HORIZON,
        "expiry_rule": "close of the 10th XNYS session after market_time (thesis.replay.fixture_expiry)",
        "thesis_rule": "thesis.replay.fixture_thesis (existing fixture: last close +/- ATR multiples, LONG)",
        "history_start": ROBUSTNESS_V1_HISTORY_START.isoformat(),
        "min_history_sessions": EMA_SLOW_PERIOD,
        "boundary": {"session": PROTOCOL_BOUNDARY_SESSION.isoformat(),
                     "close_utc": _iso(protocol_boundary_close(PROTOCOL_BOUNDARY_SESSION)),
                     "rule": "every expiry <= boundary close and every fetch as_of <= boundary close; a violating "
                             "design is refused, never truncated"},
        "date_selection": {
            "algorithm": SELECTION_ALGORITHM,
            "implementation": "thesis/sample_design.py::block_design",
            "first_session_floor": FIRST_SESSION_FLOOR.isoformat(), "calendar": "XNYS (exchange_calendars)",
            "calendar_sessions": m, "n_blocks": N_DATES,
            "block_rule": "block_k = sessions[floor(k*M/N) : floor((k+1)*M/N)]",
            "candidate_rule": "FULL sessions (6h30) whose 10-session expiry session lies inside the same block",
            "pick_rule": "candidates[int(sha256(f'{seed}|N=120|block={k}').hexdigest(), 16) % len(candidates)]",
        },
        "non_overlap_rule": "each market date is strictly after the previous selected expiry session; spans "
                            "[market date .. expiry session] are disjoint (guaranteed by blocks, re-checked)",
        "dates": dates,
        "price_adjustment_basis": SPLIT_ADJUSTED_AS_OF_MARKET_TIME,
        "data_source": DATA_SOURCE,
        "corporate_action_policy": {
            "source": "data/alpaca_corporate_actions.py::fetch_split_inputs (data_quality=complete)",
            "splits": "normalised as of market_time, q = new/old (thesis/splits.py); dividends ignored",
            "outcome_window_splits": "Case F: outcome bars put on the thesis market-time basis; window guard fails "
                                     "closed on mixed bases",
            "identity": "IDENTITY_UNVERIFIED records block the run unless cleared by a git-committed review record "
                        "in artifacts/reviews/replay_ca bound to the persisted ca_snapshot SHA-256; no whitelist",
            "fallback": "none: no raw-price fallback",
        },
        "data_quality_policy": {
            "price": "daily SIP bars must cover history_start .. boundary; MISSING_DATA and INSUFFICIENT_DATA are "
                     "counted separately and excluded from every metric denominator",
            "errors": "ERROR replays reported by category; never imputed",
            "integrity": "every completed replay persisted and bundle-verified; journal reference mismatch = 0; "
                         "artifact integrity failures = 0; split guards all PASS",
            "secrets": "credentials never written; secret scan of outputs = 0 hits",
        },
        "primary_metric": PRIMARY_METRIC,
        "secondary_metrics": SECONDARY_METRICS,
        "expected_dates": N_DATES,
        "expected_tickers": len(universe),
        "expected_replay_count": N_DATES * len(universe),
    }
    spec["design_hash"] = design_hash(spec)
    return spec


def design_hash(spec: dict) -> str:
    return hashlib.sha256(canonical_bytes({k: v for k, v in spec.items() if k != "design_hash"})).hexdigest()


def frozen_bytes(spec: dict) -> bytes:
    return canonical_bytes(spec)


def write_frozen(path: Path | str) -> dict:
    spec = generate()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "xb") as f:                               # write-once; never overwrite a frozen design
        f.write(frozen_bytes(spec))
    return spec


def _check_spec(spec: dict) -> list[str]:
    e = []
    ds = spec.get("dates", [])
    sessions = [date.fromisoformat(d["session"]) for d in ds]
    if len(ds) != N_DATES or spec.get("expected_dates") != N_DATES:
        e.append(f"expected exactly {N_DATES} dates, got {len(ds)}")
    if len(set(sessions)) != len(sessions):
        e.append("duplicate dates")
    if sessions != sorted(sessions):
        e.append("dates not in chronological order")
    if len(spec.get("universe", [])) != 25 or len(set(spec.get("universe", []))) != 25:
        e.append("universe must be 25 unique tickers")
    if spec.get("expected_replay_count") != len(ds) * len(spec.get("universe", [])) or \
            spec.get("expected_replay_count") != N_DATES * 25:
        e.append("expected_replay_count must be 120 x 25 = 3000")
    bclose = protocol_boundary_close(date.fromisoformat(spec["boundary"]["session"]))
    prev_exp_day = None
    for d in ds:
        mt = market_time(date.fromisoformat(d["session"]))
        if _iso(mt) != d["market_time"]:
            e.append(f"{d['session']}: market_time mismatch")
        exp = fixture_expiry(mt, int(spec["outcome_horizon_sessions"]))   # canonical JSON stores ints as floats
        if _iso(exp) != d["expiry"]:
            e.append(f"{d['session']}: expiry mismatch with production fixture_expiry")
        if exp > bclose:
            e.append(f"{d['session']}: expiry after the boundary close")
        if prev_exp_day is not None and date.fromisoformat(d["session"]) <= prev_exp_day:
            e.append(f"{d['session']}: outcome window overlaps the previous one")
        prev_exp_day = exp.astimezone(mt.tzinfo).date()
    pm = spec.get("primary_metric", {})
    if pm.get("denominator") != ["TARGET_HIT", "INVALIDATED"] or "EXPIRED" not in pm.get("excluded_from_denominator", []) \
            or "AMBIGUOUS" not in pm.get("excluded_from_denominator", []):
        e.append("primary metric denominator must be TARGET_HIT + INVALIDATED (EXPIRED, AMBIGUOUS excluded)")
    return e


def verify_frozen(path: Path | str, expected_hash: str) -> tuple[dict, ExperimentDesign]:
    """Fail-closed verification of a frozen design file; returns (spec, ExperimentDesign to consume)."""
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise FrozenDesignError(f"frozen design file not readable: {exc}") from exc
    try:
        spec = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FrozenDesignError(f"frozen design is not valid JSON: {exc}") from exc
    if canonical_bytes(spec) != raw:
        raise FrozenDesignError("frozen design is not in canonical form (modified)")
    h = design_hash(spec)
    if spec.get("design_hash") != h:
        raise FrozenDesignError(f"embedded design_hash {spec.get('design_hash')} != content hash {h} (tampered)")
    if h != expected_hash:
        raise FrozenDesignError(f"design hash {h} != expected {expected_hash}")
    errs = _check_spec(spec)
    if errs:
        raise FrozenDesignError("frozen design invalid: " + "; ".join(errs))
    regen = generate()
    if regen != spec:
        diff = sorted(k for k in set(regen) | set(spec) if regen.get(k) != spec.get(k))
        raise FrozenDesignError(f"frozen design differs from regeneration under the current rules/code: {diff}")
    return spec, to_experiment_design(spec)


def to_experiment_design(spec: dict) -> ExperimentDesign:
    ds = spec["dates"]
    return ExperimentDesign(
        name=spec["name"], seed=spec["seed"], universe=tuple(spec["universe"]),
        benchmarks=tuple(spec["benchmarks"]), quarters=tuple(f"B{int(d['block']):03d}" for d in ds),
        sessions=tuple(date.fromisoformat(d["session"]) for d in ds),
        market_times=tuple(market_time(date.fromisoformat(d["session"])) for d in ds),
        expiries=tuple(datetime.fromisoformat(d["expiry"].replace("Z", "+00:00")) for d in ds),
        horizon_sessions=int(spec["outcome_horizon_sessions"]),
        history_start=date.fromisoformat(spec["history_start"]),
        boundary_session=date.fromisoformat(spec["boundary"]["session"]))
