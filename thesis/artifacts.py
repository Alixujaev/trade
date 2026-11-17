"""thesis/artifacts.py: immutable, content-addressed artifacts of a replay, verifiable against the Thesis Journal.

Layout (filesystem MVP, no database):   <root>/<kind>/<sha256>.json
    kind  in {replay_context, market_input, thesis, outcome}
    bytes = thesis.canonical.canonical_bytes(obj) exactly (no newline, no wrapper)
    name  = SHA-256 of those bytes == the hash the domain already uses:
            replay_context_sha256 / market_input_sha256 / thesis_sha256 / journal outcome_sha256

Write: refuses to overwrite; an existing file must already hold identical bytes (idempotent). New files are written to
a temporary name, fsynced, renamed into place and made read-only (pattern of acquisition/edgar/collect.py).
Read: SHA-256 of the raw bytes is checked against the requested hash BEFORE parsing, so any edit (even one that breaks
the JSON) is an ArtifactIntegrityError; then the content is strictly decoded and must re-encode to the same bytes.

verify_replay_bundle(store, journal_state, thesis_id) rebuilds one replay from the journal's references:
    journal THESIS_CREATED (thesis_sha256, replay_context) -> context, thesis, snapshot (context.snapshot_sha256),
    journal OUTCOME_RESOLVED (outcome_sha256 of each event)  -> outcomes
and checks every cross-reference (times, modes, hashes) plus HISTORICAL_REPLAY validation of the snapshot.

This is tamper evidence for files read through this module, not authenticity: whoever can rewrite both the journal and
the store can produce a consistent forgery.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Callable

from thesis.ca_review import (CA_REVIEW_EVIDENCE_KIND, CorporateActionReviewError, CorporateActionSnapshot,
                              IdentityReviewRecord, ca_snapshot_from_obj, identity_review_from_obj,
                              split_inputs_from_snapshot, validate_identity_review)
from thesis.canonical import canonical_bytes, sha256_hex
from thesis.journal import JournalState
from thesis.market_input import (InputMode, MarketInputError, MarketInputRecord, MarketInputSnapshot,
                                 validate_market_input, verify_thesis_market_input)
from thesis.market_input_serde import market_input_from_obj
from thesis.model import Outcome, Thesis
from thesis.replay_context import (HISTORICAL_REPLAY, RECONSTRUCTED, ReplayContext, ReplayContextError,
                                   check_thesis_against_context, replay_context_from_obj, validate_replay_context)
from thesis.serde import outcome_from_obj, thesis_from_obj
from thesis.splits import (OUTCOME_POLICY_KIND, OUTCOME_POLICY_NAME, OUTCOME_POLICY_VALUE, OutcomeBasisRecord,
                           SplitInputError, SplitNormalization, outcome_basis_from_obj, outcome_window_events,
                           split_normalization_from_obj, validate_outcome_basis, validate_split_normalization)
from thesis.validation import ThesisValidationError, validate_thesis

_SHA = re.compile(r"^[0-9a-f]{64}$")
KINDS: dict[str, tuple[type, Callable[[Any], Any]]] = {
    "replay_context": (ReplayContext, replay_context_from_obj),
    "market_input": (MarketInputSnapshot, market_input_from_obj),
    "thesis": (Thesis, thesis_from_obj),
    "outcome": (Outcome, outcome_from_obj),
    "split_normalization": (SplitNormalization, split_normalization_from_obj),   # additive kind (thesis/splits.py)
    "outcome_basis": (OutcomeBasisRecord, outcome_basis_from_obj),             # additive kind (Case F)
    "ca_snapshot": (CorporateActionSnapshot, ca_snapshot_from_obj),             # additive kind (identity reviews)
    "ca_identity_review": (IdentityReviewRecord, identity_review_from_obj),     # additive kind (identity reviews)
}
_KIND_OF = {cls: kind for kind, (cls, _) in KINDS.items()}


class ArtifactError(RuntimeError):
    pass


class ArtifactMissingError(ArtifactError):
    pass


class ArtifactIntegrityError(ArtifactError):
    """The stored bytes do not hash to the requested SHA-256, or do not re-encode canonically."""


class ArtifactCorruptError(ArtifactError):
    """The bytes hash correctly but are not a valid artifact of that kind."""


class BundleConsistencyError(ArtifactError):
    def __init__(self, errors: list[str]):
        self.errors = tuple(errors)
        super().__init__("replay bundle is inconsistent: " + "; ".join(errors))


class ArtifactStore:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self._ob_index: dict[str, tuple[tuple[int, int], str, str]] = {}   # sha -> (stat stamp, outcome, thesis)

    def path(self, kind: str, sha: str) -> Path:
        if kind not in KINDS:
            raise ArtifactError(f"unknown artifact kind {kind!r}")
        if not isinstance(sha, str) or not _SHA.match(sha):
            raise ArtifactError(f"invalid SHA-256 {sha!r}")
        return self.root / kind / f"{sha}.json"

    def put(self, obj: Any) -> str:
        kind = _KIND_OF.get(type(obj))
        if kind is None:
            raise ArtifactError(f"{type(obj).__name__} is not a replay artifact type")
        data = canonical_bytes(obj)
        sha = hashlib.sha256(data).hexdigest()
        p = self.path(kind, sha)
        if p.exists():
            if p.read_bytes() != data:
                raise ArtifactIntegrityError(f"{kind}/{sha}.json exists with different bytes (tampered)")
            return sha
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{sha}.{os.getpid()}.tmp")
        with open(tmp, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
        os.chmod(p, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
        return sha

    def list(self, kind: str) -> list[str]:
        """SHA-256 names of the stored artifacts of one kind (sorted; content is verified on get)."""
        if kind not in KINDS:
            raise ArtifactError(f"unknown artifact kind {kind!r}")
        d = self.root / kind
        return sorted(p.stem for p in d.glob("*.json") if _SHA.match(p.stem)) if d.exists() else []

    def outcome_basis_records(self, outcome_shas, thesis_sha: str) -> tuple:
        """Outcome-basis records whose outcome_sha256 is in `outcome_shas` and whose thesis_sha256 is `thesis_sha`,
        in sorted SHA order (same result as decoding every file). The directory is re-listed on every call; a file not
        yet indexed, or whose size/mtime changed, is decoded through get() (hash + canonical verification, so a corrupt
        or tampered file raises exactly as in a full scan); vanished files drop out. Matching records are ALWAYS
        re-read through get() - the index only narrows the candidates, it is never trusted as content."""
        d, seen = self.root / "outcome_basis", {}
        if d.exists():
            with os.scandir(d) as it:
                for e in it:
                    if e.name.endswith(".json") and _SHA.match(e.name[:-5]):
                        st = e.stat()
                        seen[e.name[:-5]] = (st.st_size, st.st_mtime_ns)
        for s in [s for s in self._ob_index if s not in seen]:
            del self._ob_index[s]
        for s in sorted(seen):
            if s not in self._ob_index or self._ob_index[s][0] != seen[s]:
                r = self.get("outcome_basis", s)
                self._ob_index[s] = (seen[s], r.outcome_sha256, r.thesis_sha256)
        wanted = set(outcome_shas)
        return tuple(self.get("outcome_basis", s) for s in sorted(seen)
                     if self._ob_index[s][1] in wanted and self._ob_index[s][2] == thesis_sha)

    def get(self, kind: str, sha: str) -> Any:
        p = self.path(kind, sha)
        if not p.exists():
            raise ArtifactMissingError(f"artifact {kind}/{sha}.json not found")
        data = p.read_bytes()
        got = hashlib.sha256(data).hexdigest()
        if got != sha:
            raise ArtifactIntegrityError(f"artifact {kind}/{sha}.json hashes to {got} (modified)")
        try:
            obj = KINDS[kind][1](json.loads(data.decode("utf-8")))
        except (ValueError, TypeError, UnicodeDecodeError) as exc:
            raise ArtifactCorruptError(f"artifact {kind}/{sha}.json is not a valid {kind}: {exc}") from exc
        if canonical_bytes(obj) != data:
            raise ArtifactIntegrityError(f"artifact {kind}/{sha}.json does not re-encode canonically")
        return obj


@dataclass(frozen=True)
class ReplayBundle:
    context: ReplayContext
    snapshot: MarketInputSnapshot
    thesis: Thesis
    outcomes: tuple[Outcome, ...]            # journal order; empty while unresolved
    context_sha256: str
    snapshot_sha256: str
    thesis_sha256: str
    outcome_sha256s: tuple[str, ...]
    split_normalizations: tuple[SplitNormalization, ...] = ()
    outcome_basis: tuple[OutcomeBasisRecord, ...] = ()

    @property
    def outcome(self) -> Outcome | None:
        return self.outcomes[-1] if self.outcomes else None


def persist_replay_artifacts(store: ArtifactStore, *, context: ReplayContext, snapshot: MarketInputSnapshot,
                             thesis: Thesis, outcome: Outcome | None = None) -> dict[str, str]:
    """Persist one replay's artifacts; returns kind -> sha256. Write them BEFORE the journal events that reference
    them, so the journal never points at a missing artifact."""
    out = {"replay_context": store.put(context), "market_input": store.put(snapshot), "thesis": store.put(thesis)}
    if outcome is not None:
        out["outcome"] = store.put(outcome)
    return out


def check_bundle(context: ReplayContext, snapshot: MarketInputSnapshot, thesis: Thesis,
                 outcomes: tuple[Outcome, ...] = (), split_records: tuple[SplitNormalization, ...] = (),
                 outcome_basis_records: tuple[OutcomeBasisRecord, ...] = ()) -> list[str]:
    """Cross-checks of already loaded objects (no I/O). Returns the list of problems."""
    e: list[str] = _check_splits(context, snapshot, thesis, split_records)
    e.extend(_check_outcome_basis(context, thesis, outcomes, split_records, outcome_basis_records))
    try:
        validate_replay_context(context)
    except ReplayContextError as exc:
        e.extend(exc.errors)
    if context.mode != HISTORICAL_REPLAY or context.historical_data_mode != RECONSTRUCTED:
        e.append("context is not a reconstructed HISTORICAL_REPLAY")
    try:
        validate_thesis(thesis)
    except ThesisValidationError as exc:
        e.extend(f"thesis: {x}" for x in exc.errors)
    snap_sha = sha256_hex(snapshot)
    if snap_sha != context.snapshot_sha256:
        e.append("snapshot sha256 differs from context.snapshot_sha256")
    if snapshot.created_at != context.market_time:
        e.append("snapshot created_at differs from context market_time")
    if snapshot.data_as_of != context.data_as_of:
        e.append("snapshot data_as_of differs from context data_as_of")
    try:
        validate_market_input(snapshot, mode=InputMode.HISTORICAL_REPLAY, research_time=context.research_time)
    except MarketInputError as exc:
        e.extend(f"snapshot: {x}" for x in exc.errors)
    e.extend(check_thesis_against_context(thesis, context))
    try:
        verify_thesis_market_input(thesis, MarketInputRecord(snapshot, snap_sha))
    except MarketInputError as exc:
        e.extend(f"thesis/snapshot: {x}" for x in exc.errors)
    t_sha = sha256_hex(thesis)
    for i, o in enumerate(outcomes):
        if o.thesis_id != thesis.thesis_id or o.thesis_sha256 != t_sha:
            e.append(f"outcome[{i}] does not belong to this thesis (thesis_id / thesis_sha256)")
        if o.resolving_bar_open_utc is not None and o.resolving_bar_open_utc <= context.market_time:
            e.append(f"outcome[{i}] resolved on a bar that opened at or before market_time")
        if o.resolving_bar_close_utc is not None and o.resolving_bar_close_utc > context.outcome_window_end:
            e.append(f"outcome[{i}] resolved on a bar after outcome_window_end")
    return e


def _check_splits(context, snapshot, thesis, records) -> list[str]:
    """Every split-normalized series in the snapshot must be re-derivable from a referenced, valid record."""
    from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
    e: list[str] = []
    refs = {x.name.split(":", 1)[1]: x.value for x in thesis.evidence if x.kind == "split_normalization"}
    by_sym = {r.symbol: r for r in records}
    if set(refs) != set(by_sym) or any(sha256_hex(by_sym[k]) != v for k, v in refs.items()):
        e.append("split normalization records do not match the thesis references")
    series = {snapshot.price.symbol: snapshot.price, **{b.symbol: b for b in snapshot.market_context.series}}
    for sym, ser in series.items():
        adjusted = ser.adjustment == SPLIT_ADJUSTED_AS_OF_MARKET_TIME
        if adjusted != (sym in by_sym):
            e.append(f"{sym}: split-normalized series and split records are inconsistent")
            continue
        if not adjusted:
            continue
        r = by_sym[sym]
        try:
            norm = validate_split_normalization(r)
        except SplitInputError as exc:
            e.append(f"{sym}: {exc}")
            continue
        if canonical_bytes(norm) != canonical_bytes(ser):
            e.append(f"{sym}: snapshot series differs from the re-derived split normalization")
        if r.market_time != context.market_time or r.research_time != context.research_time:
            e.append(f"{sym}: split normalization times differ from the replay context")
        if r.guard.status != "PASS":
            e.append(f"{sym}: split consistency guard is not PASS")
    return e


def has_outcome_policy(thesis: Thesis) -> bool:
    return any(x.kind == OUTCOME_POLICY_KIND and x.name == OUTCOME_POLICY_NAME and x.value == OUTCOME_POLICY_VALUE
               for x in thesis.evidence)


def _check_outcome_basis(context, thesis, outcomes, split_records, records) -> list[str]:
    """Case F: when the thesis declares the outcome-basis policy, every outcome must be re-derivable by resolving the
    thesis on its recorded raw window put on the market-time basis. Older bundles (no policy) are not affected."""
    from thesis.calendar import xnys_schedule
    from thesis.resolver import NEW_YORK, resolve
    e: list[str] = []
    if not has_outcome_policy(thesis):
        if records:
            e.append("outcome-basis records present for a thesis without the outcome-basis policy")
        return e
    sym = thesis.ticker
    sr = next((r for r in split_records if r.symbol == sym), None)
    if sr is None:
        return [f"{sym}: outcome-basis policy requires the ticker's split normalization record"]
    t_sha = sha256_hex(thesis)
    sched = xnys_schedule(context.market_time.astimezone(NEW_YORK).date(), thesis.expires_at.astimezone(NEW_YORK).date())
    days = {s.session for s in sched}
    for i, o in enumerate(outcomes):
        o_sha = sha256_hex(o)
        match = [r for r in records if r.outcome_sha256 == o_sha and r.thesis_sha256 == t_sha]
        if len(match) != 1:
            e.append(f"outcome[{i}]: expected exactly one outcome-basis record, found {len(match)}")
            continue
        r = match[0]
        if r.symbol != sym or r.market_time != context.market_time or r.expires_at != thesis.expires_at:
            e.append(f"outcome[{i}]: outcome-basis record symbol/market_time/expiry differ from the thesis")
            continue
        try:
            adjusted = validate_outcome_basis(r)
        except SplitInputError as exc:
            e.append(f"outcome[{i}]: {exc}")
            continue
        if outcome_window_events(sr.events_considered, context.market_time, thesis.expires_at) != r.window_events:
            e.append(f"outcome[{i}]: outcome-window splits differ from the recorded split inputs")
            continue
        redo = resolve(thesis, [b for b in adjusted if b.session in days], sched)
        if redo != o:
            e.append(f"outcome[{i}] is not reproducible on the thesis market-time basis")
    return e


def _outcome_basis_by_scan(store: ArtifactStore, o_shas, thesis_sha: str) -> tuple:
    """Reference implementation (full decode of every record); kept for equivalence tests only."""
    wanted = set(o_shas)
    return tuple(r for r in (store.get("outcome_basis", s) for s in store.list("outcome_basis"))
                 if r.outcome_sha256 in wanted and r.thesis_sha256 == thesis_sha)


def _check_identity_review(store: ArtifactStore, thesis: Thesis, split_records) -> list[str]:
    """When the thesis references a corporate-action identity review: the review and its snapshot must load
    (hash-verified), the review must re-validate offline against the snapshot and the embedded committed record bytes,
    and the split events re-derived from snapshot + review must equal every split record's events_considered."""
    refs = [x for x in thesis.evidence if x.kind == CA_REVIEW_EVIDENCE_KIND]
    if not refs:
        return []
    if len(refs) != 1:
        return ["more than one corporate-action identity review reference"]
    e: list[str] = []
    try:
        rv = store.get("ca_identity_review", refs[0].value)
        snap = store.get("ca_snapshot", rv.snapshot_sha256)
        validate_identity_review(rv, snap)
        inputs = split_inputs_from_snapshot(snap, rv, retrieved_at=thesis.created_at)
    except (CorporateActionReviewError, SplitInputError, ArtifactError, ValueError) as exc:
        return [f"corporate-action identity review: {type(exc).__name__}: {exc}"]
    if not split_records:
        e.append("identity review referenced but no split normalization records")
    for r in split_records:
        if r.corporate_action_source != snap.source:
            e.append(f"{r.symbol}: corporate-action source differs from the reviewed snapshot")
        try:
            if tuple(r.events_considered) != inputs.events_for(r.symbol):
                e.append(f"{r.symbol}: split events differ from those re-derived from the reviewed snapshot")
        except SplitInputError as exc:
            e.append(f"{r.symbol}: {exc}")
    return e


