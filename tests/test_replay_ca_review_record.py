"""tests/test_replay_ca_review_record.py: the committed replay CA review amd-xlnx-replayca-9f7e4444-20261117.

Evaluated with the real loader (acquisition/v2/review_records.load via thesis/ca_review.review_identity) against the
persisted live snapshot 9f7e4444... (local, untracked run directory; skipped when absent). Negative cases use mutated
COPIES of the committed record in a throwaway git repository; the real record and snapshot are never modified.
No network.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import subprocess

import pytest

from scripts.pilot_replay_alpaca import REPLAY_CA_REVIEW_DIR, ROOT
from thesis.artifacts import ArtifactStore
from thesis.ca_review import (build_ca_snapshot, item_key, resolve_snapshot, review_identity,
                              split_inputs_from_snapshot, validate_identity_review)
from thesis.canonical import sha256_hex
from thesis.splits import SplitInputError

SHA = "9f7e4444255dea47946595240ca8c4237cd11f0dace1d5bb6c524b713f9822c8"
CA = "15459aa5-b297-4e33-9624-c9d59b75ba46"
RID = "amd-xlnx-replayca-9f7e4444-20261117"
RECORD = REPLAY_CA_REVIEW_DIR / f"{RID}.json"
RUN = ROOT / "artifacts" / "pilot_replay" / "robustness-v1_20261117T121334Z" / "batch" / "artifacts"
AT = datetime(2026, 11, 17, 13, tzinfo=timezone.utc)
pytestmark = pytest.mark.skipif(not (RUN / "ca_snapshot" / f"{SHA}.json").exists(),
                                reason="local live robustness-v1 snapshot not present")


@pytest.fixture(scope="module")
def live():
    store = ArtifactStore(RUN)
    snap = store.get("ca_snapshot", SHA)                                  # hash + canonical verified, read-only
    return store, snap


def evaluate(snap, records_dir, repo, snapshot_root):
    identity, _ = resolve_snapshot(snap)
    rv = review_identity(snap, identity, records_dir=records_dir, repo_root=repo, snapshot_root=snapshot_root)
    return rv, (lambda: split_inputs_from_snapshot(snap, rv, retrieved_at=AT))


# ------------------------------------------------------------------ 2-5: the committed record itself

def test_committed_record_loads_binds_and_resolves(live):
    store, snap = live
    assert sha256_hex(snap) == SHA
    rv, go = evaluate(snap, REPLAY_CA_REVIEW_DIR, ROOT, store.root)
    assert rv.invalid_review_files == ()
    (i,) = rv.items
    assert item_key(i.entity, i.event_date, i.ca_id) == f"IDENTITY_UNVERIFIED|entity=AMD|event_date=2022-02-14|ca_id={CA}"
    assert (i.review_record_id, i.review_decision, i.reviewed_snapshot_sha256, i.final_status) == \
        (RID, "SAME_ENTITY", SHA, "RESOLVED")
    rec = json.loads(RECORD.read_bytes())
    assert rec["source_snapshot_manifest_sha256"] == SHA and rec["item_key"]["ca_id"] == CA
    assert rec["evidence"][0]["reference"] == f"snapshot:ca_snapshot/{SHA}.json#id={CA}"
    si = go()
    assert si.events_for("AMD") == () and validate_identity_review(rv, snap) == rv.cleared()


def test_without_the_review_the_item_still_blocks(live):
    store, snap = live
    rv, go = evaluate(snap, None, None, None)
    assert rv.items[0].final_status == "BLOCKING"
    with pytest.raises(SplitInputError, match="identity-unverified"):
        go()


def test_record_is_committed_byte_exact():
    blob = subprocess.run(["git", "show", f"HEAD:artifacts/reviews/replay_ca/{RID}.json"], cwd=ROOT,
                          capture_output=True, check=True).stdout
    assert blob == RECORD.read_bytes() and b"\r" not in blob


# ------------------------------------------------------------------ 6-10: mutated copies in a throwaway repo

@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    d = r / "artifacts" / "reviews" / "replay_ca"
    d.mkdir(parents=True)
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                 ["config", "core.autocrlf", "false"], ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git", *args], cwd=r, check=True, capture_output=True)
    return r, d


def put(repo, obj, commit=True):
    r, d = repo
    p = d / f"{obj['record_id']}.json"
    p.write_bytes((json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    if commit:
        subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=r, check=True, capture_output=True)
    return p


def copy(**over):
    rec = json.loads(RECORD.read_bytes())
    rec.update(over)
    return rec


def blocked(live, repo, reason):
    store, snap = live
    rv, go = evaluate(snap, repo[1], repo[0], store.root)
    assert rv.items[0].final_status == "BLOCKING" and reason in json.dumps(rv.invalid_review_files)
    with pytest.raises(SplitInputError):
        go()


def test_exact_copy_in_fresh_repo_also_valid(live, repo):
    put(repo, copy())
    store, snap = live
    rv, go = evaluate(snap, repo[1], repo[0], store.root)
    assert rv.items[0].final_status == "RESOLVED" and go()


def test_wrong_snapshot_hash_rejected(live, repo):
    put(repo, copy(source_snapshot_manifest_sha256="0" * 64))
    blocked(live, repo, "does not match the evaluated snapshot")


def test_wrong_ca_id_rejected(live, repo):
    put(repo, copy(item_key={"entity": "AMD", "event_date": "2022-02-14", "ca_id": CA[:-1] + "0"}))
    blocked(live, repo, "item_key matches no open item")


def test_modified_evidence_rejected(live, repo):
    rec = copy()
    rec["evidence"][0]["sha256"] = "1" * 64                                 # no longer the snapshot file hash
    put(repo, rec)
    blocked(live, repo, "sha256 does not match the referenced snapshot file")


def test_modified_after_commit_rejected(live, repo):
    p = put(repo, copy())
    p.write_bytes(p.read_bytes().replace(b"SAME_ENTITY", b"SAME_ENTITY ", 1))
    blocked(live, repo, "committed blob")


def test_uncommitted_rejected(live, repo):
    put(repo, copy(), commit=False)
    blocked(live, repo, "not committed")


def test_review_does_not_clear_an_unrelated_unverified_record(live, repo, tmp_path):
    store, snap = live
    extra = {"ca_type": "stock_mergers", "id": "synthetic-adbe-merger", "event_date": "2023-03-01",
             "effective_date": "2023-03-01", "process_date": "2023-03-01", "acquirer_symbol": "ADBE",
             "acquirer_cusip": "00724F101", "acquirer_rate": 1.0, "acquiree_symbol": "ZZZZ",
             "acquiree_cusip": "222222222", "acquiree_rate": 0.5}
    s2 = build_ca_snapshot(list(snap.records) + [extra], symbols=snap.symbols, queried=snap.queried,
                           pinned_aliases=snap.pinned_aliases, first=snap.window_first, last=snap.window_last,
                           source=snap.source)
    st2 = ArtifactStore(tmp_path / "s2")
    st2.put(s2)
    sha2 = sha256_hex(s2)
    rec = copy(source_snapshot_manifest_sha256=sha2)                       # test-only re-binding of a COPY
    rec["evidence"][0].update(reference=f"snapshot:ca_snapshot/{sha2}.json#id={CA}", sha256=sha2)
    put(repo, rec)
    rv, go = evaluate(s2, repo[1], repo[0], st2.root)
    assert {(i.entity, i.final_status) for i in rv.items} == {("AMD", "RESOLVED"), ("ADBE", "BLOCKING")}
    with pytest.raises(SplitInputError):
        go()
    rv_real, _ = evaluate(s2, REPLAY_CA_REVIEW_DIR, ROOT, st2.root)      # the real record does not bind to s2
    assert all(i.final_status == "BLOCKING" for i in rv_real.items)
