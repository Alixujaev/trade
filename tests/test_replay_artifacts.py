"""tests/test_replay_artifacts.py: content-addressed replay artifacts (thesis/artifacts.py, thesis/market_input_serde.py).

Replays come from tests.test_historical_replay (mocked Alpaca transport, synthetic bars). No network.
"""

from __future__ import annotations

from dataclasses import replace
import os
import socket
import stat

import pytest

from tests.test_historical_replay import (IDS, MARKET_TIME, ResearchClock, fundamentals, retrieve, sharia)
from thesis import seal_thesis
from thesis.artifacts import (ArtifactIntegrityError, ArtifactMissingError, ArtifactStore, BundleConsistencyError,
                              check_bundle, persist_replay_artifacts, verify_replay_bundle)
from thesis.canonical import canonical_bytes, sha256_hex, thesis_sha256
from thesis.journal import ThesisJournal
from thesis.market_input import market_input_sha256
from thesis.replay import ReplayIds, run_replay
from thesis.replay_context import replay_context_sha256

OTHER = ReplayIds(replay_id="66666666-6666-4666-8666-666666666666",
                  snapshot_id="77777777-7777-4777-8777-777777777777",
                  thesis_id="88888888-8888-4888-8888-888888888888",
                  thesis_event_id="99999999-9999-4999-8999-999999999999",
                  outcome_event_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


def run(tmp_path, name="run", ids=IDS, store=True):
    clock = ResearchClock()
    j = ThesisJournal(tmp_path / name / "journal.jsonl", clock=clock)
    st = ArtifactStore(tmp_path / name / "artifacts") if store else None
    r = run_replay(journal=j, ids=ids, market_time=MARKET_TIME, price=retrieve(), benchmarks=(retrieve("SPY"),),
                   fundamentals=fundamentals(), sharia=sharia(), horizon_sessions=10, research_clock=clock,
                   artifact_store=st)
    return r, j, st


def writable(p):
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


def tree(root):
    return sorted((str(p.relative_to(root)), p.read_bytes()) for p in root.rglob("*.json"))


# ------------------------------------------------------------------ 1–4: round trips

def test_1_to_4_round_trips(tmp_path):
    r, _, st = run(tmp_path)
    cases = [("replay_context", r.context, replay_context_sha256(r.context)),
             ("market_input", r.snapshot, market_input_sha256(r.snapshot)),
             ("thesis", r.thesis, thesis_sha256(r.thesis)),
             ("outcome", r.outcome, sha256_hex(r.outcome))]
    for kind, obj, domain_sha in cases:
        sha = st.put(obj)                                                  # idempotent re-put
        assert sha == domain_sha                                           # filename == the hash already in use
        p = st.path(kind, sha)
        assert p.read_bytes() == canonical_bytes(obj)                      # file is exactly the canonical bytes
        loaded = st.get(kind, sha)
        assert canonical_bytes(loaded) == canonical_bytes(obj)
    assert st.get("market_input", r.snapshot_sha256) == r.snapshot         # full structural equality
    assert st.get("replay_context", r.replay_context_sha256) == r.context
    assert st.get("outcome", sha256_hex(r.outcome)) == r.outcome
    assert r.snapshot_sha256 == market_input_sha256(r.snapshot) and r.thesis_sha256 == thesis_sha256(r.thesis)


# ------------------------------------------------------------------ 5, 12: stability and determinism

def test_5_hash_stability(tmp_path):
    r, _, st = run(tmp_path)
    p = st.path("thesis", r.thesis_sha256)
    before = p.read_bytes()
    assert st.put(r.thesis) == r.thesis_sha256 and p.read_bytes() == before


def test_12_deterministic_repeated_persistence(tmp_path):
    _, _, a = run(tmp_path, "a")
    _, _, b = run(tmp_path, "b")
    ta, tb = tree(a.root), tree(b.root)
    assert ta == tb and len(ta) == 4
    assert (tmp_path / "a" / "journal.jsonl").read_bytes() == (tmp_path / "b" / "journal.jsonl").read_bytes()


# ------------------------------------------------------------------ 6–8: tamper, missing, journal mismatch

@pytest.mark.parametrize("edit", ["value", "broken_json"])
def test_6_tampered_artifact_rejected(tmp_path, edit):
    r, j, st = run(tmp_path)
    p = st.path("market_input", r.snapshot_sha256)
    writable(p)
    data = p.read_bytes()
    p.write_bytes(data.replace(b'"source":"alpaca', b'"source":"xlpaca', 1) if edit == "value" else data[:-5])
    with pytest.raises(ArtifactIntegrityError, match="hashes to"):           # not a JSON parse error
        st.get("market_input", r.snapshot_sha256)
    with pytest.raises(ArtifactIntegrityError):
        verify_replay_bundle(st, j.replay(), IDS.thesis_id)
    with pytest.raises(ArtifactIntegrityError, match="different bytes"):
        st.put(r.snapshot)                                                  # never overwrites a tampered file


def test_7_missing_artifact_rejected(tmp_path):
    r, j, st = run(tmp_path)
    p = st.path("market_input", r.snapshot_sha256)
    writable(p)
    p.unlink()
    with pytest.raises(ArtifactMissingError, match="market_input"):
        verify_replay_bundle(st, j.replay(), IDS.thesis_id)
    q = st.path("outcome", sha256_hex(r.outcome))
    writable(q)
    q.unlink()
    st.put(r.snapshot)
    with pytest.raises(ArtifactMissingError, match="outcome"):
        verify_replay_bundle(st, j.replay(), IDS.thesis_id)


def test_8_journal_reference_mismatch_rejected(tmp_path):
    _, j_a, _ = run(tmp_path, "a")
    _, _, st_b = run(tmp_path, "b", ids=OTHER)
    with pytest.raises(ArtifactMissingError):                               # store of another replay
        verify_replay_bundle(st_b, j_a.replay(), IDS.thesis_id)
    r_a, _, st_a = run(tmp_path, "c")
    r_b, _, _ = run(tmp_path, "d", ids=OTHER)
    p = st_a.path("thesis", r_a.thesis_sha256)                              # swap in another valid thesis
    writable(p)
    p.write_bytes(canonical_bytes(r_b.thesis))
    with pytest.raises(ArtifactIntegrityError):
        verify_replay_bundle(st_a, j_a.replay(), IDS.thesis_id)
    with pytest.raises(BundleConsistencyError, match="not in the journal"):
        verify_replay_bundle(st_b, j_a.replay(), OTHER.thesis_id)


# ------------------------------------------------------------------ 9: cross-object consistency

def test_9_context_snapshot_thesis_mismatch_rejected(tmp_path):
    a, _, _ = run(tmp_path, "a")
    b, _, _ = run(tmp_path, "b", ids=OTHER)
    assert check_bundle(a.context, a.snapshot, a.thesis, (a.outcome,)) == []
    assert any("snapshot sha256 differs" in x for x in check_bundle(a.context, b.snapshot, a.thesis))
    assert any("replay reference" in x for x in check_bundle(a.context, a.snapshot, b.thesis))
    assert any("does not belong" in x for x in check_bundle(a.context, a.snapshot, a.thesis, (b.outcome,)))
    shifted = replace(a.context, research_time=a.context.market_time)          # valid alone, but hash changes
    assert any("replay reference" in x for x in check_bundle(shifted, a.snapshot, a.thesis))


# ------------------------------------------------------------------ 10–11: unresolved and resolved bundles

def test_10_unresolved_replay_without_outcome(tmp_path):
    r, _, _ = run(tmp_path, "src", store=False)
    st = ArtifactStore(tmp_path / "u" / "artifacts")
    j = ThesisJournal(tmp_path / "u" / "journal.jsonl", clock=ResearchClock())
    persist_replay_artifacts(st, context=r.context, snapshot=r.snapshot, thesis=r.thesis)
    j.append_thesis(seal_thesis(r.thesis), event_id=IDS.thesis_event_id, replay_context=r.context)
    b = verify_replay_bundle(st, j.replay(), IDS.thesis_id)
    assert b.outcomes == () and b.outcome is None and b.outcome_sha256s == ()
    assert b.context.market_time == MARKET_TIME and b.context_sha256 == r.replay_context_sha256


def test_11_resolved_replay_with_outcome(tmp_path):
    r, j, st = run(tmp_path)
    b = verify_replay_bundle(st, j.replay(), IDS.thesis_id)
    assert b.outcome == r.outcome and b.outcome_sha256s == (sha256_hex(r.outcome),)
    assert (b.context_sha256, b.snapshot_sha256, b.thesis_sha256) == (r.replay_context_sha256, r.snapshot_sha256,
                                                                      r.thesis_sha256)
    assert b.context.market_time == r.market_time and b.context.research_time == r.research_time
    assert b.context.mode == "HISTORICAL_REPLAY" and b.context.historical_data_mode == r.historical_data_mode
    assert b.snapshot.created_at == MARKET_TIME and b.thesis.created_at == MARKET_TIME


# ------------------------------------------------------------------ 13: no network

def test_13_no_network_access(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    import requests
    monkeypatch.setattr(requests, "get", refuse)
    r, j, st = run(tmp_path)
    assert verify_replay_bundle(st, j.replay(), IDS.thesis_id).thesis_sha256 == r.thesis_sha256
