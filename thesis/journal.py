"""thesis/journal.py: append-only, hash-chained Thesis Journal (JSON Lines). Research infrastructure, not a database.

File format: UTF-8, one event per line, each line exactly `canonical_bytes(event) + b"\\n"` (thesis/canonical.py rules:
sorted keys, compact separators, numbers as shortest-repr floats, UTC timestamps). Lines are appended with a single
binary write followed by flush + fsync (the same append-only JSONL style as acquisition/edgar/collect.py). The file is
created if absent and never truncated or rewritten. Single writer is assumed (no inter-process lock).

Event fields:
    event_id             canonical UUID string, unique in the journal
    event_type           THESIS_CREATED | OUTCOME_RESOLVED
    event_timestamp      UTC time the event was written; non-decreasing along the journal
    schema_version       JOURNAL_SCHEMA_VERSION
    thesis_id            the thesis the event belongs to
    payload              event-type specific object (below)
    payload_hash         SHA-256 of canonical(payload)
    previous_event_hash  event_hash of the preceding line; GENESIS_HASH for the first line
    event_hash           SHA-256 of canonical(event without event_hash)

Payloads:
    THESIS_CREATED   {thesis: canonical Thesis, thesis_sha256: ThesisRecord.sha256}
    OUTCOME_RESOLVED {thesis_id, resolved_at, outcome: canonical Outcome, outcome_sha256, resolver_version,
                      outcome_schema_version (the thesis contract SCHEMA_VERSION)}

Schema 1.1 (HISTORICAL_REPLAY): identical to 1.0 except that a THESIS_CREATED payload additionally carries
`replay_context` (thesis/replay_context.py: market_time vs research_time, outcome window, snapshot hash,
reconstructed-data label). The journal checks it against the thesis (created_at == market_time, expires_at ==
outcome_window_end, references) and requires research_time <= event_timestamp. Lifecycle rules are unchanged.

Lifecycle (only what the current domain defines): a thesis is CREATED by one THESIS_CREATED event and RESOLVED by
OUTCOME_RESOLVED. An outcome whose status is final (Outcome.is_final: TARGET_HIT, INVALIDATED, EXPIRED, AMBIGUOUS) is
terminal: any later outcome for that thesis is rejected. MISSING_DATA / INSUFFICIENT_DATA are recorded as they are
(never as losses); because they are not final, a later OUTCOME_RESOLVED for the same thesis is accepted and becomes
the current outcome, while the earlier event stays in the history unchanged.

Integrity scope: the hash chain detects any edit, insertion, deletion or reordering of lines that is not followed by
recomputing every later hash, and a truncated tail only when the caller compares against an externally kept head
hash (replay(expected_head=...)). It is tamper-evident bookkeeping, not a signature: anyone able to rewrite the whole
file can rebuild a consistent chain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable
import uuid

from thesis.canonical import canonical_bytes, sha256_hex, thesis_sha256
from thesis.model import SCHEMA_VERSION, Outcome, ThesisRecord
from thesis.replay_context import (ReplayContext, ReplayContextError, check_thesis_against_context,
                                   replay_context_from_obj, replay_references, validate_replay_context)
from thesis.serde import _dt, outcome_from_obj, thesis_from_obj
from thesis.validation import validate_thesis, verify_record

JOURNAL_SCHEMA_VERSION = "thesis-journal/1.0"
JOURNAL_SCHEMA_VERSION_REPLAY = "thesis-journal/1.1"    # 1.0 + optional replay_context on THESIS_CREATED
JOURNAL_SCHEMA_VERSIONS = (JOURNAL_SCHEMA_VERSION, JOURNAL_SCHEMA_VERSION_REPLAY)
GENESIS_HASH = "0" * 64
THESIS_CREATED = "THESIS_CREATED"
OUTCOME_RESOLVED = "OUTCOME_RESOLVED"
EVENT_TYPES = (THESIS_CREATED, OUTCOME_RESOLVED)
EVENT_FIELDS = frozenset({"event_id", "event_type", "event_timestamp", "schema_version", "thesis_id", "payload",
                          "payload_hash", "previous_event_hash", "event_hash"})
PAYLOAD_FIELDS = {THESIS_CREATED: frozenset({"thesis", "thesis_sha256"}),
                  OUTCOME_RESOLVED: frozenset({"thesis_id", "resolved_at", "outcome", "outcome_sha256",
                                               "resolver_version", "outcome_schema_version"})}


class JournalError(RuntimeError):
    pass


class JournalCorruptError(JournalError):
    """A line is not a well-formed, canonical journal event."""


class JournalIntegrityError(JournalError):
    """A hash does not verify or the previous-event chain is broken."""


class JournalLifecycleError(JournalError):
    """The event is well-formed but not an allowed transition (duplicates, unknown thesis, conflicting outcome)."""


def event_hash(event: dict) -> str:
    return sha256_hex({k: v for k, v in event.items() if k != "event_hash"})


def _is_uuid(s: Any) -> bool:
    try:
        return isinstance(s, str) and str(uuid.UUID(s)) == s
    except ValueError:
        return False


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class OutcomeEntry:
    event_id: str
    resolved_at: datetime
    outcome: Outcome


@dataclass(frozen=True)
class ThesisState:
    record: ThesisRecord
    created_event_id: str
    outcomes: tuple[OutcomeEntry, ...] = ()
    replay_context: ReplayContext | None = None     # set only for HISTORICAL_REPLAY theses (schema 1.1)

    @property
    def lifecycle(self) -> str:
        return "RESOLVED" if self.outcomes else "CREATED"

    @property
    def outcome(self) -> Outcome | None:
        """The current outcome: the latest OUTCOME_RESOLVED event, or None."""
        return self.outcomes[-1].outcome if self.outcomes else None


@dataclass(frozen=True)
class JournalState:
    n_events: int
    head_hash: str
    last_timestamp: datetime | None
    theses: tuple[ThesisState, ...]
    event_ids: frozenset[str] = field(default_factory=frozenset)

    def get(self, thesis_id: str) -> ThesisState | None:
        return next((s for s in self.theses if s.record.thesis.thesis_id == thesis_id), None)


EMPTY_STATE = JournalState(0, GENESIS_HASH, None, ())


def _apply(state: JournalState, ev: Any, where: str) -> JournalState:
    """Validate one decoded event against the current state and return the next state. Pure and deterministic."""
    # -- shape and schema
    if not isinstance(ev, dict):
        raise JournalCorruptError(f"{where}: event is not a JSON object")
    if set(ev) != EVENT_FIELDS:
        raise JournalCorruptError(f"{where}: event fields {sorted(set(ev) ^ EVENT_FIELDS)} missing or unexpected")
    if ev["schema_version"] not in JOURNAL_SCHEMA_VERSIONS:
        raise JournalCorruptError(f"{where}: unsupported schema_version {ev['schema_version']!r}")
    if ev["event_type"] not in EVENT_TYPES:
        raise JournalCorruptError(f"{where}: unknown event_type {ev['event_type']!r}")
    replay_event = ev["schema_version"] == JOURNAL_SCHEMA_VERSION_REPLAY
    if replay_event and ev["event_type"] != THESIS_CREATED:
        raise JournalCorruptError(f"{where}: schema_version {JOURNAL_SCHEMA_VERSION_REPLAY} is only defined for "
                                  f"THESIS_CREATED")
    if not _is_uuid(ev["event_id"]) or not _is_uuid(ev["thesis_id"]):
        raise JournalCorruptError(f"{where}: event_id and thesis_id must be canonical UUID strings")
    payload = ev["payload"]
    want_fields = PAYLOAD_FIELDS[ev["event_type"]] | ({"replay_context"} if replay_event else set())
    if not isinstance(payload, dict) or set(payload) != want_fields:
        raise JournalCorruptError(f"{where}: payload fields do not match {ev['event_type']}")
    try:
        ts = _dt(ev["event_timestamp"], "event_timestamp")
    except ValueError as exc:
        raise JournalCorruptError(f"{where}: {exc}") from exc
    # -- hashes and chain
    if ev["payload_hash"] != sha256_hex(payload):
        raise JournalIntegrityError(f"{where}: payload_hash does not match the payload")
    if ev["event_hash"] != event_hash(ev):
        raise JournalIntegrityError(f"{where}: event_hash does not match the event content")
    if ev["previous_event_hash"] != state.head_hash:
        raise JournalIntegrityError(f"{where}: previous_event_hash does not link to the preceding event "
                                    f"(deleted, inserted or reordered event)")
    # -- lifecycle
    if ev["event_id"] in state.event_ids:
        raise JournalLifecycleError(f"{where}: duplicate event_id {ev['event_id']}")
    if state.last_timestamp is not None and ts < state.last_timestamp:
        raise JournalLifecycleError(f"{where}: event_timestamp goes backwards")
    tid = ev["thesis_id"]
    current = state.get(tid)
    theses = list(state.theses)
    try:
        if ev["event_type"] == THESIS_CREATED:
            if current is not None:
                raise JournalLifecycleError(f"{where}: thesis {tid} was already created")
            thesis = thesis_from_obj(payload["thesis"])
            record = ThesisRecord(thesis, payload["thesis_sha256"])
            verify_record(record)
            validate_thesis(thesis)
            if thesis.thesis_id != tid:
                raise JournalLifecycleError(f"{where}: payload thesis_id differs from the event thesis_id")
            if ts < thesis.created_at:
                raise JournalLifecycleError(f"{where}: event_timestamp is before the thesis created_at")
            ctx = None
            if replay_event:
                ctx = replay_context_from_obj(payload["replay_context"])
                try:
                    validate_replay_context(ctx)
                except ReplayContextError as exc:
                    raise JournalLifecycleError(f"{where}: {exc}") from exc
                problems = check_thesis_against_context(thesis, ctx)
                if ctx.research_time > ts:
                    problems.append("replay research_time is after the event_timestamp")
                if problems:
                    raise JournalLifecycleError(f"{where}: " + "; ".join(problems))
            elif replay_references(thesis):
                raise JournalLifecycleError(f"{where}: thesis carries a replay reference but the event has no "
                                            f"replay_context")
            theses.append(ThesisState(record, ev["event_id"], replay_context=ctx))
        else:
            if current is None:
                raise JournalLifecycleError(f"{where}: outcome for unknown thesis {tid}")
            outcome = outcome_from_obj(payload["outcome"])
            resolved_at = _dt(payload["resolved_at"], "payload.resolved_at")
            if payload["thesis_id"] != tid or outcome.thesis_id != tid:
                raise JournalLifecycleError(f"{where}: outcome thesis_id differs from the event thesis_id")
            if outcome.thesis_sha256 != current.record.sha256:
                raise JournalLifecycleError(f"{where}: outcome thesis_sha256 does not match the sealed thesis")
            if payload["outcome_sha256"] != sha256_hex(outcome):
                raise JournalIntegrityError(f"{where}: outcome_sha256 does not match the outcome")
            if payload["resolver_version"] != outcome.resolver_version or \
                    payload["outcome_schema_version"] != SCHEMA_VERSION:
                raise JournalLifecycleError(f"{where}: resolver/schema version mismatch")
            if current.outcome is not None and current.outcome.is_final:
                raise JournalLifecycleError(f"{where}: thesis {tid} already has a final outcome "
                                            f"({current.outcome.status.value}); outcomes are immutable")
            if resolved_at > ts:
                raise JournalLifecycleError(f"{where}: resolved_at is after the event_timestamp")
            if resolved_at < current.record.thesis.created_at or (
                    outcome.resolving_bar_close_utc is not None and resolved_at < outcome.resolving_bar_close_utc):
                raise JournalLifecycleError(f"{where}: resolved_at is before the thesis creation or before the "
                                            f"resolving bar closed")
            i = theses.index(current)
            theses[i] = ThesisState(current.record, current.created_event_id,
                                    current.outcomes + (OutcomeEntry(ev["event_id"], resolved_at, outcome),),
                                    current.replay_context)
    except JournalError:
        raise
    except (ValueError, TypeError) as exc:                         # malformed payload content
        raise JournalCorruptError(f"{where}: {exc}") from exc
    except Exception as exc:                                        # IntegrityError / ThesisValidationError
        raise JournalIntegrityError(f"{where}: {exc}") from exc
    return JournalState(state.n_events + 1, ev["event_hash"], ts, tuple(theses), state.event_ids | {ev["event_id"]})


class ThesisJournal:
    def __init__(self, path: Path | str, clock: Callable[[], datetime] = _utcnow, cache: bool = True):
        self.path = Path(path)
        self.clock = clock
        # Verified-state cache: (byte length, sha256 of those bytes, state verified from exactly those bytes). A replay
        # reuses it only when the file still starts with byte-identical content; new lines are then validated by the
        # same per-line code with the same line numbers. Any other change -> full replay. cache=False: no reuse.
        self.cache = cache
        self._verified: tuple[int, bytes, JournalState] | None = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "ab"):                                  # create if absent; never truncates
            pass

    # -- read
    def replay(self, expected_head: str | None = None) -> JournalState:
        data = self.path.read_bytes()
        if data and not data.endswith(b"\n"):
            n_last = data.count(b"\n") + 1
            raise JournalCorruptError(f"line {n_last}: last line has no trailing newline (torn or partial write)")
        state = None
        c = self._verified if self.cache else None
        if c is not None and len(data) >= c[0] and hashlib.sha256(data[:c[0]]).digest() == c[1]:
            state = self._replay_lines(data[c[0]:], c[2])
        if state is None:
            state = self._replay_lines(data, EMPTY_STATE)
        if self.cache:
            self._verified = (len(data), hashlib.sha256(data).digest(), state)
        if expected_head is not None and state.head_hash != expected_head:
            raise JournalIntegrityError(f"journal head {state.head_hash} != expected head {expected_head} "
                                        f"(events removed from or added to the end)")
        return state

    @staticmethod
    def _replay_lines(data: bytes, state: JournalState) -> JournalState:
        """Validate and apply complete lines on top of `state` (line numbers continue from state.n_events)."""
        for n, line in enumerate(data.splitlines(keepends=True), start=state.n_events + 1):
            where = f"line {n}"
            try:
                ev = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise JournalCorruptError(f"{where}: not UTF-8 JSON ({exc})") from exc
            if isinstance(ev, dict) and set(ev) == EVENT_FIELDS:
                try:
                    canon = canonical_bytes(ev) + b"\n"
                except (TypeError, ValueError) as exc:
                    raise JournalCorruptError(f"{where}: {exc}") from exc
                if canon != line:
                    raise JournalCorruptError(f"{where}: line is not in canonical form")
            state = _apply(state, ev, where)
        return state

    # -- write
    def _append(self, event_type: str, thesis_id: str, payload: dict, event_id: str | None,
                schema_version: str = JOURNAL_SCHEMA_VERSION) -> dict:
        state = self.replay()                                       # never append onto a broken journal
        ev = {"event_id": event_id or str(uuid.uuid4()), "event_type": event_type,
              "event_timestamp": json.loads(canonical_bytes(self.clock())), "schema_version": schema_version,
              "thesis_id": thesis_id, "payload": json.loads(canonical_bytes(payload)),
              "previous_event_hash": state.head_hash}
        ev["payload_hash"] = sha256_hex(ev["payload"])
        ev["event_hash"] = event_hash(ev)
        _apply(state, ev, f"line {state.n_events + 1} (append)")    # same rules as replay; raises before writing
        line = canonical_bytes(ev) + b"\n"
        with open(self.path, "ab") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        return ev

    def append_thesis(self, record: ThesisRecord, event_id: str | None = None,
                      replay_context: ReplayContext | None = None) -> dict:
        """replay_context given -> a HISTORICAL_REPLAY thesis, written as schema 1.1 with the context in the payload;
        otherwise the unchanged 1.0 event."""
        verify_record(record)
        validate_thesis(record.thesis)
        payload = {"thesis": record.thesis, "thesis_sha256": record.sha256}
        if replay_context is None:
            return self._append(THESIS_CREATED, record.thesis.thesis_id, payload, event_id)
        payload["replay_context"] = replay_context
        return self._append(THESIS_CREATED, record.thesis.thesis_id, payload, event_id,
                            JOURNAL_SCHEMA_VERSION_REPLAY)

    def append_outcome(self, outcome: Outcome, resolved_at: datetime | None = None,
                       event_id: str | None = None) -> dict:
        payload = {"thesis_id": outcome.thesis_id, "resolved_at": resolved_at or self.clock(), "outcome": outcome,
                   "outcome_sha256": sha256_hex(outcome), "resolver_version": outcome.resolver_version,
                   "outcome_schema_version": SCHEMA_VERSION}
        return self._append(OUTCOME_RESOLVED, outcome.thesis_id, payload, event_id)
