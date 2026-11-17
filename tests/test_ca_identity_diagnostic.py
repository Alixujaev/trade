"""tests/test_ca_identity_diagnostic.py: DIAGNOSTIC reproduction of the robustness-v1 corporate-action failure.

Offline, from the committed-by-hash Stage R + Stage H provider payloads (same endpoint, data_quality=complete,
same identity/normaliser code path as data/alpaca_corporate_actions.py::fetch_split_inputs), restricted to the
robustness-v1 window 2018-01-02 .. 2026-06-02. Encodes CURRENT behaviour (fail closed); no production change.
Skipped when the local snapshots are absent. No network.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from acquisition.v2 import events as ev
from acquisition.v2 import identity as idn
from acquisition.v2.contract import CA_QUERY_ALIASES, PINNED_ALIASES
from config.day_universe import FROZEN_DAY_UNIVERSE
from thesis.splits import SplitInputError, split_inputs_from_normalised

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "data" / "oos_cache" / "protocol_v2"
FILES = (SNAP / "stage_r" / "stage_r_20261007T093410Z" / "corporate_actions_complete.json",
         SNAP / "stage_h" / "stage_h_20261008T100604Z" / "corporate_actions_complete.json")
AMD_XLNX = "15459aa5-b297-4e33-9624-c9d59b75ba46"
pytestmark = pytest.mark.skipif(not all(p.exists() for p in FILES), reason="local Stage R/H snapshots not present")


def records():
    by = {}
    for p in FILES:
        for r in json.loads(p.read_text(encoding="utf-8"))["records"]:
            if "2018-01-02" <= r["event_date"] <= "2026-06-02":
                by[r["id"]] = r
    return sorted(by.values(), key=lambda r: (r["event_date"], r["id"]))


def ingest(symbols):
    syms = sorted(set(symbols))
    queried = sorted(set(syms) | set(CA_QUERY_ALIASES))
    recs = records()
    ident = idn.resolve(recs, syms, queried, PINNED_ALIASES)
    norm = ev.normalise(recs, ident)
    return ident, lambda: split_inputs_from_normalised(norm, ident, syms, source="diag",
                                                       retrieved_at=datetime(2026, 11, 17, tzinfo=timezone.utc))


def test_robustness_universe_fails_on_exactly_the_amd_xlnx_merger():
    ident, run = ingest(tuple(FROZEN_DAY_UNIVERSE) + ("SPY",))
    with pytest.raises(SplitInputError, match="identity-unverified corporate-action records"):
        run()
    assert ident["conflicts"] == []
    assert [(u["id"], u["entity"], u["ca_type"], u["role"], u["event_date"]) for u in
            ident["identity_unverified_records"]] == [(AMD_XLNX, "AMD", "stock_mergers", "acquirer", "2022-02-14")]
    assert sorted(t for t, s in ident["anchor_source"].items() if s.startswith("none")) == ["ADBE", "AMD"]


def test_offending_record_is_not_a_split_and_amd_has_no_split_records():
    rec = next(r for r in records() if r["id"] == AMD_XLNX)
    assert rec["ca_type"] == "stock_mergers" and (rec["acquirer_symbol"], rec["acquiree_symbol"]) == ("AMD", "XLNX")
    assert not [r for r in records() if r["ca_type"] in ("forward_splits", "reverse_splits") and r["symbol"] == "AMD"]


def test_previous_five_symbol_universe_passes_same_records():
    ident, run = ingest(("AAPL", "MSFT", "NVDA", "AMZN", "META", "SPY"))
    assert ident["identity_unverified_records"] == []
    assert [(e.symbol, e.ex_date.isoformat(), e.q) for e in run().events] == [
        ("AAPL", "2020-08-31", 4.0), ("AMZN", "2022-06-06", 20.0), ("NVDA", "2021-07-20", 4.0),
        ("NVDA", "2024-06-10", 10.0)]


def test_universe_without_amd_passes():
    _, run = ingest(tuple(s for s in FROZEN_DAY_UNIVERSE if s != "AMD") + ("SPY",))
    assert run().events                                                                   # the only blocker is AMD
