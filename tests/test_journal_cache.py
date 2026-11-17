"""tests/test_journal_cache.py: ThesisJournal verified-state cache is a pure optimisation.

Cached and uncached replays must yield identical JournalState (and identical canonical event bytes), and every tamper /
torn-write / truncation / insertion / reorder / external-append case must raise the same error class and message.
Synthetic journals; the historical pilot journals are re-read read-only (skipped when absent). No network.
"""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from tests.test_thesis_journal import EVS, Clock, hit_bars, lines, outcome_for, rec, write_lines
from thesis.canonical import canonical_bytes
from thesis.journal import JournalError, ThesisJournal

ROOT = Path(__file__).resolve().parent.parent


def build(path: Path, n: int = 6, cache: bool = True) -> ThesisJournal:
    j = ThesisJournal(path, clock=Clock(), cache=cache)
    for i in range(n):
        r = rec(i)
        j.append_thesis(r, event_id=EVS[2 * i])
        if i % 2 == 0:
            j.append_outcome(outcome_for(r, hit_bars() if i % 4 == 0 else None), event_id=EVS[2 * i + 1])
    return j


def state_bytes(s) -> bytes:
    return canonical_bytes([s.n_events, s.head_hash, s.last_timestamp, sorted(s.event_ids),
                            [[t.record.sha256, t.created_event_id, [(o.event_id, o.resolved_at, o.outcome)
                                                                    for o in t.outcomes]] for t in s.theses]])


def outcome_of(fn):
    try:
        return ("ok", fn())
    except JournalError as exc:
        return (type(exc).__name__, str(exc))


def test_cached_and_uncached_appends_produce_identical_bytes_and_state(tmp_path):
    a = build(tmp_path / "a.jsonl", cache=True)
    b = build(tmp_path / "b.jsonl", cache=False)
    assert a.path.read_bytes() == b.path.read_bytes()                     # same events, same canonical bytes
    sa, sb = a.replay(), b.replay()
    assert sa == sb and state_bytes(sa) == state_bytes(sb)
    fresh = ThesisJournal(a.path, cache=False).replay()                   # independent full replay
    assert fresh == sa and a.replay() == sa                               # cache hit returns the same state


def test_incremental_extension_equals_full_replay(tmp_path):
    j = build(tmp_path / "j.jsonl", n=2)
    j.replay()                                                            # cache primed at 3 events
    from datetime import datetime, timezone
    later = Clock(datetime(2024, 1, 20, 13, 0, tzinfo=timezone.utc))
    other = ThesisJournal(j.path, clock=later, cache=False)               # a second writer appends
    other.append_thesis(rec(5), event_id=EVS[20])
    assert j.replay() == ThesisJournal(j.path, cache=False).replay()


TAMPERS = {
    "payload_flip": lambda ls: [ls[0].replace(b'"target":110.0', b'"target":120.0')] + ls[1:],
    "same_length_byte_flip": lambda ls: [ls[0][:40] + bytes([ls[0][40] ^ 1]) + ls[0][41:]] + ls[1:],
    "delete_middle": lambda ls: ls[:1] + ls[2:],
    "truncate_tail": lambda ls: ls[:-1],
    "reorder": lambda ls: [ls[1], ls[0]] + ls[2:],
    "insert_duplicate_first": lambda ls: [ls[0]] + ls,
    "append_duplicate_last": lambda ls: ls + [ls[-1]],
    "torn_write": lambda ls: ls[:-1] + [ls[-1][:-5]],
    "non_canonical_last": lambda ls: ls[:-1] + [ls[-1].replace(b'","', b'", "', 1)],
    "garbage_appended": lambda ls: ls + [b"{not json}\n"],
}


@pytest.mark.parametrize("name", sorted(TAMPERS))
def test_tamper_detection_is_identical_cached_and_uncached(tmp_path, name):
    j = build(tmp_path / "j.jsonl")
    head = j.replay().head_hash                                           # cache primed with the clean journal
    write_lines(j.path, TAMPERS[name](lines(j.path)))
    uncached = ThesisJournal(j.path, cache=False)
    assert outcome_of(j.replay) == outcome_of(uncached.replay)
    assert outcome_of(lambda: j.replay(expected_head=head)) == outcome_of(lambda: uncached.replay(expected_head=head))
    if name != "truncate_tail":                                          # a cut tail is only visible via the head
        assert outcome_of(j.replay)[0] != "ok"


def test_restore_after_tamper_and_append_after_tamper_refused(tmp_path):
    j = build(tmp_path / "j.jsonl")
    clean = j.path.read_bytes()
    s0 = j.replay()
    write_lines(j.path, TAMPERS["delete_middle"](lines(j.path)))
    with pytest.raises(JournalError):
        j.append_thesis(rec(9), event_id=EVS[30])                         # never append onto a broken journal
    j.path.write_bytes(clean)
    assert j.replay() == s0


def test_speedup_is_real(tmp_path):
    def run(cache):
        t = time.perf_counter()
        j = build(tmp_path / f"{cache}.jsonl", n=12, cache=cache)
        for _ in range(10):
            j.replay()
        return time.perf_counter() - t
    assert run(True) < run(False)


HISTORICAL = sorted((ROOT / "artifacts" / "pilot_replay").glob("pilot_*/batch/journal.jsonl"))


@pytest.mark.skipif(not HISTORICAL, reason="local historical pilot journals not present")
def test_historical_journals_replay_identically(tmp_path):
    for p in HISTORICAL:
        before = p.read_bytes()
        c = ThesisJournal(p)                                              # opening never writes (append mode, no data)
        assert c.replay() == ThesisJournal(p, cache=False).replay() == c.replay()
        assert p.read_bytes() == before
