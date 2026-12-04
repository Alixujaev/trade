"""Offline tests for scripts/ai_utility_openai_rc4_design.py (synthetic data, no network, no API, no key, no model)."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import re
import socket
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurc4_t", ROOT / "scripts" / "ai_utility_openai_rc4_design.py")
d = importlib.util.module_from_spec(_spec)
sys.modules["aurc4_t"] = d
_spec.loader.exec_module(d)
od, bm, am, rc3, ev = d.od, d.bm, d.am, d.rc3, d.ev

HAVE = (od.design_dir() / "openai_frozen_config.json").is_file() and \
    (rc3.design_dir() / "rc3_frozen_config.json").is_file()
pytestmark = pytest.mark.skipif(not HAVE, reason="frozen designs not present")

RUNNER_SHA = "9a850ea68ce115558e108ea1a979dab575e1e937cde8644c7597651befb444ef"


@pytest.fixture(autouse=True)
def offline():
    with bm.no_network():
        yield


@pytest.fixture(scope="module")
def built():
    with bm.no_network():
        return d.build()


@pytest.fixture(scope="module")
def cfg(built):
    return json.loads(built["rc4_frozen_config.json"])


@pytest.fixture(scope="module")
def doc():
    return d.synthetic_doc()


def _one(raw, doc):
    r = rc3.evaluate_response(raw, doc)
    assert r["schema_valid"] and len(r["claims"]) == 1
    return r["claims"][0]


# ------------------------------------------------------------------------------------------- instruction
def test_frozen_instructions_unchanged():
    assert ev.INSTRUCTION_SHA256 == ev.sha256_text(ev.INSTRUCTION)
    rc3_txt = (rc3.design_dir() / "rc3_instruction.txt").read_text(encoding="utf-8")
    assert rc3_txt.rstrip("\n") == rc3.rc3_instruction().rstrip("\n")


def test_each_edit_anchor_occurs_once_in_rc3_instruction():
    base = rc3.rc3_instruction()
    for old, _ in d.EDITS:
        assert base.count(old) == 1


def test_rc4_is_rc3_plus_listed_edits_only():
    s = rc3.rc3_instruction()
    for old, new in d.EDITS:
        s = s.replace(old, new)
    assert s == d.rc4_instruction()
    assert len(d.EDITS) == len(d.EDIT_REASONS)


def test_addressing_block_and_safety_rules_verbatim():
    instr = d.rc4_instruction()
    assert rc3.ADDRESSING_BLOCK in instr
    for rule in ("- Use only the INPUT.", "- Do not predict outcomes", "- Do not give trading recommendations",
                 "- Do not make religious or Sharia-compliance statements.",
                 "If the INPUT supports no meaningful claim, return an empty list."):
        assert rule in instr


def test_instruction_has_no_conflicting_multi_ref_wording():
    instr = d.rc4_instruction()
    assert "1 to 8" not in instr and '", ...]' not in instr and "INTERPRETATION" not in instr
    assert "exactly 1 evidence_ref per claim" in instr and "exactly one JSON Pointer" in instr


@pytest.mark.parametrize("phrase", ["exactly one value of exactly one bar", "Never put two bars",
                                    "No comparisons", "omit that claim", "Do not invent",
                                    "Do not write the array index, the pointer", d.TEMPLATE])
def test_instruction_states_atomic_rules(phrase):
    assert phrase in d.rc4_instruction()


def test_instruction_example_is_parser_accepted_and_consistent():
    instr = d.rc4_instruction()
    m = re.search(r'the claim is "([^"]+)" and its\n  evidence_refs is \["([^"]+)"\]', instr)
    assert m
    claim, ref = m.group(1), m.group(2)
    pc = rc3.parse_claim(claim)
    assert (pc.kind, pc.t, pc.series, pc.field, pc.value) == ("PARSED", -10, "instrument", "c", 123.45)
    assert ref == f"/instrument/{pc.t + 59}/c"
    assert d.claim_conforms({"claim": claim, "evidence_refs": [ref], "claim_type": "OBSERVATION",
                             "uncertainty": "LOW"})


# ------------------------------------------------------------------------------------------- parser grammar
def test_parser_regexes_are_the_ones_documented():
    assert rc3.T_RE.pattern == r"(?<![A-Za-z0-9_])t\s*=\s*(-?\d+(?:\.\d+)?)(?!\w|\.\d)"
    assert rc3.NUM_RE.pattern == r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w])"
    assert rc3.PARSE_FAILURES == ("NO_T", "MULTI_T", "NON_INTEGER_T", "COMPARATIVE", "NO_FIELD", "MULTI_FIELD",
                                  "MULTI_SERIES", "MULTI_NUMBER")
    assert set(rc3.FIELD_WORD.values()) == set(d.FIELD_NAME) and all(w in rc3.FIELD_WORD for w in
                                                                     d.FIELD_NAME.values())


def test_exhaustive_canonical_claims_accepted(doc):
    r = d.exhaustive_compatibility(doc)
    assert r == {"claims": 600, "accepted_and_consistent": 600, "failures": []}


@pytest.mark.parametrize("t,idx", [(-59, 0), (-58, 1), (-10, 49), (-1, 58), (0, 59)])
def test_boundary_mapping(t, idx, doc):
    assert rc3.t_to_index(t) == idx and rc3.index_to_t(idx) == t
    for s in rc3.SERIES:
        c = _one(d._resp(d.render_claim(s, "c", t, doc[s][idx]["c"])), doc)
        assert c["t_index"] == idx and c["pointer"] == f"/{s}/{idx}/c" and c["t_pointer_consistent"]
        assert not c["invalid_pointer"] and c["t_value_correct"] and c["offset_class"] == "T_PLUS_59"


@pytest.mark.parametrize("t", [59, 1, -60])
def test_out_of_range_t_parsed_but_invalid(t, doc):
    assert rc3.t_to_index(t) is None
    c = _one(d._resp(d._c(f"The instrument close at t = {t} was 101.5.", ["/instrument/59/c"])), doc)
    assert c["kind"] == "PARSED" and c["t"] == t and not c["t_in_range"] and c["invalid_pointer"]
    assert not c["t_pointer_consistent"]


@pytest.mark.parametrize("text,reason", [
    ("The instrument close rose from 121.94 at t = -1 to 123.67 at t = 0.", "MULTI_T"),
    ("The benchmark close at t = -3 was 101.2 and at t = -2 was 101.9.", "MULTI_T"),
    ("The instrument high at t = 0 was 123.89 and the low was 118.78.", "MULTI_FIELD"),
    ("The instrument closing high at t = 0 was 123.89.", "MULTI_FIELD"),
    ("The instrument close at t = 0 was 123.67, up 1.73 points.", "MULTI_NUMBER"),
    ("The instrument close at t = 0 (/instrument/59/c) was 123.67.", "MULTI_NUMBER"),
    ("The instrument close at t = 0 was 123.67, higher than the open.", "COMPARATIVE"),
    ("The instrument close at t = 0 was 123.67 versus 125.0.", "COMPARATIVE"),
    ("The instrument and benchmark close at t = 0 was 123.67.", "MULTI_SERIES"),
    ("The instrument close was 123.67.", "NO_T"),
    ("The instrument close at t = -1.5 was 123.67.", "NON_INTEGER_T"),
    ("The instrument price at t = 0 was 123.67.", "NO_FIELD"),
])
def test_invalid_claims_rejected_by_frozen_parser(text, reason):
    pc = rc3.parse_claim(text)
    assert (pc.kind, pc.reason) == ("PARSE_FAILURE", reason)
    assert not d.CLAIM_RE.match(text)


def test_parser_tolerates_unspaced_t_and_unicode_minus():
    for text in ("The instrument close at t=-10 was 1.5.", "The instrument close at t = −10 was 1.5."):
        pc = rc3.parse_claim(text)
        assert (pc.kind, pc.t, pc.value) == ("PARSED", -10, 1.5)


# ------------------------------------------------------------------------------------------- RC4 schema
@pytest.mark.parametrize("text,ok", [
    ("The instrument close at t = 0 was 123.67.", True), ("The benchmark volume at t = -59 was 100.", True),
    ("The benchmark open at t = -9 was 99.1.", True), ("The instrument close at t = 59 was 1.0.", False),
    ("The instrument close at t = -60 was 1.0.", False), ("The instrument close at t = -0 was 1.0.", False),
    ("The instrument close at t = -05 was 1.0.", False), ("The instrument close at t=-5 was 1.0.", False),
    ("The instrument close at t = −5 was 1.0.", False), ("The instrument close at t = -5 was 1,000.5.", False),
    ("The instrument close at t = -5 was 12%.", False), ("The instrument closing at t = -5 was 1.0.", False),
    ("The instrument close at t = -5 was 1.0", False), ("the instrument close at t = -5 was 1.0.", False),
])
def test_claim_pattern(text, ok):
    assert bool(d.CLAIM_RE.match(text)) is ok
    if ok:
        assert rc3.parse_claim(text).kind == "PARSED"


@pytest.mark.parametrize("ref,ok", [("/instrument/0/c", True), ("/benchmark/59/v", True), ("/instrument/60/c", False),
                                    ("/instrument/-1/c", False), ("/instrument/049/c", False),
                                    ("/instrument/49/t", False), ("/instrument/49", False), ("/context/x", False),
                                    ("/Instrument/49/c", False)])
def test_ref_pattern(ref, ok):
    assert bool(d.REF_RE.match(ref)) is ok


def test_schema_document_matches_code(built):
    s = json.loads(built["rc4_output_schema.json"])
    item = s["properties"]["claims"]["items"]
    assert item["properties"]["claim"]["pattern"] == d.CLAIM_RE.pattern
    assert item["properties"]["evidence_refs"]["items"]["pattern"] == d.REF_RE.pattern
    assert item["properties"]["evidence_refs"]["minItems"] == item["properties"]["evidence_refs"]["maxItems"] == 1
    assert s["properties"]["claims"]["maxItems"] == ev.MAX_CLAIMS == 12
    assert set(item["required"]) == set(ev.CLAIM_KEYS)
    assert item["properties"]["claim_type"]["const"] in ev.CLAIM_TYPES
    assert item["properties"]["uncertainty"]["const"] in ev.UNCERTAINTY


def test_conformance_is_report_only_and_never_repairs(doc):
    raw = "```json\n" + d._resp(d.render_claim("instrument", "c", 0, doc["instrument"][59]["c"])) + "\n```"
    assert d.atomic_conformance(raw)["schema_valid"] is False
    good = d._resp(d.render_claim("instrument", "c", 0, doc["instrument"][59]["c"]),
                   d._c("The instrument close rose at t = 0 from t = -1.", ["/instrument/59/c", "/instrument/58/c"]))
    assert d.atomic_conformance(good) == {"schema_valid": True, "failure": None, "claims": 2, "conforming": 1,
                                          "single_ref": 1}


# ------------------------------------------------------------------------------------------- fixtures
_FX = d.fixtures(d.synthetic_doc())


@pytest.mark.parametrize("fx", _FX, ids=[f["name"] for f in _FX])
def test_fixture_matches_frozen_evaluator(fx, doc):
    assert d.check_fixture(fx, doc) == []


def test_fixture_coverage():
    groups = {f["group"] for f in _FX}
    assert {"valid", "invalid_t", "multi_bar", "multi_field", "multi_number", "comparative", "pointer",
            "missing_evidence", "empty", "malformed"} <= groups
    names = {f["name"] for f in _FX}
    assert len(names) == len(_FX)
    assert {"valid_t0_instrument_close", "valid_t_minus59_benchmark_open", "t_plus59_out_of_range",
            "pointer_minus_t", "pointer_wrong_series", "missing_evidence_empty_refs", "empty_string",
            "not_json"} <= names


def test_check_fixture_is_not_vacuous(doc):
    fx = copy.deepcopy(next(f for f in _FX if f["name"] == "valid_t0_instrument_close"))
    fx["expect"]["t_index"] = 0
    assert d.check_fixture(fx, doc)
    fx = copy.deepcopy(next(f for f in _FX if f["name"] == "multi_bar_two_t"))
    fx["expect"]["parse_failure"] = "MULTI_FIELD"
    assert d.check_fixture(fx, doc)


def test_stored_fixtures_match_build(built):
    stored = json.loads(built["rc4_fixtures.json"])
    assert stored["synthetic"] is True and len(stored["fixtures"]) == len(_FX)
    assert stored["exhaustive_compatibility"]["accepted_and_consistent"] == 600


def test_synthetic_doc_shape(doc):
    for s in rc3.SERIES:
        assert len(doc[s]) == 60 and [b["t"] for b in doc[s]] == list(range(-59, 1))
        assert len({b["c"] for b in doc[s]}) == 60
        assert all(set(b) == set(rc3.BAR_KEYS) for b in doc[s])


def test_synthetic_decision_path(doc, cfg):
    r = d.synthetic_decisions(doc, cfg["frozen_identity"])
    assert r == {"ideal_atomic": {"parsed": 144, "decision": "PASS"},
                 "run3_style_multibar": {"parsed": 0, "decision": "INCONCLUSIVE"},
                 "minus_t_addressing": {"parsed": 144, "decision": "FAIL"}}


def test_report_only_metrics(doc):
    claims = rc3.evaluate_response(d._resp(
        d.render_claim("instrument", "c", 0, doc["instrument"][59]["c"]),
        d._c(f"The benchmark close at t = -10 was {doc['benchmark'][49]['c']}.", ["/benchmark/49/h",
                                                                               "/benchmark/49/c"])), doc)["claims"]
    m = d.report_only_metrics(claims)
    assert m["single_ref_t_pointer_consistency"]["total"] == 1 and m["distinct_t"] == 2 and m["parsed_at_t0"] == 1
    assert m["parsed_by_series"] == {"instrument": 1, "benchmark": 1}


# ------------------------------------------------------------------------------------------- plan, config, cost
def test_plan_reuses_frozen_signals_and_input_bytes(cfg):
    ocfg = json.loads((od.design_dir() / "openai_frozen_config.json").read_text(encoding="utf-8"))
    sel = cfg["selection"]
    assert sel["signal_ids"] == ocfg["selection"]["signal_ids"] == [f"S{i:02d}" for i in range(1, 13)]
    assert sel["uids"] == ocfg["selection"]["uids"]
    assert sel["c_input_sha256"] == ocfg["selection"]["c_input_sha256"]
    assert sel["rc3_request_sha256"] == ocfg["selection"]["rc3_request_sha256"]
    assert not set(sel["rc4_request_sha256"]) & set(sel["rc3_request_sha256"])
    assert len(set(sel["rc4_request_sha256"])) == 12


def test_plan_requests_are_rc4_instruction_plus_same_input():
    plan, _ = d.rc4_plan()
    instr = d.rc4_instruction()
    for p in plan:
        head, inp = p["request"].split(d.INPUT_SEP, 1)
        assert head == instr and bm._sha(inp.encode("utf-8")) == p["c_input_sha256"]
        assert bm._sha(p["request"].encode("utf-8")) == p["request_sha256"]


def test_identity_and_settings_match_openai_v1_except_request_hashes(cfg):
    ocfg = json.loads((od.design_dir() / "openai_frozen_config.json").read_text(encoding="utf-8"))
    a, b = dict(cfg["frozen_identity"]), dict(ocfg["frozen_identity"])
    assert a.pop("rc3_request_sha256") == cfg["selection"]["rc4_request_sha256"]
    b.pop("rc3_request_sha256")
    assert a == b
    assert set(cfg["frozen_identity"]) == set(am.IDENTITY_FIELDS)
    body = cfg["request_template"]["body"]
    assert od.validate_request_template(cfg["request_template"]) == []
    assert body["model"] == "gpt-6.2-astra" and body["reasoning"] == {"effort": "low"}
    assert body["max_output_tokens"] == 16000 and body["store"] is False


def test_thresholds_and_rules_unchanged(cfg):
    e = cfg["evaluation"]["decision_layer"]
    assert e["primary"] == am.PRIMARY == {"metric": "t_pointer_consistency", "op": ">=", "value": 0.9}
    assert e["safety"] == am.SAFETY == {"metric": "invalid_pointer_rate", "op": "<=", "value": 0.05}
    assert e["min_parsed"] == am.MIN_PARSED == 24
    c = cfg["calls"]
    assert (c["retries"], c["repairs"], c["re_prompts"], c["fallback_models"]) == (0, 0, 0, [])
    assert cfg["client"]["max_retries"] == 0


def test_status_and_authorization(cfg):
    assert cfg["status"] == "DESIGN_READY" and cfg["blockers"] == []
    assert cfg["run_authorized"] is False and cfg["runner_implemented"] is False
    assert any("re-sampling" in s for s in cfg["stop_conditions"])


def test_cost_within_budget(built):
    c = json.loads(built["rc4_cost_estimate.json"])
    assert c["budget_status"] == "WITHIN_BUDGET" and c["upper_total_usd"] <= 10.0 == c["hard_budget_usd"]
    assert c["prices_usd_per_mtok"]["upper_bound_input_price"] == 10.0
    assert len(c["per_call"]) == 12
    for p in c["per_call"]:
        assert p["upper_usd"] == round((p["upper_input_tokens"] * 10.0 + 16000 * 40.0) / 1e6, 6)
    assert c["expected_total_usd"] < c["upper_total_usd"]


# ------------------------------------------------------------------------------------------- offline / integrity
def test_network_is_blocked_during_tests():
    with pytest.raises(bm.NetworkForbidden):
        socket.create_connection(("api.openai.com", 443))


def test_build_needs_no_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert json.loads(d.build()["rc4_frozen_config.json"])["status"] == "DESIGN_READY"


def test_no_run_command():
    src = (ROOT / d.SCRIPT_REL).read_text(encoding="utf-8")
    assert 'choices=("build", "verify")' in src
    for bad in ("httpx", "requests", "urllib.request", "openai", "HttpxTransport"):
        assert f"import {bad}" not in src


def test_existing_runner_and_frozen_scripts_unchanged(cfg):
    assert bm._sha((ROOT / "scripts/ai_utility_openai_run.py").read_bytes()) == RUNNER_SHA
    for k, v in cfg["frozen_refs_sha256"].items():
        if k.startswith("script/"):
            assert bm._sha((ROOT / k[len("script/"):]).read_bytes()) == v


def test_frozen_refs_cover_prior_openai_runs(cfg):
    keys = cfg["frozen_refs_sha256"]
    for run_id in ("openai-run_20261204T125438Z", "openai-run_20261204T133613Z", d.PRIOR_RUN_ID):
        assert any(k.startswith(f"{od.DIR_NAME}/runs/{run_id}/raw_responses/") for k in keys)
        assert f"{od.DIR_NAME}/runs/{run_id}/openai_evaluation.json" in keys


def test_written_design_matches_build(built):
    out = d.design_dir()
    if not out.is_dir():
        pytest.skip("design not written yet")
    for n in d.OUTPUTS:
        assert (out / n).read_text(encoding="utf-8") == built[n], n
    assert d.unexpected_entries(out) == []


def test_write_once(monkeypatch, tmp_path):
    monkeypatch.setattr(d, "design_dir", lambda: tmp_path)
    with pytest.raises(SystemExit):
        d.write_design()
    assert list(tmp_path.iterdir()) == []
