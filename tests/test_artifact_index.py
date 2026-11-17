"""tests/test_artifact_index.py: indexed outcome-basis lookup == the full-scan reference implementation.

Same records, same order, same errors for: normal, unrelated records present, missing record, duplicate record,
tampered relevant record, tampered unrelated record (detected on re-listing because its stat changed), vanished file.
The index only narrows candidates; matched records are re-read through ArtifactStore.get (hash-verified). No network.
"""

from __future__ import annotations

from dataclasses import replace
import os
import stat

import pytest

from tests.test_case_f_outcome_window_split import IDS, replay, series, split_inputs
from thesis.artifacts import (ArtifactError, ArtifactStore, BundleConsistencyError, _outcome_basis_by_scan,
                              verify_replay_bundle)
from thesis.canonical import sha256_hex
from thesis.journal import ThesisJournal


@pytest.fixture(scope="module")
def two_replays(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("idx")
    store = ArtifactStore(tmp / "art")
    a = replay(tmp / "a", series({5: (100.0, 105.0, 99.5, 104.5)}, [(2, 4.0)]), split_inputs([(2, 4.0)]), store)
    b = replay(tmp / "b", series(splits=[(3, 2.0)]), split_inputs([(3, 2.0)]), store)     # unrelated record
    return tmp, a, b


def fresh(tmp, sub, a):
    """Copy the store into a new directory (tests mutate it)."""
    import shutil
    dst = tmp / sub
    shutil.copytree(tmp / "art", dst)
    for p in dst.rglob("*.json"):
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    return ArtifactStore(dst)


def both(store, a):
    o, t = (sha256_hex(a.outcome),), sha256_hex(a.thesis)
    def run(f):
        try:
            return ("ok", f(store, o, t))
        except ArtifactError as exc:
            return (type(exc).__name__, str(exc))
    return run(lambda s, o, t: s.outcome_basis_records(o, t)), run(_outcome_basis_by_scan)


def test_normal_with_unrelated_records(two_replays):
    tmp, a, b = two_replays
    st = ArtifactStore(tmp / "art")
    idx, scan = both(st, a)
    assert idx == scan and idx[0] == "ok" and len(idx[1]) == 1 and idx[1][0] == a.outcome_basis
    assert both(st, a) == (idx, scan)                                     # second (warm-index) call identical


def test_missing_record(two_replays):
    tmp, a, _ = two_replays
    st = fresh(tmp, "missing", a)
    both(st, a)                                                           # warm the index first
    sha = sha256_hex(a.outcome_basis)
    st.path("outcome_basis", sha).unlink()
    idx, scan = both(st, a)
    assert idx == scan == ("ok", ())
    st2 = ArtifactStore(st.root)
    with pytest.raises(BundleConsistencyError, match="exactly one outcome-basis record, found 0"):
        verify_replay_bundle(st2, ThesisJournal(tmp / "a" / "j.jsonl").replay(), IDS.thesis_id)


def test_duplicate_record(two_replays):
    tmp, a, _ = two_replays
    st = fresh(tmp, "dup", a)
    both(st, a)
    st.put(replace(a.outcome_basis, method_sha256="0" * 64))              # second record, same outcome/thesis
    idx, scan = both(st, a)
    assert idx == scan and len(idx[1]) == 2


@pytest.mark.parametrize("which", ["relevant", "unrelated"])
def test_tampered_record_raises_identically(two_replays, which):
    tmp, a, b = two_replays
    st = fresh(tmp, f"tamper_{which}", a)
    both(st, a)                                                           # indexed before the tamper
    target = a.outcome_basis if which == "relevant" else b.outcome_basis
    p = st.path("outcome_basis", sha256_hex(target))
    data = p.read_bytes()
    p.write_bytes(data.replace(b'"basis":"thesis_market_time"', b'"basis":"thesis_market_tim3"'))
    idx, scan = both(st, a)
    assert idx == scan and idx[0] == "ArtifactIntegrityError"


def test_bundle_verification_identical_with_scan(two_replays, monkeypatch):
    tmp, a, _ = two_replays
    js = ThesisJournal(tmp / "a" / "j.jsonl").replay()
    via_index = verify_replay_bundle(ArtifactStore(tmp / "art"), js, IDS.thesis_id)
    monkeypatch.setattr(ArtifactStore, "outcome_basis_records",
                        lambda self, o, t: _outcome_basis_by_scan(self, o, t))
    via_scan = verify_replay_bundle(ArtifactStore(tmp / "art"), js, IDS.thesis_id)
    assert via_index == via_scan
