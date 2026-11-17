"""thesis/ca_review.py: corporate-action snapshot + committed identity-review integration for replay split inputs.

No second corporate-action pipeline and no second review system:
- identity:  acquisition/v2/identity.py::resolve (rule 4a unchanged)
- events:    acquisition/v2/events.py::normalise
- reviews:   acquisition/v2/review_records.py::load (git-committed, evidence-checked, item-key-matched, bound to the
             evaluated snapshot hash via source_snapshot_manifest_sha256)
- semantics: acquisition/v2/reviews.py (SAME_ENTITY resolves only an ACQUIRER-side merger; DIFFERENT_ENTITY ->
             RESOLVED_EXCLUDED; anything else stays BLOCKING)

CorporateActionSnapshot is the exact boundary-filtered record list the replay used, canonicalised and content-addressed
(the retrieval instant is NOT part of it, so an identical provider payload re-fetched later has the same hash; any
difference -> different hash -> a review bound to the old hash does not apply). A review applies only when its
source_snapshot_manifest_sha256 equals this snapshot's SHA-256 and its 'snapshot:' evidence hash-verifies against the
persisted snapshot file (ArtifactStore layout ca_snapshot/<sha>.json).

IdentityReviewRecord is the audit trail persisted with every replay whose split inputs needed a review: per unverified
item the original status, review record id / decision / committed blob SHA-256 / full committed bytes, the reviewed
snapshot hash and the final status. validate_identity_review() re-derives it offline (artifact verification).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
from typing import Any

from thesis.canonical import canonical_bytes, sha256_hex

CA_SNAPSHOT_SCHEMA_VERSION = "ca-snapshot/1.0"
CA_REVIEW_SCHEMA_VERSION = "ca-identity-review/1.0"
CA_REVIEW_EVIDENCE_KIND = "corporate_action_identity_review"
ORIGINAL_STATUS = "IDENTITY_UNVERIFIED"
FINAL_STATUSES = ("RESOLVED", "RESOLVED_EXCLUDED", "BLOCKING")


class CorporateActionReviewError(ValueError):
    pass


@dataclass(frozen=True)
class CorporateActionSnapshot:
    schema_version: str
    source: str
    data_quality: str
    window_first: date
    window_last: date
    symbols: tuple[str, ...]            # identity entities
    queried: tuple[str, ...]            # CA query keys (symbols + aliases)
    pinned_aliases: tuple[dict, ...]
    records: tuple[dict, ...]           # boundary-filtered provider records, canonical form, sorted (event_date, id)


@dataclass(frozen=True)
class IdentityReviewItem:
    entity: str
    event_date: str
    ca_id: str
    ca_type: str
    role: str
    original_status: str                # IDENTITY_UNVERIFIED
    review_record_id: str | None
    review_decision: str | None
    review_blob_sha256: str | None      # SHA-256 of the committed record bytes
    review_record_text: str | None      # the committed record bytes (UTF-8), for offline re-validation
    reviewed_snapshot_sha256: str | None
    final_status: str                   # RESOLVED | RESOLVED_EXCLUDED | BLOCKING


@dataclass(frozen=True)
class IdentityReviewRecord:
    schema_version: str
    snapshot_sha256: str
    records_dir: str
    items: tuple[IdentityReviewItem, ...]
    invalid_review_files: tuple[dict, ...]   # loader output: files that were rejected, with reasons

    def cleared(self) -> frozenset[str]:
        return frozenset(item_key(i.entity, i.event_date, i.ca_id) for i in self.items if i.final_status != "BLOCKING")

    def blocking(self) -> tuple[IdentityReviewItem, ...]:
        return tuple(i for i in self.items if i.final_status == "BLOCKING")


def item_key(entity: str, event_date: str, ca_id: str) -> str:
    from acquisition.v2.review_records import item_key_str
    return item_key_str(ORIGINAL_STATUS, {"entity": entity, "event_date": event_date, "ca_id": ca_id})


def final_status(ca_type: str, role: str, decision: str | None) -> str:
    """Frozen acquisition/v2/reviews.py semantics (identity part)."""
    from acquisition.v2.reviews import MERGER_TYPES
    if decision == "SAME_ENTITY":
        return "RESOLVED" if ca_type in MERGER_TYPES and role == "acquirer" else "BLOCKING"
    if decision == "DIFFERENT_ENTITY":
        return "RESOLVED_EXCLUDED"
    return "BLOCKING"


# ------------------------------------------------------------------ snapshot

def build_ca_snapshot(records, *, symbols, queried, pinned_aliases, first: date, last: date, source: str,
                      data_quality: str = "complete") -> CorporateActionSnapshot:
    recs = [json.loads(canonical_bytes(r)) for r in records]
    ids = [str(r.get("id")) for r in recs]
    if len(ids) != len(set(ids)):
        raise CorporateActionReviewError("corporate-action snapshot has duplicate record ids")
    recs.sort(key=lambda r: (str(r.get("event_date")), str(r.get("id"))))
    return CorporateActionSnapshot(CA_SNAPSHOT_SCHEMA_VERSION, source, data_quality, first, last,
                                   tuple(sorted(set(symbols))), tuple(sorted(set(queried))),
                                   tuple(json.loads(canonical_bytes(p)) for p in pinned_aliases), tuple(recs))


def ca_snapshot_from_obj(o: Any) -> CorporateActionSnapshot:
    want = {"schema_version", "source", "data_quality", "window_first", "window_last", "symbols", "queried",
            "pinned_aliases", "records"}
    if not isinstance(o, dict) or set(o) != want or o["schema_version"] != CA_SNAPSHOT_SCHEMA_VERSION:
        raise ValueError("not a ca-snapshot/1.0 object")
    if not all(isinstance(r, dict) for r in o["records"]) or not all(isinstance(p, dict) for p in o["pinned_aliases"]):
        raise ValueError("records/pinned_aliases must be objects")
    return CorporateActionSnapshot(o["schema_version"], str(o["source"]), str(o["data_quality"]),
                                   date.fromisoformat(o["window_first"]), date.fromisoformat(o["window_last"]),
                                   tuple(o["symbols"]), tuple(o["queried"]), tuple(o["pinned_aliases"]),
                                   tuple(o["records"]))


def resolve_snapshot(snapshot: CorporateActionSnapshot) -> tuple[dict, dict]:
    """(identity, normalised) through the EXISTING acquisition/v2 code."""
    from acquisition.v2 import events as ev
    from acquisition.v2 import identity as idn
    recs = [dict(r) for r in snapshot.records]
    identity = idn.resolve(recs, list(snapshot.symbols), list(snapshot.queried), tuple(snapshot.pinned_aliases))
    return identity, ev.normalise(recs, identity)


# ------------------------------------------------------------------ review application (run time)

def review_identity(snapshot: CorporateActionSnapshot, identity: dict, *, records_dir: Path | None,
                    repo_root: Path | None, snapshot_root: Path | None) -> IdentityReviewRecord | None:
    """None when the snapshot has no identity-unverified record. Otherwise every unverified item is listed; an item
    is cleared only by a record accepted by acquisition/v2/review_records.load for THIS snapshot hash."""
    from acquisition.v2 import review_records as rr
    from acquisition.v2.contract import PROTOCOL_VERSION, PROTOCOL_VERSION_004
    unv = identity.get("identity_unverified_records") or []
    if not unv:
        return None
    sha = sha256_hex(snapshot)
    open_items = {item_key(u["entity"], u["event_date"], u["id"]):
                  {"item_type": ORIGINAL_STATUS, "item_key": {"entity": u["entity"], "event_date": u["event_date"],
                                                              "ca_id": u["id"]},
                   "ca_type": u["ca_type"], "role": u["role"]} for u in unv}
    applied: dict = {}
    invalid: list = []
    if records_dir is not None and repo_root is not None and snapshot_root is not None:
        res = rr.load(Path(records_dir), repo_root=Path(repo_root), stage_r_root=Path(snapshot_root),
                      snapshot_id=f"ca_snapshot/{sha}.json", snapshot_manifest_sha256=sha, open_items=open_items,
                      ca_payloads={"complete": [dict(r) for r in snapshot.records]}, identity=identity,
                      accepted_protocol_versions=(PROTOCOL_VERSION, PROTOCOL_VERSION_004))
        applied, invalid = res["applied"], res["invalid"]
    items = []
    for u in sorted(unv, key=lambda u: (u["entity"], u["event_date"], u["id"])):
        k = item_key(u["entity"], u["event_date"], u["id"])
        a = applied.get(k)
        text = rid = dec = blob = None
        if a is not None:
            raw = (Path(records_dir) / a["file"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != a["blob_sha256"]:            # changed since load -> not applied
                a = None
            else:
                text, rid, dec, blob = raw.decode("utf-8"), a["record_id"], a["decision"], a["blob_sha256"]
        items.append(IdentityReviewItem(u["entity"], u["event_date"], str(u["id"]), u["ca_type"], u["role"],
                                        ORIGINAL_STATUS, rid, dec, blob, text, sha if a is not None else None,
                                        final_status(u["ca_type"], u["role"], dec)))
    return IdentityReviewRecord(CA_REVIEW_SCHEMA_VERSION, sha, Path(records_dir).name if records_dir else "",
                                tuple(items), tuple(json.loads(canonical_bytes(x)) for x in invalid))


# ------------------------------------------------------------------ offline re-validation (artifact verification)

def validate_identity_review(rec: IdentityReviewRecord, snapshot: CorporateActionSnapshot) -> frozenset[str]:
    """Re-derive the review audit trail from the snapshot and the embedded committed record bytes. Returns the
    cleared item keys; raises CorporateActionReviewError on any inconsistency or on a remaining BLOCKING item."""
    sha = sha256_hex(snapshot)
    if rec.schema_version != CA_REVIEW_SCHEMA_VERSION or rec.snapshot_sha256 != sha:
        raise CorporateActionReviewError("identity review is not bound to this corporate-action snapshot")
    identity, _ = resolve_snapshot(snapshot)
    unv = {item_key(u["entity"], u["event_date"], u["id"]): u for u in identity.get("identity_unverified_records") or []}
    got = {item_key(i.entity, i.event_date, i.ca_id): i for i in rec.items}
    if set(unv) != set(got) or len(got) != len(rec.items):
        raise CorporateActionReviewError("reviewed items differ from the snapshot's identity-unverified records")
    for k, i in got.items():
        u = unv[k]
        if (i.ca_type, i.role, i.original_status) != (u["ca_type"], u["role"], ORIGINAL_STATUS):
            raise CorporateActionReviewError(f"{k}: item type/role/original status differ from the snapshot")
        if i.review_record_id is None:
            if any(x is not None for x in (i.review_decision, i.review_blob_sha256, i.review_record_text,
                                           i.reviewed_snapshot_sha256)):
                raise CorporateActionReviewError(f"{k}: review fields present without a review record")
        else:
            raw = (i.review_record_text or "").encode("utf-8")
            if hashlib.sha256(raw).hexdigest() != i.review_blob_sha256:
                raise CorporateActionReviewError(f"{k}: embedded review record does not match its committed blob hash")
            r = json.loads(raw)
            if (r.get("record_id"), r.get("item_type"), r.get("decision")) != (i.review_record_id, ORIGINAL_STATUS,
                                                                               i.review_decision):
                raise CorporateActionReviewError(f"{k}: review record id/type/decision differ")
            if r.get("item_key") != {"entity": i.entity, "event_date": i.event_date, "ca_id": i.ca_id}:
                raise CorporateActionReviewError(f"{k}: review record item_key differs from the item")
            if not (r.get("source_snapshot_manifest_sha256") == i.reviewed_snapshot_sha256 == sha):
                raise CorporateActionReviewError(f"{k}: review record is bound to a different snapshot")
        if i.final_status != final_status(i.ca_type, i.role, i.review_decision):
            raise CorporateActionReviewError(f"{k}: final status does not follow from the review decision")
    if rec.blocking():
        raise CorporateActionReviewError("identity review leaves BLOCKING items")
    return rec.cleared()


def identity_review_from_obj(o: Any) -> IdentityReviewRecord:
    want = {"schema_version", "snapshot_sha256", "records_dir", "items", "invalid_review_files"}
    if not isinstance(o, dict) or set(o) != want or o["schema_version"] != CA_REVIEW_SCHEMA_VERSION:
        raise ValueError("not a ca-identity-review/1.0 object")
    names = list(IdentityReviewItem.__dataclass_fields__)
    items = []
    for x in o["items"]:
        if not isinstance(x, dict) or set(x) != set(names):
            raise ValueError("malformed identity review item")
        if x["final_status"] not in FINAL_STATUSES:
            raise ValueError("invalid final_status")
        items.append(IdentityReviewItem(**{n: x[n] for n in names}))
    return IdentityReviewRecord(o["schema_version"], o["snapshot_sha256"], o["records_dir"], tuple(items),
                                tuple(o["invalid_review_files"]))


def split_inputs_from_snapshot(snapshot: CorporateActionSnapshot, review: IdentityReviewRecord | None, *,
                               retrieved_at: datetime):
    """The single derivation of SplitInputs from a snapshot (+ review), used at run time and in verification."""
    from thesis.splits import split_inputs_from_normalised
    identity, normalised = resolve_snapshot(snapshot)
    cleared = review.cleared() if review is not None else frozenset()
    return split_inputs_from_normalised(normalised, identity, snapshot.symbols, source=snapshot.source,
                                        retrieved_at=retrieved_at, cleared_identity_items=cleared)
