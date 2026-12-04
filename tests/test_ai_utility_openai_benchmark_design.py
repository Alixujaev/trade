"""Offline tests for scripts/ai_utility_openai_benchmark_design.py (no network, no API, no key, no model)."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("auoai_t", ROOT / "scripts" / "ai_utility_openai_benchmark_design.py")
od = importlib.util.module_from_spec(_spec)
sys.modules["auoai_t"] = od
_spec.loader.exec_module(od)
ab, bm, am, rc3 = od.ab, od.bm, od.am, od.rc3

HAVE = (ab.design_dir() / "anthropic_frozen_config.json").is_file() and \
    (rc3.design_dir() / "rc3_frozen_config.json").is_file()
pytestmark = pytest.mark.skipif(not HAVE, reason="frozen designs not present")


@pytest.fixture(autouse=True)
def offline():
    with bm.no_network():
        yield


@pytest.fixture(scope="module")
def built():
    with bm.no_network():
        return od.build()


@pytest.fixture(scope="module")
def plan():
    with bm.no_network():
        return bm.frozen_plan()[0]


def cfg_of(built):
    return json.loads(built["openai_frozen_config.json"])


# ------------------------------------------------------------------------------------------- isolation
def test_module_has_no_network_sdk_or_model_code():
    tree = ast.parse((ROOT / od.SCRIPT_REL).read_text(encoding="utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
        {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not mods & {"requests", "httpx", "urllib", "http", "aiohttp", "anthropic", "openai", "socket"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"OllamaRunner", "execute", "urlopen", "HttpxTransport", "send", "post", "environ", "getenv"}


def test_build_is_deterministic_and_ready(built):
    assert od.build() == built
    cfg = cfg_of(built)
    assert cfg["status"] == "OPENAI_DESIGN_READY" and cfg["blockers"] == [] and cfg["run_authorized"] is False
    assert set(built) == set(od.OUTPUTS)


# ------------------------------------------------------------------------------------------- frozen inputs
def test_selection_and_hashes_equal_rc3_and_anthropic(built, plan):
    s = cfg_of(built)["selection"]
    rc3cfg = json.loads((rc3.design_dir() / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    acfg = json.loads((ab.design_dir() / "anthropic_frozen_config.json").read_text(encoding="utf-8"))
    assert s["signal_ids"] == rc3cfg["calls"]["order"] == [f"S{i:02d}" for i in range(1, 13)]
    assert s["rc3_request_sha256"] == [c["rc3_request_sha256"] for c in rc3cfg["calls"]["per_call"]]
    for k in ("signal_ids", "uids", "c_input_sha256", "rc3_request_sha256", "rc3_instruction_sha256"):
        assert s[k] == acfg["selection"][k]
    assert [bm.ev.sha256_text(p["request"]) for p in plan] == s["rc3_request_sha256"]


def test_request_body_carries_exact_frozen_request(built, plan):
    t = cfg_of(built)["request_template"]
    assert od.validate_request_template(t) == []
    for p in plan:
        body = copy.deepcopy(t["body"])
        body["input"][0]["content"] = p["request"]
        head, payload = body["input"][0]["content"].split("\n\nINPUT:\n", 1)
        assert head == rc3.rc3_instruction() and json.loads(payload) == p["doc"]
        assert bm.ev.sha256_text(body["input"][0]["content"]) == p["request_sha256"]
    assert t["body"] == {"model": "gpt-6.2-astra", "input": [{"role": "user", "content":
                         "<frozen RC3 request text for the signal>"}], "max_output_tokens": 16000,
                         "reasoning": {"effort": "low"}, "store": False}


@pytest.mark.parametrize("patch,needle", [
    (lambda b: b.update(model="gpt-6.2-sol"), "model"),
    (lambda b: b.update(reasoning={"effort": "none"}), "reasoning"),
    (lambda b: b.update(reasoning={"effort": "medium"}), "reasoning"),
    (lambda b: b.update(max_output_tokens=25000), "max_output_tokens"),
    (lambda b: b.update(store=True), "store"),
    (lambda b: b.update(temperature=0), "temperature"),
    (lambda b: b.update(text={"format": {"type": "json_schema"}}), "text"),
    (lambda b: b.update(tools=[]), "tools"),
    (lambda b: b.update(background=True), "background"),
    (lambda b: b.update(service_tier="priority"), "service_tier"),
    (lambda b: b.update(instructions="be careful"), "instructions"),
    (lambda b: b["input"].append({"role": "user", "content": "x"}), "input"),
])
def test_invalid_templates_rejected(patch, needle):
    t = copy.deepcopy(od.REQUEST_TEMPLATE)
    patch(t["body"])
    errs = od.validate_request_template(t)
    assert errs and any(needle in e for e in errs)


def test_header_template_has_no_key():
    t = copy.deepcopy(od.REQUEST_TEMPLATE)
    assert t["headers"]["authorization"] == "Bearer <$OPENAI_API_KEY>"
    t["headers"]["authorization"] = "Bearer sk-proj-real"
    assert od.validate_request_template(t)


# ------------------------------------------------------------------------------------------- identity / decision
def test_returned_model_rule():
    assert od.returned_model_ok(["gpt-6.2-astra"] * 12)
    assert od.returned_model_ok(["gpt-6.2-astra-2026-11-20"] * 12)
    assert not od.returned_model_ok(["gpt-6.2-astra", "gpt-6.2-astra-2026-11-20"])
    for bad in ("gpt-6.2-sol", "gpt-6.2-astra-mini", "gpt-6.2-astra-latest", "GPT-6.2-astra", ""):
        assert not od.returned_model_ok([bad])
    assert not od.returned_model_ok([])


def test_frozen_identity_feeds_amendment_decide(built, plan):
    fi = cfg_of(built)["frozen_identity"]
    assert set(fi) == set(am.IDENTITY_FIELDS) and fi["n_calls"] == 12 and fi["retries"] == 0
    claims = []
    for p in plan:
        doc = p["doc"]
        raw = json.dumps({"claims": [{"claim": f"Close at t = {t} was {doc['instrument'][t + 59]['c']}.",
                                      "evidence_refs": [f"/instrument/{t + 59}/c"], "claim_type": "OBSERVATION",
                                      "uncertainty": "LOW"} for t in (-1, -2, -3)]})
        claims += rc3.evaluate_response(raw, doc)["claims"]
    m = rc3.metrics(claims, 12, 0)
    assert am.decide(m, ran=True, observed_identity=fi, frozen=fi)["decision"] == "PASS"
    drift = {**fi, "model_id": "gpt-6.2-sol"}
    assert am.decide(m, ran=True, observed_identity=drift, frozen=fi)["decision"] == "VOID"
    few = rc3.metrics(claims[:20], 12, 0)
    assert am.decide(few, ran=True, observed_identity=fi, frozen=fi)["decision"] == "INCONCLUSIVE"
    ev = cfg_of(built)["evaluation"]
    assert (ev["decision_layer"]["primary"], ev["decision_layer"]["safety"], ev["min_parsed_numeric_claims"]) == \
        (am.PRIMARY, am.SAFETY, 24)


# ------------------------------------------------------------------------------------------- cost / budget
def test_cost_estimate_exact_and_within_budget(built):
    c = json.loads(built["openai_cost_estimate.json"])
    assert len(c["per_call"]) == 12
    for p in c["per_call"]:
        assert p["upper_usd"] == pytest.approx((p["upper_input_tokens"] * 8 + 16000 * 40) / 1e6, abs=1e-6)
        assert p["expected_usd"] == pytest.approx((p["expected_input_tokens"] * 8 + 4000 * 40) / 1e6, abs=1e-6)
        assert p["upper_input_tokens"] < 272_000
    assert c["upper_total_usd"] == pytest.approx(sum(p["upper_usd"] for p in c["per_call"]), abs=1e-4)
    assert c["expected_total_usd"] < c["upper_total_usd"] <= c["hard_budget_usd"] == 10.0
    assert c["budget_status"] == "WITHIN_BUDGET"


def test_budget_guard():
    assert od.guard_allows(9.0, 1.0) and not od.guard_allows(9.5, 0.7221)
    with pytest.raises(ValueError):
        od.guard_allows(-1, 0)


def test_over_budget_blocks(monkeypatch):
    monkeypatch.setattr(od, "MAX_OUTPUT_TOKENS", 25_000)
    monkeypatch.setattr(od, "REQUEST_TEMPLATE", {**od.REQUEST_TEMPLATE, "body": {**od.REQUEST_TEMPLATE["body"],
                                                                                  "max_output_tokens": 25_000}})
    cfg = json.loads(od.build()["openai_frozen_config.json"])
    assert cfg["status"] == "BLOCKED" and "exceeds" in cfg["blockers"][0]


def test_unverified_required_fact_blocks(monkeypatch):
    facts = list(od.FACTS)
    facts[0] = (facts[0][0], facts[0][1], "NOT_STATED")
    monkeypatch.setattr(od, "FACTS", facts)
    cfg = json.loads(od.build()["openai_frozen_config.json"])
    assert cfg["status"] == "BLOCKED"


def test_open_items_are_documented(built):
    v = built["openai_model_verification.md"]
    assert "EXAMPLE_ONLY" in v and "NOT_STATED" in v and "25,000" in v
    st = {f[0]: f[2] for f in od.FACTS}
    assert st["What `response.model` returns (bare ID vs snapshot ID)"] == "NOT_STATED"
    assert all(od.FACTS[i][2] == "VERIFIED" for i in od.REQUIRED)


# ------------------------------------------------------------------------------------------- secrets / integrity
def test_design_contains_no_key_material(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-SHOULDNEVERAPPEAR1234567890")
    for text in od.build().values():
        assert "SHOULDNEVERAPPEAR" not in text and bm.redact(text) == text


def test_build_is_read_only(built):
    before = (rc3.protected_hashes(), od.prior_design_hashes(), run_hashes())
    od.build()
    assert (rc3.protected_hashes(), od.prior_design_hashes(), run_hashes()) == before
    cfg = cfg_of(built)
    assert cfg["protected_sha256"] == before[0]
    assert any(k.startswith("anthropic_only_benchmark_v1/") for k in cfg["frozen_refs_sha256"])


def run_hashes():
    return od.run.file_hashes(rc3.design_dir())


def test_write_once_verify_and_runs_dir(monkeypatch, tmp_path):
    d = tmp_path / od.DIR_NAME
    monkeypatch.setattr(od, "design_dir", lambda: d)
    od.write_design()
    od.verify()
    with pytest.raises(SystemExit, match="write-once"):
        od.write_design()
    (d / "runs").mkdir()
    od.verify()
    (d / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        od.verify()
    (d / "notes.txt").unlink()
    f = d / "openai_cost_estimate.json"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(SystemExit):
        od.verify()