def verify_replay_bundle(store: ArtifactStore, state: JournalState, thesis_id: str) -> ReplayBundle:
    """Load and verify one replay from the artifact store using only the journal's references."""
    ts = state.get(thesis_id)
    if ts is None:
        raise BundleConsistencyError([f"thesis {thesis_id} is not in the journal"])
    if ts.replay_context is None:
        raise BundleConsistencyError([f"thesis {thesis_id} is not a HISTORICAL_REPLAY thesis (no replay context)"])
    ctx_sha = sha256_hex(ts.replay_context)
    context = store.get("replay_context", ctx_sha)
    thesis = store.get("thesis", ts.record.sha256)
    snapshot = store.get("market_input", context.snapshot_sha256)
    o_shas = tuple(sha256_hex(entry.outcome) for entry in ts.outcomes)
    outcomes = tuple(store.get("outcome", s) for s in o_shas)
    splits = tuple(store.get("split_normalization", x.value) for x in thesis.evidence
                   if x.kind == "split_normalization")
    o_basis = ()
    if has_outcome_policy(thesis):
        o_basis = store.outcome_basis_records(o_shas, ts.record.sha256)
    problems = []
    if canonical_bytes(context) != canonical_bytes(ts.replay_context):
        problems.append("stored replay context differs from the journal's replay context")
    if sha256_hex(thesis) != ts.record.sha256:
        problems.append("stored thesis differs from the journal's sealed thesis")
    problems.extend(check_bundle(context, snapshot, thesis, outcomes, splits, o_basis))
    problems.extend(_check_identity_review(store, thesis, splits))
    if problems:
        raise BundleConsistencyError(problems)
    return ReplayBundle(context, snapshot, thesis, outcomes, ctx_sha, context.snapshot_sha256, ts.record.sha256,
                        o_shas, splits, o_basis)
