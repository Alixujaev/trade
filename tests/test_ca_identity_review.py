"""tests/test_ca_identity_review.py: committed identity reviews in the replay corporate-action path (A-N).

Offline. Review records live in a throwaway git repository (same pattern as tests/test_day18d_v203.py) and are
loaded ONLY through acquisition/v2/review_records.load. The AMD<-XLNX reproduction uses the stored Stage R + Stage H
provider payloads (skipped when absent); every synthetic case runs without them. No network.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
import json
import os
import stat
import subprocess

import pytest

from acquisition.v2.contract import CA_QUERY_ALIASES, PINNED_ALIASES, PROTOCOL_VERSION_004
from config.day_universe import FROZEN_DAY_UNIVERSE
from data.alpaca_corporate_actions import SOURCE
from tests.test_ca_identity_diagnostic import AMD_XLNX, FILES, records as stored_records
from thesis.artifacts import ArtifactStore, BundleConsistencyError, verify_replay_bundle
from thesis.ca_review import (CA_REVIEW_EVIDENCE_KIND, CorporateActionReviewError, build_ca_snapshot,
                              resolve_snapshot, review_identity, split_inputs_from_snapshot, validate_identity_review)
from thesis.canonical import sha256_hex
from thesis.splits import SplitInputError

UTC = timezone.utc
AT = datetime(2026, 11, 17, tzinfo=UTC)
stored = pytest.mark.skipif(not all(p.exists() for p in FILES), reason="local Stage R/H snapshots not present")


# ------------------------------------------------------------------ helpers

def snap(symbols, recs):
    syms = sorted(set(symbols))
    return build_ca_snapshot(recs, symbols=syms, queried=sorted(set(syms) | set(CA_QUERY_ALIASES)),
                             pinned_aliases=PINNED_ALIASES, first=date(2018, 1, 2), last=date(2026, 6, 2),
                             source=SOURCE)


def merger(cid, acquirer, acq_cusip, day="2023-03-01", acquiree="ZZZZ", ca_type="stock_mergers"):
    return {"ca_type": ca_type, "id": cid, "event_date": day, "effective_date": day, "process_date": day,
            "acquirer_symbol": acquirer, "acquirer_cusip": acq_cusip, "acquirer_rate": 1.0,
            "acquiree_symbol": acquiree, "acquiree_cusip": "222222222", "acquiree_rate": 0.5}


SYN = [merger("m-casef", "CASEF", "111111111"), merger("m-other", "OTHR", "333333333", day="2023-04-03")]


@pytest.fixture()
def env(tmp_path):
    repo = tmp_path / "repo"
    rec_dir = repo / "artifacts" / "reviews" / "replay_ca"
    rec_dir.mkdir(parents=True)
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                 ["config", "core.autocrlf", "false"], ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    return {"repo": repo, "rec_dir": rec_dir, "store": ArtifactStore(tmp_path / "store")}


def record(s, *, rid="rv1", entity, event_date, ca_id, decision="SAME_ENTITY", bound=None):
    sha = bound or sha256_hex(s)
    return {"record_id": rid, "item_type": "IDENTITY_UNVERIFIED",
            "item_key": {"entity": entity, "event_date": event_date, "ca_id": ca_id},
            "source_snapshot_manifest_sha256": sha, "protocol_version": PROTOCOL_VERSION_004,
            "evidence": [{"type": "same_provider_record",
                          "reference": f"snapshot:ca_snapshot/{sha256_hex(s)}.json#id={ca_id}",
                          "retrieved_utc": "2026-11-17T00:00:00Z", "sha256": sha256_hex(s)}],
            "decision": decision, "reasoning": "test reasoning", "reviewer": "protocol owner (test)",
            "decided_utc": "2026-11-17T00:00:00Z", "supersedes": None}


def put(env, rec, commit=True, name=None):
    p = env["rec_dir"] / f"{name or rec['record_id']}.json"
    p.write_bytes(json.dumps(rec, indent=1).encode("utf-8"))
    if commit:
        subprocess.run(["git", "add", "-A"], cwd=env["repo"], check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", p.stem], cwd=env["repo"], check=True, capture_output=True)
    return p


def run(env, s, with_reviews=True):
    env["store"].put(s)
    identity, _ = resolve_snapshot(s)
    rv = review_identity(s, identity, records_dir=env["rec_dir"] if with_reviews else None, repo_root=env["repo"],
                         snapshot_root=env["store"].root)
    return rv, (lambda: split_inputs_from_snapshot(s, rv, retrieved_at=AT))


def syn(env, **kw):
    s = snap(("CASEF", "OTHR", "SPY"), SYN[:1] if kw.pop("single", True) else SYN)
    return s


# ------------------------------------------------------------------ A-I, J: synthetic

def test_A_no_review_record_blocks(env):
    s = syn(env)
    rv, go = run(env, s)
    assert [(i.entity, i.original_status, i.final_status, i.review_record_id) for i in rv.items] == \
        [("CASEF", "IDENTITY_UNVERIFIED", "BLOCKING", None)]
    with pytest.raises(SplitInputError, match="identity-unverified"):
        go()


def test_B_valid_same_entity_clears_exact_item(env):
    s = syn(env)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"))
    rv, go = run(env, s)
    (i,) = rv.items
    assert (i.review_record_id, i.review_decision, i.final_status, i.reviewed_snapshot_sha256) == \
        ("rv1", "SAME_ENTITY", "RESOLVED", sha256_hex(s))
    assert go().events == () and validate_identity_review(rv, s) == rv.cleared()


@pytest.mark.parametrize("field,value", [("ca_id", "m-wrong"), ("entity", "OTHR"), ("event_date", "2023-03-02")])
def test_C_D_E_wrong_item_key_does_not_apply(env, field, value):
    s = syn(env)
    key = {"entity": "CASEF", "event_date": "2023-03-01", "ca_id": "m-casef", field: value}
    put(env, record(s, **key))
    rv, go = run(env, s)
    assert rv.items[0].final_status == "BLOCKING" and rv.items[0].review_record_id is None
    assert "item_key matches no open item" in json.dumps(rv.invalid_review_files)
    with pytest.raises(SplitInputError):
        go()


def test_F_wrong_snapshot_hash_does_not_apply(env):
    s = syn(env)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef", bound="b" * 64))
    rv, go = run(env, s)
    assert rv.items[0].final_status == "BLOCKING"
    assert "does not match the evaluated snapshot" in json.dumps(rv.invalid_review_files)
    with pytest.raises(SplitInputError):
        go()


def test_F2_live_payload_differs_review_not_applied(env):
    s = syn(env)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"))
    changed = snap(("CASEF", "OTHR", "SPY"), [dict(SYN[0], acquiree_rate=0.51)])   # provider revised the record
    assert sha256_hex(changed) != sha256_hex(s)
    rv, go = run(env, changed)
    assert rv.items[0].final_status == "BLOCKING"
    with pytest.raises(SplitInputError):
        go()


def test_G_uncommitted_review_does_not_apply(env):
    s = syn(env)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"), commit=False)
    rv, go = run(env, s)
    assert rv.items[0].final_status == "BLOCKING" and "not committed" in json.dumps(rv.invalid_review_files)
    with pytest.raises(SplitInputError):
        go()


def test_H_modified_review_does_not_apply(env):
    s = syn(env)
    p = put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"))
    p.write_bytes(p.read_bytes().replace(b"test reasoning", b"edited reasoning"))
    rv, go = run(env, s)
    assert rv.items[0].final_status == "BLOCKING" and "committed blob" in json.dumps(rv.invalid_review_files)
    with pytest.raises(SplitInputError):
        go()


def test_I_different_entity_excludes_never_same(env):
    s = syn(env)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef", decision="DIFFERENT_ENTITY"))
    rv, go = run(env, s)
    (i,) = rv.items
    assert (i.review_decision, i.final_status) == ("DIFFERENT_ENTITY", "RESOLVED_EXCLUDED")
    assert go().events_for("CASEF") == ()                                   # nothing attributed to the entity
    identity, _ = resolve_snapshot(s)
    assert not [a for a in identity["assignments"] if a["id"] == "m-casef"]  # still not assigned (rule 4a unchanged)


def test_I2_same_entity_only_for_acquirer_side(env):
    s = snap(("CASEF", "SPY"), [merger("m-acq", "ZZZZ", "222222222", acquiree="CASEF") |
                                {"acquiree_cusip": "111111111", "acquirer_cusip": "999999999"}])
    identity, _ = resolve_snapshot(s)
    (u,) = identity["identity_unverified_records"]
    assert u["role"] == "acquiree"
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-acq"))
    rv, go = run(env, s)
    assert (rv.items[0].review_decision, rv.items[0].final_status) == ("SAME_ENTITY", "BLOCKING")
    with pytest.raises(SplitInputError):
        go()


def test_J_multiple_unverified_only_reviewed_one_cleared(env):
    s = syn(env, single=False)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"))
    rv, go = run(env, s)
    assert {(i.entity, i.final_status) for i in rv.items} == {("CASEF", "RESOLVED"), ("OTHR", "BLOCKING")}
    with pytest.raises(SplitInputError):
        go()
    with pytest.raises(CorporateActionReviewError, match="BLOCKING"):
        validate_identity_review(rv, s)


# ------------------------------------------------------------------ K, L: stored provider payload

@stored
def test_K_five_symbol_baseline_unchanged(env):
    s = snap(("AAPL", "MSFT", "NVDA", "AMZN", "META", "SPY"), stored_records())
    rv, go = run(env, s)
    assert rv is None
    assert [(e.symbol, e.ex_date.isoformat(), e.q) for e in go().events] == [
        ("AAPL", "2020-08-31", 4.0), ("AMZN", "2022-06-06", 20.0), ("NVDA", "2021-07-20", 4.0),
        ("NVDA", "2024-06-10", 10.0)]


@stored
def test_L_amd_xlnx_cleared_only_by_the_matching_committed_review(env):
    s = snap(tuple(FROZEN_DAY_UNIVERSE) + ("SPY",), stored_records())
    rv, go = run(env, s)
    assert [(i.entity, i.ca_id, i.final_status) for i in rv.items] == [("AMD", AMD_XLNX, "BLOCKING")]
    with pytest.raises(SplitInputError, match="identity-unverified"):
        go()
    put(env, record(s, rid="amd-xlnx-replay", entity="AMD", event_date="2022-02-14", ca_id=AMD_XLNX))
    rv, go = run(env, s)
    assert [(i.review_record_id, i.final_status) for i in rv.items] == [("amd-xlnx-replay", "RESOLVED")]
    without_amd = split_inputs_from_snapshot(snap([t for t in FROZEN_DAY_UNIVERSE if t != "AMD"] + ["SPY"],
                                                  stored_records()), None, retrieved_at=AT)
    assert go().events == without_amd.events and go().events_for("AMD") == ()


# ------------------------------------------------------------------ M, N: replay provenance + tampering

@pytest.fixture()
def reviewed_replay(env, tmp_path):
    from tests.test_case_f_outcome_window_split import FETCHED, IDS, replay, series
    s = snap(("CASEF", "SPY"), SYN[:1])
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"))
    rv, _ = run(env, s)
    si = replace(split_inputs_from_snapshot(s, rv, retrieved_at=FETCHED), ca_snapshot=s, identity_review=rv)
    store = ArtifactStore(tmp_path / "art")
    r = replay(tmp_path / "rp", series(), si, store=store)
    from thesis.journal import ThesisJournal
    return store, ThesisJournal(tmp_path / "rp" / "j.jsonl").replay(), IDS.thesis_id, r, rv, s


def test_M_provenance_persisted_and_verified(reviewed_replay):
    store, js, tid, r, rv, s = reviewed_replay
    ref = [x for x in r.thesis.evidence if x.kind == CA_REVIEW_EVIDENCE_KIND]
    assert len(ref) == 1 and ref[0].value == sha256_hex(rv) and "rv1" in ref[0].note
    assert store.get("ca_identity_review", sha256_hex(rv)) == rv and store.get("ca_snapshot", sha256_hex(s)) == s
    verify_replay_bundle(store, js, tid)
    (i,) = rv.items
    assert (i.original_status, i.review_record_id, i.review_decision, i.reviewed_snapshot_sha256, i.final_status) == \
        ("IDENTITY_UNVERIFIED", "rv1", "SAME_ENTITY", sha256_hex(s), "RESOLVED")


def _writable(p):
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


def test_N_tampered_review_artifact_detected(reviewed_replay):
    store, js, tid, r, rv, s = reviewed_replay
    p = store.path("ca_identity_review", sha256_hex(rv))
    _writable(p)
    p.write_bytes(p.read_bytes().replace(b"RESOLVED", b"RESOLVEX", 1))
    with pytest.raises(BundleConsistencyError, match="ArtifactIntegrityError.*modified"):
        verify_replay_bundle(store, js, tid)


def test_N_tampered_snapshot_detected(reviewed_replay):
    store, js, tid, r, rv, s = reviewed_replay
    p = store.path("ca_snapshot", sha256_hex(s))
    _writable(p)
    p.write_bytes(p.read_bytes().replace(b"111111111", b"111111112"))
    with pytest.raises(BundleConsistencyError, match="identity review"):
        verify_replay_bundle(store, js, tid)


def test_N_forged_audit_trail_rejected(reviewed_replay):
    store, js, tid, r, rv, s = reviewed_replay
    (i,) = rv.items
    forged_text = replace(rv, items=(replace(i, review_record_text=i.review_record_text.replace("rv1", "rv2")),))
    with pytest.raises(CorporateActionReviewError, match="blob hash"):
        validate_identity_review(forged_text, s)
    forged_status = replace(rv, items=(replace(i, review_decision="DIFFERENT_ENTITY"),))
    with pytest.raises(CorporateActionReviewError):
        validate_identity_review(forged_status, s)
    other = snap(("CASEF", "SPY"), [dict(SYN[0], acquiree_rate=0.51)])
    with pytest.raises(CorporateActionReviewError, match="not bound"):
        validate_identity_review(rv, other)


# ------------------------------------------------------------------ end-to-end through fetch_split_inputs (fake HTTP)

def _fake_http(body):
    from acquisition.v2.http import HttpClient
    from tests.test_alpaca_history import Resp
    return HttpClient("k", "s", get=lambda url, params=None, headers=None, timeout=None: Resp(200, body),
                      sleep=lambda s: None)


def test_fetch_persists_snapshot_and_applies_only_committed_review(env):
    from data.alpaca_corporate_actions import fetch_split_inputs
    m = {k: v for k, v in SYN[0].items() if k != "ca_type"}
    body = {"corporate_actions": {"stock_mergers": [m]}, "next_page_token": None}
    kw = dict(first=date(2018, 1, 2), last=date(2026, 6, 2), clock=lambda: AT, snapshot_store=env["store"],
              review_dir=env["rec_dir"], repo_root=env["repo"])
    with pytest.raises(SplitInputError) as ei:                             # no review yet: fail closed
        fetch_split_inputs(_fake_http(body), ["CASEF", "SPY"], **kw)
    sha = ei.value.ca_snapshot_sha256
    assert env["store"].list("ca_snapshot") == [sha]                       # snapshot persisted before the gate
    assert [(i["entity"], i["ca_id"], i["final_status"]) for i in ei.value.open_identity_items] == \
        [("CASEF", "m-casef", "BLOCKING")]
    s = env["store"].get("ca_snapshot", sha)
    put(env, record(s, entity="CASEF", event_date="2023-03-01", ca_id="m-casef"))
    si, meta = fetch_split_inputs(_fake_http(body), ["CASEF", "SPY"], **kw)
    assert meta["ca_snapshot_sha256"] == sha and si.identity_review.snapshot_sha256 == sha
    assert meta["identity_review"] == [{"entity": "CASEF", "ca_id": "m-casef", "review_record_id": "rv1",
                                        "decision": "SAME_ENTITY", "final_status": "RESOLVED"}]
    with pytest.raises(SplitInputError):                                    # no review dir: legacy fail closed
        fetch_split_inputs(_fake_http(body), ["CASEF", "SPY"], first=date(2018, 1, 2), last=date(2026, 6, 2),
                           clock=lambda: AT)
