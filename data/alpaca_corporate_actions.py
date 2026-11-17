"""data/alpaca_corporate_actions.py: split records for replay normalization through the EXISTING corporate-action
pipeline (no second corporate-action model):

    acquisition/v2/ca_client.py::CorporateActionsClient.fetch_window   (GET /v1/corporate-actions, paginated,
                                                                        boundary-filtered by ex_date)
    acquisition/v2/identity.py::resolve                                 (CUSIP-based entity identity, aliases)
    acquisition/v2/events.py::normalise                                 (q = new_rate/old_rate, blocking checks)
    thesis/splits.py::split_inputs_from_normalised                      (splits only; blocking -> rejected)

Network I/O happens only through the injected acquisition/v2/http.py::HttpClient. data_quality=complete is used (the
Stage R/H canonical choice). retrieved_at is the research-time retrieval instant; Alpaca documents no creation /
availability timestamp for corporate actions, so provider point-in-time knowledge is not claimed.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from acquisition.v2.ca_client import CorporateActionsClient
from acquisition.v2.contract import CA_QUERY_ALIASES, PINNED_ALIASES
from acquisition.v2.http import HttpClient
from thesis.splits import SplitInputError, SplitInputs

SOURCE = "alpaca:v1/corporate-actions;data_quality=complete"


class DataBoundaryError(ValueError):
    """The requested corporate-action window crosses a hard protocol data boundary (refused before any request)."""


def fetch_split_inputs(http: HttpClient, symbols, *, first: date, last: date,
                       clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                       max_last: date | None = None, snapshot_store=None, review_dir: Path | None = None,
                       repo_root: Path | None = None) -> tuple[SplitInputs, dict]:
    """snapshot_store (thesis.artifacts.ArtifactStore): persist the exact boundary-filtered records as a
    content-addressed ca_snapshot artifact BEFORE identity checks. review_dir/repo_root: committed review records
    (acquisition/v2/review_records.py) that may clear identity-unverified items of THIS snapshot only. Without them
    behaviour is unchanged (any unverified record -> SplitInputError). On SplitInputError the exception carries
    `ca_snapshot_sha256` and `open_identity_items` for the report."""
    if max_last is not None and last > max_last:
        raise DataBoundaryError(f"corporate-action window end {last} is after the hard data boundary {max_last}")
    syms = sorted(set(symbols))
    queried = sorted(set(syms) | set(CA_QUERY_ALIASES))      # Stage R/H convention: aliases are queried too
    client = CorporateActionsClient(http)
    window = {"REPLAY": (first.isoformat(), last.isoformat())}
    records, request_record = client.fetch_window("REPLAY", "complete", queried, windows=window,
                                                  event_min=first.isoformat(), event_max=last.isoformat(),
                                                  stage="replay")
    retrieved_at = clock()
    from dataclasses import replace
    from thesis.ca_review import build_ca_snapshot, resolve_snapshot, review_identity, split_inputs_from_snapshot
    from thesis.canonical import sha256_hex
    snapshot = build_ca_snapshot(records, symbols=syms, queried=queried, pinned_aliases=PINNED_ALIASES, first=first,
                                 last=last, source=SOURCE)
    snap_sha = sha256_hex(snapshot)
    if snapshot_store is not None:
        snapshot_store.put(snapshot)
    identity, normalised = resolve_snapshot(snapshot)
    review = review_identity(snapshot, identity, records_dir=review_dir, repo_root=repo_root,
                             snapshot_root=snapshot_store.root if snapshot_store is not None else None)
    try:
        inputs = split_inputs_from_snapshot(snapshot, review, retrieved_at=retrieved_at)
    except SplitInputError as exc:
        exc.ca_snapshot_sha256 = snap_sha
        exc.open_identity_items = [{"entity": i.entity, "event_date": i.event_date, "ca_id": i.ca_id,
                                    "ca_type": i.ca_type, "role": i.role, "final_status": i.final_status,
                                    "review_record_id": i.review_record_id}
                                   for i in (review.items if review is not None else ())]
        exc.invalid_review_files = list(review.invalid_review_files) if review is not None else []
        raise
    if review is not None:
        inputs = replace(inputs, ca_snapshot=snapshot, identity_review=review)
    meta = {"request": request_record, "counts": normalised["counts"], "splits": len(inputs.events),
            "retrieved_at": retrieved_at.isoformat(), "ca_snapshot_sha256": snap_sha,
            "identity_review": None if review is None else
            [{"entity": i.entity, "ca_id": i.ca_id, "review_record_id": i.review_record_id,
              "decision": i.review_decision, "final_status": i.final_status} for i in review.items]}
    return inputs, meta
