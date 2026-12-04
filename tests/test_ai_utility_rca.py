"""Tests for scripts/ai_utility_rca.py (read-only root cause analysis of the grading pilot)."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import socket

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurca", ROOT / "scripts" / "ai_utility_rca.py")
rca = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rca)

PILOT_ROOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
RUN = "ai-utility-pilot-v1_full_20261130T053448Z"
FROZEN = "ai-utility-pilot-v1_20261129T000000Z"
RUN_DIR, FROZEN_DIR = PILOT_ROOT / RUN, PILOT_ROOT / FROZEN
REAL = RUN_DIR / "blind_grading_pilot"

D = {"setup_type": "breakout_retest", "target_source": "fallback", "instrument_trend_regime": "BULLISH",
     "benchmark_trend_regime": "NEUTRAL", "structure_state": "BEARISH"}
B_DOC = {"context": dict(D)}


def _c(text, refs, ctype="INTERPRETATION"):
    return {"claim": text, "evidence_refs": refs, "claim_type": ctype, "uncertainty": "LOW"}


# ------------------------------------------------------------------------------------------- rules (synthetic)
@pytest.mark.parametrize("claim,expected", [
    (_c("The instrument's trend regime is bullish.", ["/context/instrument_trend_regime"], "OBSERVATION"),
     "D_ALREADY_HAS_IT"),
    (_c("The structure state is bearish as of t = 0.", ["/context/structure_state"], "OBSERVATION"),
     "D_ALREADY_HAS_IT"),
    (_c("The setup is confirmed at t = 0.", ["/context/setup_type"]), "UNSUPPORTED"),
    (_c("Bearish structure despite a neutral benchmark.", ["/context/structure_state",
                                                          "/context/benchmark_trend_regime"]),
     "B_SYNTHESIZES_EXISTING_INFO"),
    (_c("Bearish structure against a bullish trend suggests elevated risk.", ["/context/structure_state",
                                                                              "/context/instrument_trend_regime"]),
     "B_ADDS_NEW_INFERENCE"),
    (_c("The fallback target source suggests a secondary method.", ["/context/target_source"]), "UNCLEAR"),
    (_c("Something.", ["/context/missing"]), "UNSUPPORTED"),
])
def test_b_vs_d_rules(claim, expected):
    assert rca.classify_b_claim(claim, B_DOC, D)[0] == expected


def _window():
    bars = [{"t": i - 59, "o": 100.0 + i, "h": 101.0 + i, "l": 99.0 + i, "c": 100.5 + i, "v": 50.0 + i}
            for i in range(60)]
    return {"instrument": bars, "benchmark": [dict(b) for b in bars]}


def test_price_window_addressing_features():
    doc = _window()
    claims = [_c("The instrument close on t = 0 was 159.5.", ["/instrument/0/c"], "OBSERVATION"),    # index -t, right value
              _c("The instrument close on t = -1 was 158.5.", ["/instrument/58/c"], "OBSERVATION"),  # correct index
              _c("The instrument close on t = -2 was 777.0.", ["/instrument/2/c"], "OBSERVATION")]   # invented value
    f = rca.price_window_features(claims, doc)
    assert f["t_claims"] == 3 and f["t_cites_index_minus_t"] == 2 and f["t_cites_correct_index"] == 1
    assert f["t_value_correct"] == 2 and f["number_absent_from_input"] == 1 and f["number_equals_cited"] == 1


def test_price_window_response_gets_addressing_failure():
    doc = _window()
    claims = [_c(f"The instrument close on t = -{k} was {159.5 - k}.", [f"/instrument/{k}/c"], "OBSERVATION")
              for k in range(12)]
    rec = {"arm": "C", "grader_notes": "Items contradict cited evidence. Raw bar dump."}
    out = rca.classify_response(rec, claims, doc, D)
    assert (out["primary"], out["secondary"], out["confidence"]) == ("U15", "U9", "HIGH")


def test_taxonomy_contains_required_and_added_categories():
    assert {f"U{i}" for i in range(1, 14)} <= set(rca.TAXONOMY)
    assert {"U14", "U15"} <= set(rca.TAXONOMY)


# ------------------------------------------------------------------------------------------- real artifacts
real = pytest.mark.skipif(not (REAL / "unblinded_mapping.json").is_file(), reason="unblinded pilot not present")


def _hashes(d: Path) -> dict:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*"))
            if p.is_file()}


@pytest.fixture(scope="module")
def real_run():
    before = {"pilot": _hashes(REAL), "frozen": _hashes(FROZEN_DIR),
              "log": hashlib.sha256((RUN_DIR / "call_log.jsonl").read_bytes()).hexdigest()}
    connect = socket.socket.connect

    def _no_net(*a, **k):
        raise AssertionError("network used")
    socket.socket.connect = _no_net
    try:
        a = rca.run(REAL, FROZEN_DIR, RUN_DIR, RUN, FROZEN)
        b = rca.run(REAL, FROZEN_DIR, RUN_DIR, RUN, FROZEN)
    finally:
        socket.socket.connect = connect
    return a, b, before


def _rows(files, name="rca_response_level.csv"):
    return list(csv.DictReader(io.StringIO(files[name], newline="")))


@real
def test_48_responses_unique_with_primary_failure(real_run):
    files, _, _ = real_run
    rows = _rows(files)
    assert len(rows) == 48 and len({(r["signal_id"], r["arm"]) for r in rows}) == 48
    assert sorted({r["signal_id"] for r in rows}) == [f"S{i:02d}" for i in range(1, 13)]
    assert all(sorted(r["arm"] for r in rows if r["signal_id"] == s) == list("ABCP") for s in {r["signal_id"] for r in rows})
    assert all(r["primary_failure"] in rca.TAXONOMY and r["confidence"] in ("HIGH", "MEDIUM", "LOW") for r in rows)


@real
def test_scores_and_arms_match_unblinded_mapping(real_run):
    files, _, _ = real_run
    recs = {(r["signal_id"], r["arm"]): r for r in
            json.loads((REAL / "unblinded_mapping.json").read_text(encoding="utf-8"))["records"]}
    for r in _rows(files):
        m = recs[(r["signal_id"], r["arm"])]
        assert int(r["total_score"]) == m["total"] and int(r["repeat"]) == m["repeat"]
        assert all(int(r[c]) == m[c] for c in rca.CRITERIA)


@real
def test_b_claims_classified_against_d(real_run):
    files, _, _ = real_run
    b = _rows(files, "rca_b_claims.csv")
    assert {x["signal_id"] for x in b} == {f"S{i:02d}" for i in range(1, 13)}
    assert all(x["d_class"] in rca.B_CLASSES for x in b)
    s = json.loads(files["rca_summary.json"])
    assert sum(s["b_claims_vs_d"].values()) == len(b)
    assert {rc["id"] for rc in s["root_causes"]} == {"RC1", "RC2", "RC3", "RC4", "RC5"}


@real
def test_rca_deterministic_and_read_only(real_run):
    a, b, before = real_run
    assert a == b and set(a) == set(rca.OUTPUTS)
    assert before == {"pilot": _hashes(REAL), "frozen": _hashes(FROZEN_DIR),
                      "log": hashlib.sha256((RUN_DIR / "call_log.jsonl").read_bytes()).hexdigest()}


def test_instruction_facts_match_frozen_text():
    f = rca.instruction_facts()
    assert f["forbids_predictions"] and f["forbids_recommendations"] and f["requires_uncertainty_field"]
    assert f["defines_usefulness_or_actionability"] is False
    assert f["states_array_index_mapping"] is False          # "position sizing" must not count
    assert f["pointer_example"] == "/instrument/59/c" and f["max_claims"] == 12
