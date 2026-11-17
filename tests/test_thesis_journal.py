"""tests/test_thesis_journal.py: append-only Thesis Journal (thesis/journal.py, thesis/serde.py), synthetic data only.

Uses the synthetic thesis/bar builders of tests/test_thesis_contract.py. Files live in pytest's tmp_path only.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from tests.test_thesis_contract import SCHEDULE, WINDOW, bar, flat_bars, make_thesis
from thesis import OutcomeStatus, evaluate, resolve, seal_thesis
from thesis.canonical import canonical_bytes
from thesis.journal import (GENESIS_HASH, JOURNAL_SCHEMA_VERSION, JournalCorruptError, JournalIntegrityError,
                            JournalLifecycleError, ThesisJournal, event_hash)
from thesis.serde import outcome_from_obj, thesis_from_obj

UTC = timezone.utc
IDS = [f"0190f2a4-6c1e-7a3b-9d2e-4f5a6b7c8d{i:02x}" for i in range(1, 40)]
EVS = [f"5a0c3a2e-1b4d-4e6f-8a9b-0c1d2e3f40{i:02x}" for i in range(1, 40)]


class Clock:
    def __init__(self, start=datetime(2024, 1, 20, 12, 0, tzinfo=UTC)):
        self.t = start

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def journal(tmp_path, name="j.jsonl"):
    return ThesisJournal(tmp_path / name, clock=Clock())


def rec(i=0, **over):
    return seal_thesis(make_thesis(thesis_id=IDS[i], **over))


def outcome_for(record, bars=None):
    return resolve(record.thesis, flat_bars() if bars is None else bars, SCHEDULE)


def hit_bars():
    b = flat_bars()
    b[0] = bar(WINDOW[0], 100.0, 111.0, 99.0, 110.0)
    return b


def lines(path):
    return path.read_bytes().splitlines(keepends=True)


def write_lines(path, ls):
    path.write_bytes(b"".join(ls))


# ------------------------------------------------------------------ 1, 19: empty journal

def test_1_create_empty_journal(tmp_path):
    p = tmp_path / "sub" / "j.jsonl"
    j = ThesisJournal(p)
    assert p.exists() and p.read_bytes() == b""
    st = j.replay()
    assert st.n_events == 0 and st.head_hash == GENESIS_HASH and st.theses == ()


def test_19_existing_empty_journal_is_not_truncated_or_changed(tmp_path):
    p = tmp_path / "j.jsonl"
    p.write_bytes(b"")
    ThesisJournal(p).replay()
    j = journal(tmp_path)
    j.append_thesis(rec(0), event_id=EVS[0])
    before = p.read_bytes()
    ThesisJournal(p)                                               # re-opening never truncates
    assert p.read_bytes() == before


# ------------------------------------------------------------------ 2–5: append and replay

def test_2_3_append_thesis_created_and_replay(tmp_path):
    j = journal(tmp_path)
    r = rec(0)
    ev = j.append_thesis(r, event_id=EVS[0])
    assert ev["event_type"] == "THESIS_CREATED" and ev["previous_event_hash"] == GENESIS_HASH
    assert ev["schema_version"] == JOURNAL_SCHEMA_VERSION and ev["thesis_id"] == IDS[0]
    st = j.replay()
    s = st.get(IDS[0])
    assert st.n_events == 1 and st.head_hash == ev["event_hash"]
    assert s.lifecycle == "CREATED" and s.outcome is None and s.record.sha256 == r.sha256
    assert s.record.thesis == thesis_from_obj(json.loads(canonical_bytes(r.thesis)))


def test_4_5_append_outcome_and_replay_resolved(tmp_path):
    j = journal(tmp_path)
    r = rec(0)
    j.append_thesis(r, event_id=EVS[0])
    o = outcome_for(r, hit_bars())
    ev = j.append_outcome(o, resolved_at=datetime(2024, 1, 20, 0, 0, tzinfo=UTC), event_id=EVS[1])
    assert ev["event_type"] == "OUTCOME_RESOLVED" and ev["payload"]["outcome_sha256"]
    s = j.replay().get(IDS[0])
    assert s.lifecycle == "RESOLVED" and s.outcome == o and s.outcome.status is OutcomeStatus.TARGET_HIT
    assert len(s.outcomes) == 1 and s.record.sha256 == r.sha256          # creation event unchanged


def test_original_thesis_event_bytes_never_change(tmp_path):
    j = journal(tmp_path)
    r = rec(0)
    j.append_thesis(r, event_id=EVS[0])
    first = lines(j.path)[0]
    j.append_outcome(outcome_for(r), event_id=EVS[1])
    assert lines(j.path)[0] == first and len(lines(j.path)) == 2


# ------------------------------------------------------------------ 6–9: lifecycle rejections

def test_6_duplicate_thesis_id_rejected(tmp_path):
    j = journal(tmp_path)
    j.append_thesis(rec(0), event_id=EVS[0])
    before = j.path.read_bytes()
    with pytest.raises(JournalLifecycleError, match="already created"):
        j.append_thesis(rec(0), event_id=EVS[1])
    assert j.path.read_bytes() == before                           # nothing written on rejection


def test_7_duplicate_event_id_rejected(tmp_path):
    j = journal(tmp_path)
    j.append_thesis(rec(0), event_id=EVS[0])
    with pytest.raises(JournalLifecycleError, match="event_id"):
        j.append_thesis(rec(1), event_id=EVS[0])


def test_8_outcome_for_unknown_thesis_rejected(tmp_path):
    j = journal(tmp_path)
    with pytest.raises(JournalLifecycleError, match="unknown thesis"):
        j.append_outcome(outcome_for(rec(0)), event_id=EVS[0])


def test_outcome_must_match_the_sealed_thesis(tmp_path):
    j = journal(tmp_path)
    j.append_thesis(rec(0), event_id=EVS[0])
    other = rec(0, expires_at=datetime(2024, 1, 11, 21, 0, tzinfo=UTC))   # same id, different content
    with pytest.raises(JournalLifecycleError, match="thesis_sha256"):
        j.append_outcome(outcome_for(other), event_id=EVS[1])


def test_9_second_outcome_after_final_rejected(tmp_path):
    j = journal(tmp_path)
    r = rec(0)
    j.append_thesis(r, event_id=EVS[0])
    j.append_outcome(outcome_for(r, hit_bars()), event_id=EVS[1])
    with pytest.raises(JournalLifecycleError, match="final outcome"):
        j.append_outcome(outcome_for(r), event_id=EVS[2])                 # conflicting (EXPIRED)
    with pytest.raises(JournalLifecycleError, match="final outcome"):
        j.append_outcome(outcome_for(r, hit_bars()), event_id=EVS[3])     # identical duplicate


def test_outcome_cannot_be_recorded_before_its_resolving_bar_closed(tmp_path):
    j = journal(tmp_path)
    r = rec(0)
    j.append_thesis(r, event_id=EVS[0])
    with pytest.raises(JournalLifecycleError, match="resolved_at"):
        j.append_outcome(outcome_for(r), resolved_at=datetime(2024, 1, 12, 20, 0, tzinfo=UTC), event_id=EVS[1])


# ------------------------------------------------------------------ 10–13: tamper evidence

def _two_event_journal(tmp_path):
    j = journal(tmp_path)
    r0, r1 = rec(0), rec(1)
    j.append_thesis(r0, event_id=EVS[0])
    j.append_thesis(r1, event_id=EVS[1])
    j.append_outcome(outcome_for(r0), event_id=EVS[2])
    return j


def test_10_modified_payload_detected(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    ls[0] = ls[0].replace(b'"target":110.0', b'"target":120.0')
    write_lines(j.path, ls)
    with pytest.raises(JournalIntegrityError, match="line 1"):
        j.replay()


def test_10_modified_metadata_detected(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    ls[1] = ls[1].replace(b'2024-01-20T12:00:02', b'2024-01-20T12:00:09')
    write_lines(j.path, ls)
    with pytest.raises(JournalIntegrityError, match="line 2"):
        j.replay()


def test_10_rehashed_event_still_breaks_the_chain(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    ev = json.loads(ls[0])
    ev["event_timestamp"] = "2024-01-20T11:00:00.000000Z"
    ev["event_hash"] = event_hash(ev)                              # attacker recomputes this event's own hash
    ls[0] = canonical_bytes(ev) + b"\n"
    write_lines(j.path, ls)
    with pytest.raises(JournalIntegrityError, match="line 2.*previous_event_hash"):
        j.replay()


def test_11_deleted_event_detected(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    write_lines(j.path, [ls[0], ls[2]])
    with pytest.raises(JournalIntegrityError, match="previous_event_hash"):
        j.replay()


def test_11_tail_truncation_detected_only_with_expected_head(tmp_path):
    j = _two_event_journal(tmp_path)
    head = j.replay().head_hash
    write_lines(j.path, lines(j.path)[:2])
    j.replay()                                                     # a pure chain cannot see a cut tail …
    with pytest.raises(JournalIntegrityError, match="head"):
        j.replay(expected_head=head)                               # … an externally kept head can


def test_12_reordered_events_detected(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    write_lines(j.path, [ls[1], ls[0], ls[2]])
    with pytest.raises(JournalIntegrityError, match="previous_event_hash"):
        j.replay()


def test_13_broken_previous_event_hash_detected(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    ev = json.loads(ls[1])
    ev["previous_event_hash"] = "f" * 64
    ev["event_hash"] = event_hash(ev)
    ls[1] = canonical_bytes(ev) + b"\n"
    write_lines(j.path, ls)
    with pytest.raises(JournalIntegrityError, match="line 2.*previous_event_hash"):
        j.replay()


def test_inserted_event_detected(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    write_lines(j.path, [ls[0], ls[0], ls[1], ls[2]])
    with pytest.raises(JournalIntegrityError):
        j.replay()


def test_appending_to_a_corrupt_journal_is_refused(tmp_path):
    j = _two_event_journal(tmp_path)
    ls = lines(j.path)
    write_lines(j.path, [ls[0], ls[2]])
    before = j.path.read_bytes()
    with pytest.raises(JournalIntegrityError):
        j.append_thesis(rec(5), event_id=EVS[9])
    assert j.path.read_bytes() == before


# ------------------------------------------------------------------ 14–15: hashing, unicode

def test_14_deterministic_event_hashing(tmp_path):
    a, b = journal(tmp_path, "a.jsonl"), journal(tmp_path, "b.jsonl")
    for jj in (a, b):
        jj.append_thesis(rec(0), event_id=EVS[0])
        jj.append_outcome(outcome_for(rec(0)), event_id=EVS[1])
    assert a.path.read_bytes() == b.path.read_bytes()
    assert a.replay().head_hash == b.replay().head_hash
    ev = json.loads(lines(a.path)[0])
    assert event_hash(ev) == ev["event_hash"] and len(ev["event_hash"]) == 64


def test_15_unicode_payload(tmp_path):
    t = make_thesis(thesis_id=IDS[0])
    t = replace(t, prediction=replace(t.prediction, rationale="Narx o‘sish trendida — “kuchli” 📈 ü"))
    j = journal(tmp_path)
    j.append_thesis(seal_thesis(t), event_id=EVS[0])
    raw = j.path.read_bytes()
    assert "o‘sish".encode("utf-8") in raw and "📈".encode("utf-8") in raw
    assert j.replay().get(IDS[0]).record.thesis.prediction.rationale == t.prediction.rationale


# ------------------------------------------------------------------ 16–17: several theses, chronology

def test_16_17_multiple_independent_theses_in_order(tmp_path):
    j = journal(tmp_path)
    rs = [rec(i) for i in range(3)]
    for i, r in enumerate(rs):
        j.append_thesis(r, event_id=EVS[i])
    j.append_outcome(outcome_for(rs[2], hit_bars()), event_id=EVS[3])
    j.append_outcome(outcome_for(rs[0]), event_id=EVS[4])
    st = j.replay()
    assert [s.record.thesis.thesis_id for s in st.theses] == IDS[:3]
    assert [s.lifecycle for s in st.theses] == ["RESOLVED", "CREATED", "RESOLVED"]
    assert st.get(IDS[0]).outcome.status is OutcomeStatus.EXPIRED
    assert st.get(IDS[2]).outcome.status is OutcomeStatus.TARGET_HIT
    ts = [json.loads(x)["event_timestamp"] for x in lines(j.path)]
    assert ts == sorted(ts) and st.n_events == 5
    assert st == j.replay()                                        # replay is deterministic


def test_17_event_timestamps_must_not_go_backwards(tmp_path):
    clock = Clock()
    j = ThesisJournal(tmp_path / "j.jsonl", clock=clock)
    j.append_thesis(rec(0), event_id=EVS[0])
    clock.t -= timedelta(hours=1)
    with pytest.raises(JournalLifecycleError, match="event_timestamp"):
        j.append_thesis(rec(1), event_id=EVS[1])


# ------------------------------------------------------------------ 18: malformed lines

@pytest.mark.parametrize("bad", [b"not json\n", b"[1,2]\n", b'{"event_id":"x"}\n'])
def test_18_malformed_line(tmp_path, bad):
    j = _two_event_journal(tmp_path)
    write_lines(j.path, lines(j.path) + [bad])
    with pytest.raises(JournalCorruptError, match="line 4"):
        j.replay()


def test_18_partial_last_line_and_non_canonical_form(tmp_path):
    j = _two_event_journal(tmp_path)
    raw = j.path.read_bytes()
    j.path.write_bytes(raw[:-1])                                   # missing trailing newline (torn write)
    with pytest.raises(JournalCorruptError, match="newline"):
        j.replay()
    ls = raw.splitlines(keepends=True)
    pretty = json.dumps(json.loads(ls[0]), indent=1).replace("\n", " ").encode() + b"\n"
    write_lines(j.path, [pretty] + ls[1:])
    with pytest.raises(JournalCorruptError, match="canonical"):
        j.replay()


def test_unknown_event_type_and_schema_rejected(tmp_path):
    j = journal(tmp_path)
    j.append_thesis(rec(0), event_id=EVS[0])
    ev = json.loads(lines(j.path)[0])
    for field, value in (("event_type", "THESIS_DELETED"), ("schema_version", "thesis-journal/9")):
        bad = dict(ev, **{field: value})
        bad["event_hash"] = event_hash(bad)
        write_lines(j.path, [canonical_bytes(bad) + b"\n"])
        with pytest.raises(JournalCorruptError, match=field):
            j.replay()


# ------------------------------------------------------------------ 20–21: unresolved outcomes are not losses

@pytest.mark.parametrize("status,cut", [(OutcomeStatus.MISSING_DATA, "gap"), (OutcomeStatus.INSUFFICIENT_DATA, "end")])
def test_20_21_unresolved_outcomes_preserved_as_non_loss(tmp_path, status, cut):
    j = journal(tmp_path)
    r = rec(0)
    j.append_thesis(r, event_id=EVS[0])
    bars = [b for b in flat_bars() if b.session != WINDOW[1]] if cut == "gap" else flat_bars()[:2]
    o = outcome_for(r, bars)
    assert o.status is status
    j.append_outcome(o, event_id=EVS[1])
    s = j.replay().get(IDS[0])
    assert s.outcome.status is status and not s.outcome.is_final
    assert s.outcome.realized_r is None and s.outcome.exit_price is None
    ev = evaluate([s.outcome])
    assert ev.n_unresolved == 1 and ev.n_scored == 0 and ev.loss_rate is None
    # a non-final outcome may be followed by a later resolution of the same thesis
    j.append_outcome(outcome_for(r), event_id=EVS[2])
    s2 = j.replay().get(IDS[0])
    assert [x.outcome.status for x in s2.outcomes] == [status, OutcomeStatus.EXPIRED] and s2.outcome.is_final


# ------------------------------------------------------------------ serde round trip

def test_serde_round_trip_preserves_hashes():
    r = rec(0)
    t2 = thesis_from_obj(json.loads(canonical_bytes(r.thesis)))
    assert canonical_bytes(t2) == canonical_bytes(r.thesis) and t2.thesis_version == 1
    o = outcome_for(r, hit_bars())
    assert outcome_from_obj(json.loads(canonical_bytes(o))) == o
    with pytest.raises(ValueError):
        thesis_from_obj({**json.loads(canonical_bytes(r.thesis)), "extra": 1})
