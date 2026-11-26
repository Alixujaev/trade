"""tests/test_live_execution_specs_v1.py: hash pins and Markdown/JSON/code consistency for the frozen live-execution
contracts (OIM-01 boundary, LX-01 order policy, LX-12 IBKR broker policy).

The JSON files are canonical. These tests never rewrite a spec; any drift fails and needs a new, separately dated
contract version. Offline: sockets are blocked.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import socket

import pytest

from backtest.v2.forward import lf_sha256
from execution import identity
from execution.core import ADMISSION_SKIP_REASONS
from execution.states import INITIAL_STATE, TERMINAL, TRANSITIONS, ExecState

ROOT = Path(__file__).resolve().parent.parent
SPECS = ROOT / "docs" / "specs"
BOUNDARY = SPECS / "breakout-retest-live-execution-boundary-v1.json"
ORDER = SPECS / "breakout-retest-live-execution-order-policy-v1.json"
BROKER = SPECS / "breakout-retest-live-execution-broker-policy-v1.json"
STRATEGY = SPECS / "breakout-retest-strategy-v1.json"

PINS = {  # LF-normalised SHA-256; boundary / order pins are also the binds recorded by the later contracts
    BOUNDARY: "22732bf7c20692f9f797024e45d154d935bbd571f94dd0f358985a21b8972a13",  # cbf987a
    ORDER: "e0a92ff053128927c1663bd6b3fa9cec89dab5241ddc9c4d21b63ae57f77e804",     # 9ce22d6
    BROKER: "bd06b8eec648137e0d4d57a1a6848542baacf24511aad300e42613dac089e3e2",    # ace7156
}
STRATEGY_PIN = "81095171fdffdd488cc4c32f50a9efb766edf22fded3a6758dde5158654f3774"


def _blocked(*_a, **_k):
    raise RuntimeError("network blocked in test")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


def _j(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _md(p: Path) -> str:
    return p.with_suffix(".md").read_text(encoding="utf-8")


# ------------------------------------------------------------------ hash pins

@pytest.mark.parametrize("path", list(PINS), ids=lambda p: p.name)
def test_frozen_json_hash_pin(path):
    assert lf_sha256(path) == PINS[path], f"{path.name} changed: a frozen contract needs a new dated version"


def test_bind_chain_matches_pins():
    order, broker = _j(ORDER), _j(BROKER)
    assert order["binds_to"]["oim_01"]["sha256_lf"] == PINS[BOUNDARY]
    assert broker["binds_to"]["oim_01"]["sha256_lf"] == PINS[BOUNDARY]
    assert broker["binds_to"]["lx_01"]["sha256_lf"] == PINS[ORDER]
    for doc in (_j(BOUNDARY)["binds_to"]["strategy_spec_sha256_lf"], order["binds_to"]["strategy_spec"]["sha256_lf"],
                broker["binds_to"]["strategy_spec"]["sha256_lf"]):
        assert doc == STRATEGY_PIN
    assert lf_sha256(STRATEGY) == STRATEGY_PIN


# ------------------------------------------------------------------ state model: code == canonical JSON

def _parse_transitions(lines: list[str]) -> tuple[dict[ExecState, frozenset[ExecState]], list[str]]:
    table, non_state = {}, []
    for line in lines:
        src, dst = (s.strip() for s in line.split("->", 1))
        targets = set()
        for tok in (t.strip() for t in dst.split("|")):
            if tok.startswith("("):
                non_state.append(f"{src}: {tok}")
            else:
                targets.add(ExecState(tok))
        table[ExecState(src)] = frozenset(targets)
    return table, non_state


def test_state_table_equals_canonical_json():
    sm = _j(BOUNDARY)["state_model"]
    assert set(sm["states"]) == {s.value for s in ExecState}
    table, non_state = _parse_transitions(sm["transitions"])
    assert table == TRANSITIONS
    assert {ExecState(s) for s in sm["terminal"]} == TERMINAL
    # the only non-state branch is the LX-07 "no order found" case, deliberately left without a target
    assert non_state == ["ORDER_SUBMISSION_UNKNOWN: (no order found: policy LX-07)"]
    assert "commit point A" in sm["states"][INITIAL_STATE.value]
    assert "commit point B" in sm["states"]["ORDER_SUBMISSION_PENDING"]
    assert "commit point C" in sm["states"]["ORDER_ACKNOWLEDGED"]
    assert "before any broker call" in sm["states"]["ORDER_SUBMISSION_PENDING"]


def test_identity_equals_canonical_json():
    b = _j(BOUNDARY)
    ii = b["identity_and_idempotency"]
    assert identity.CONTRACT_ID == b["contract_identity"]["contract_id"]
    assert ii["execution_key"] == f"(contract_id, strategy spec_id '{identity.SPEC_ID}', signal_id)"
    assert f"setup_type='{identity.SETUP_TYPE}'" in ii["signal_id"] and f"mode='{identity.SIGNAL_MODE}'" in ii["signal_id"]
    assert "entry_ts=D.isoformat()" in ii["signal_id"]
    assert any("never expires" in r for r in ii["rules"])
    assert any("at most one entry order per execution_key, ever" in r for r in ii["rules"])
    assert ADMISSION_SKIP_REASONS == set(_j(STRATEGY)["portfolio_constraints"]["skip_reasons"])


def test_order_policy_constants_equal_canonical_json():
    from execution import broker as b
    p = _j(ORDER)["canonical_order_policy"]
    assert p["status"] == "FROZEN_DECISION"
    assert p["order_side"].startswith(b.ORDER_SIDE) and p["order_type"] == b.ORDER_TYPE
    assert p["time_in_force"].startswith(b.TIME_IN_FORCE)
    assert p["extended_hours"] is False and p["multi_session_persistence"] is False
    assert _j(BROKER)["fractional_shares"]["decision"] == "an IBKR API implementation of LX-01 must use whole-share quantities"


# ------------------------------------------------------------------ Markdown companions agree with JSON

def test_boundary_markdown_agrees():
    md, js = _md(BOUNDARY), _j(BOUNDARY)
    for s in js["state_model"]["states"]:
        assert s in md, s
    assert 'compute_signal_id(symbol, setup_type="breakout_retest", entry_ts=D.isoformat(), mode="SWING")' in md
    assert 'execution_key = (contract_id, "breakout-retest-strategy-v1", signal_id)' in md
    assert "**at most one entry order per key, ever**" in md
    assert "the idempotency record never expires" in md
    assert "- **A:** the signal is recorded." in md
    assert "- **B:** the submission intent is recorded, before the broker call." in md
    assert "- **C:** the acknowledgement is recorded." in md
    assert "never resubmit blindly" in md
    # the diagram's edges, in the same order as the JSON transitions
    diagram = md.split("```")[1]
    for edge in (r"SIGNAL_DETECTED ──► SIGNAL_NOT_ADMITTED", r"└─► SIGNAL_EXPIRED",
                 r"ORDER_SUBMISSION_PENDING ──► ORDER_SUBMITTED ──► ORDER_ACKNOWLEDGED ──► FILLED",
                 r"PARTIALLY_FILLED ──► FILLED / CANCELLED / EXPIRED", r"└──► REJECTED / CANCELLED / EXPIRED",
                 r"└──► REJECTED", r"└──► ORDER_SUBMISSION_UNKNOWN ──► reconcile (LX-07)"):
        assert edge in diagram, edge


def test_order_policy_markdown_agrees():
    md = _md(ORDER)
    for row in ("| Side | BUY", "| Order type | MARKET |", "| Time-in-force | AT_THE_OPENING",
                "| Target session | D+1", "| Extended hours | forbidden |", "| Multi-session persistence | forbidden |"):
        assert row in md, row
    for never in ("re-target a signal to D+2 or later", "fall back to a DAY, limit or extended-hours order",
                  "send a second order for the same `execution_key`"):
        assert never in md, never
    assert re.search(r"A signal for D is valid \*\*only for the D\+1 opening auction\*\*", md)


def test_broker_policy_markdown_agrees():
    md, js = _md(BROKER), _j(BROKER)
    m = js["ibkr_order_mechanism"]["mapping_of_lx_01"]
    assert (m["action"], m["orderType"], m["tif"], m["outsideRth"]) == ("BUY", "MKT", "OPG", False)
    for row in ("| Side | `BUY` |", "| Order type | `MKT` |", "| Time-in-force | `OPG` |",
                "| Extended hours | `outsideRth = false` |"):
        assert row in md, row
    assert "**whole-share quantities**" in md
    assert js["policy_identity"]["lx_12_decision"] == "INCONCLUSIVE" and "**INCONCLUSIVE**" in md
    for item in js["open_items"]:
        assert item["id"] in md, item["id"]
