"""execution/store.py: non-expiring, restart-safe execution store (OIM-01 identity_and_idempotency, restart_contract).

- One record per execution_key; a second insert for the same key raises DuplicateExecutionKey.
- Records never expire: no TTL, no cooldown, no cleanup and no delete method (signals/dedup.py is deliberately
  not used: its entries expire and are deleted).
- Every change is a full atomic write (tmp + fsync + os.replace, pattern of paper/runner.py:143-147) of one JSON
  file whose content hash is stored and checked on load.
- Single writer: an exclusive lock file (pattern of paper/runner.py:149-162). Unlike the paper runner, a lock left by
  a crashed run is NOT reclaimed automatically: the store reports LOCKED and an operator removes it.
- Fail closed: an unreadable file, a hash mismatch, an unknown schema or any record violating the contract raises
  InconsistentExecutionState and nothing is processed.
- Updates must extend a record's history by at most one canonical transition (or add a fill while
  PARTIALLY_FILLED); identity fields can never change.
- The store location is supplied by the caller: the state-store location is LX-08 (OPEN), so there is no default.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time

from execution.identity import ExecutionKey
from execution.record import ExecutionRecord, InconsistentExecutionState
from execution.states import INITIAL_STATE

STORE_SCHEMA = "breakout-retest-execution-store/1"
STORE_FILE = "executions.json"
LOCK_FILE = "executions.lock"
_REPLACE_ATTEMPTS = 20

_IMMUTABLE = ("execution_key", "symbol", "session", "target_session", "signal_price", "stop_price", "target_price",
              "detected_at")


class DuplicateExecutionKey(RuntimeError):
    """A record for this execution_key already exists; it is never overwritten."""


class ExecutionStoreLocked(RuntimeError):
    """LOCKED (RETRYABLE): another process holds the store lock."""


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


class ExecutionStore:
    """Use as a context manager: `with ExecutionStore(root) as store: ...` (holds the lock for the block)."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self._records: dict[str, ExecutionRecord] | None = None
        self._locked = False

    # ---------------------------------------------------------------- lock
    def __enter__(self) -> "ExecutionStore":
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.root / LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise ExecutionStoreLocked(f"{self.root / LOCK_FILE} exists (another run, or a crashed run)") from None
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        self._locked = True
        try:
            self._records = self._load()
        except BaseException:
            self._release()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self._release()

    def _release(self) -> None:
        if self._locked:
            (self.root / LOCK_FILE).unlink(missing_ok=True)
            self._locked = False
        self._records = None

    def _require_open(self) -> dict[str, ExecutionRecord]:
        if not self._locked or self._records is None:
            raise RuntimeError("ExecutionStore must be used inside `with` (lock not held)")
        return self._records

    # ---------------------------------------------------------------- persistence
    def _load(self) -> dict[str, ExecutionRecord]:
        p = self.root / STORE_FILE
        if not p.exists():
            return {}
        try:
            doc = json.loads(p.read_bytes().decode("utf-8"))
        except Exception as e:
            raise InconsistentExecutionState(f"execution store is unreadable: {type(e).__name__}") from None
        if not isinstance(doc, dict) or set(doc) != {"schema", "records", "records_sha256"} \
                or doc["schema"] != STORE_SCHEMA or not isinstance(doc["records"], dict):
            raise InconsistentExecutionState("execution store has an unexpected shape or schema")
        if hashlib.sha256(_canonical(doc["records"])).hexdigest() != doc["records_sha256"]:
            raise InconsistentExecutionState("execution store content hash mismatch")
        out: dict[str, ExecutionRecord] = {}
        for k, raw in doc["records"].items():
            rec = ExecutionRecord.from_dict(raw)
            if rec.execution_key.as_str() != k:
                raise InconsistentExecutionState(f"record stored under the wrong key {k!r}")
            out[k] = rec
        return out

    def _persist(self, records: dict[str, ExecutionRecord]) -> None:
        body = {k: r.to_dict() for k, r in sorted(records.items())}
        payload = _canonical({"schema": STORE_SCHEMA, "records": body,
                              "records_sha256": hashlib.sha256(_canonical(body)).hexdigest()})
        p = self.root / STORE_FILE
        tmp = p.with_name(p.name + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(_REPLACE_ATTEMPTS):   # Windows: a scanner/indexer may briefly hold the target open
            try:
                os.replace(tmp, p)
                return
            except PermissionError:
                if attempt == _REPLACE_ATTEMPTS - 1:
                    raise                          # the old file is intact; the change is not committed
                time.sleep(0.05)

    # ---------------------------------------------------------------- API
    def get(self, key: ExecutionKey) -> ExecutionRecord | None:
        return self._require_open().get(key.as_str())

    def all(self) -> list[ExecutionRecord]:
        return [r for _, r in sorted(self._require_open().items())]

    def insert(self, record: ExecutionRecord) -> None:
        """Commit point A storage: a new record in SIGNAL_DETECTED. A duplicate key is refused."""
        recs = self._require_open()
        k = record.execution_key.as_str()
        if k in recs:
            raise DuplicateExecutionKey(k)
        if record.state is not INITIAL_STATE or len(record.history) != 1:
            raise InconsistentExecutionState("a new record must start in SIGNAL_DETECTED with one history entry")
        new = dict(recs)
        new[k] = record
        self._persist(new)          # durable before it becomes visible
        self._records = new

    def update(self, record: ExecutionRecord) -> None:
        """Persist the next version of an existing record (one canonical transition, or one more fill)."""
        recs = self._require_open()
        k = record.execution_key.as_str()
        old = recs.get(k)
        if old is None:
            raise InconsistentExecutionState(f"update of unknown execution_key {k}")
        if any(getattr(old, f) != getattr(record, f) for f in _IMMUTABLE):
            raise InconsistentExecutionState("identity / signal fields of an execution record cannot change")
        n_old, n_new = len(old.history), len(record.history)
        if record.history[:n_old] != old.history or n_new not in (n_old, n_old + 1):
            raise InconsistentExecutionState("history must be extended by at most one transition")
        if record.fills[:len(old.fills)] != old.fills:
            raise InconsistentExecutionState("recorded fills cannot be changed or removed")
        new = dict(recs)
        new[k] = record
        self._persist(new)
        self._records = new
