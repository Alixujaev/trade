"""Offline tests for scripts/ai_utility_anthropic_benchmark_design.py (no network, no API, no model)."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("auab_t", ROOT / "scripts" / "ai_utility_anthropic_benchmark_design.py")
ab = importlib.util.module_from_spec(_spec)
sys.modules["auab_t"] = ab
_spec.loader.exec_module(ab)
bm, am, rc3, run = ab.bm, ab.am, ab.rc3, ab.run

HAVE = (rc3.design_dir() / "rc3_frozen_config.json").is_file() and (bm.design_dir() / bm.OUTPUTS[0]).is_file()
needs_real = pytest.mark.skipif(not HAVE, reason="frozen RC3 / three-provider design not present")


@pytest.fixture(scope="module")
def built():
    return ab.build()


def _tmpl(**body_patch):
    t = copy.deepcopy(ab.REQUEST_TEMPLATE)
    t["body"].update(body_patch)
    return t


# 1. exact model id ---------------------------------------------------------------------------------------------
def test_exact_model_id():
    assert ab.MODEL_ID == "claude-fable-5-2" == ab.REQUEST_TEMPLATE["body"]["model"]
    assert bm.PROVIDERS["anthropic"]["api_model_id"] == ab.MODEL_ID
    assert ab.validate_request_template(_tmpl(model="claude-fable-5-1"))
    assert ab.validate_request_template(_tmpl(model="claude-opus-5-5"))


# 2. provider configuration validation ----------------------------------------------------------------------------
def test_frozen_template_is_valid():
    assert ab.validate_request_template(ab.REQUEST_TEMPLATE) == []
    assert ab.REQUEST_TEMPLATE["headers"]["anthropic-version"] == "2026-10-21"
    assert ab.REQUEST_TEMPLATE["url"] == "https://api.anthropic.com/v1/messages"


@pytest.mark.parametrize("patch", [{"tools": [{"type": "web_search_20260209"}]}, {"fallbacks": "default"},
                                   {"system": "x"}, {"speed": "fast"}, {"inference_geo": "us"},
                                   {"cache_control": {"type": "ephemeral"}}, {"max_tokens": 128000}])
def test_extra_or_changed_parameters_rejected(patch):
    assert ab.validate_request_template(_tmpl(**patch))


def test_header_and_endpoint_rules():
    t = copy.deepcopy(ab.REQUEST_TEMPLATE)
    t["headers"]["anthropic-version"] = "2023-06-01"
    assert ab.validate_request_template(t)
    t = copy.deepcopy(ab.REQUEST_TEMPLATE)
    t["headers"]["x-api-key"] = "sk-ant-api03-realkeyrealkey"
    assert ab.validate_request_template(t)
    t = copy.deepcopy(ab.REQUEST_TEMPLATE)
    t["url"] = "https://example.com/v1/messages"
    assert ab.validate_request_template(t)


# 3. temperature / seed omitted -----------------------------------------------------------------------------------
@pytest.mark.parametrize("k,v", [("temperature", 0), ("top_p", 1), ("top_k", 1), ("seed", 20261129)])
def test_sampling_and_seed_never_sent(k, v):
    assert k not in ab.REQUEST_TEMPLATE["body"]
    assert any(k in e for e in ab.validate_request_template(_tmpl(**{k: v})))


# 4. reasoning configuration ---------------------------------------------------------------------------------------
def test_reasoning_configuration():
    assert ab.REQUEST_TEMPLATE["body"]["output_config"] == {"effort": "low"}
    assert "thinking" not in ab.REQUEST_TEMPLATE["body"]
    for bad in ({"type": "disabled"}, {"type": "enabled", "budget_tokens": 2048}, {"type": "adaptive"}):
        assert ab.validate_request_template(_tmpl(thinking=bad))
    assert ab.validate_request_template(_tmpl(output_config={"effort": "none"}))
    assert ab.validate_request_template(_tmpl(output_config={"effort": "high"}))     # not the frozen level
    assert ab.validate_request_template(_tmpl(output_config={"effort": "low", "format": {"type": "json_schema"}}))


# 5-6. frozen selection and request hashes ------------------------------------------------------------------------
@needs_real
def test_frozen_selection_and_request_hashes(built):
    cfg = json.loads(built["anthropic_frozen_config.json"])
    rc3cfg = json.loads((rc3.design_dir() / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    assert cfg["selection"]["signal_ids"] == rc3cfg["calls"]["order"] == [f"S{i:02d}" for i in range(1, 13)]
    assert cfg["selection"]["rc3_request_sha256"] == [c["rc3_request_sha256"] for c in rc3cfg["calls"]["per_call"]]
    assert cfg["selection"]["c_input_sha256"] == [c["c_input_sha256"] for c in rc3cfg["calls"]["per_call"]]
    plan, _, _ = bm.frozen_plan()
    for p, h in zip(plan, cfg["selection"]["rc3_request_sha256"]):
        assert ev_sha(p["request"]) == h
        assert p["request"] == rc3.compose_rc3_request(json.dumps(p["doc"], separators=(",", ":"))) or \
            p["request"].split("\n\nINPUT:\n", 1)[0] == rc3.rc3_instruction()


def ev_sha(s: str) -> str:
    return ab.ev.sha256_text(s)


# 7-8. cost and budget guard ----------------------------------------------------------------------------------------
@needs_real
def test_cost_estimate(built):
    c = json.loads(built["anthropic_cost_estimate.json"])
    assert c["prices_usd_per_mtok"] == {"input": 8.0, "output": 40.0} and len(c["per_call"]) == 12
    for p in c["per_call"]:
        assert p["upper_usd"] == pytest.approx((p["upper_input_tokens"] * 8 + ab.MAX_TOKENS * 40) / 1e6, abs=1e-6)
        assert p["expected_usd"] < p["upper_usd"]
    assert c["upper_total_usd"] == pytest.approx(sum(p["upper_usd"] for p in c["per_call"]), abs=1e-4)
    assert c["expected_total_usd"] < c["upper_total_usd"] <= c["hard_budget_usd"] == 10.0
    assert c["budget_status"] == "WITHIN_BUDGET"


def test_budget_guard():
    assert ab.guard_allows(0.0, 0.7221)
    assert ab.guard_allows(9.2779, 0.7221)
    assert not ab.guard_allows(9.30, 0.7221)
    assert not ab.guard_allows(0.0, 10.01)
    with pytest.raises(ValueError):
        ab.guard_allows(-1, 0.1)


@needs_real
def test_budget_overrun_blocks_design_without_raising_budget(monkeypatch):
    monkeypatch.setattr(ab, "HARD_BUDGET_USD", 5.0)
    files = ab.build()
    cfg = json.loads(files["anthropic_frozen_config.json"])
    assert cfg["status"] == "DESIGN_BLOCKED" and cfg["budget"]["hard_budget_usd"] == 5.0
    assert any("exceeds" in b for b in cfg["blockers"])


# 9. key redaction ------------------------------------------------------------------------------------------------
def test_key_redaction():
    env = {"ANTHROPIC_API_KEY": "sk-ant-api03-TOPSECRET-abcdefgh"}
    assert "TOPSECRET" not in bm.redact(f"x-api-key: {env['ANTHROPIC_API_KEY']}", env)
    assert ab.REQUEST_TEMPLATE["headers"]["x-api-key"] == "<$ANTHROPIC_API_KEY>"


@needs_real
def test_design_never_contains_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-MUSTNOTLEAK0000000")
    for text in ab.build().values():
        assert "MUSTNOTLEAK" not in text and bm.redact(text) == text


# 10. no retry / repair / re-prompt ----------------------------------------------------------------------------------
@needs_real
def test_no_retry_repair_reprompt_policy(built):
    cfg = json.loads(built["anthropic_frozen_config.json"])
    assert cfg["calls"]["retries"] == cfg["calls"]["repairs"] == cfg["calls"]["re_prompts"] == 0
    assert cfg["client"]["sdk_max_retries"] == 0 and cfg["frozen_identity"]["retries"] == 0
    assert "no repair" in cfg["response_parsing"]["text"]
    spec = built["anthropic_runner_spec.md"]
    assert "never resumes, retries or re-sends" in spec and "max_retries=0" in spec


@needs_real
def test_amendment_decision_layer_reused_unmodified(built):
    cfg = json.loads(built["anthropic_frozen_config.json"])
    fi = cfg["frozen_identity"]
    assert set(fi) == set(am.IDENTITY_FIELDS)
    cr = {"kind": "PARSED", "parse_failure": None, "t_value_correct": True, "pointer_value_correct": True,
          "t_pointer_consistent": True, "invalid_pointer": False, "pointer_status": "OK", "offset_class": "T_PLUS_59",
          "t_in_range": True}
    m = rc3.metrics([dict(cr) for _ in range(30)], 12, 0)
    assert am.decide(m, ran=True, observed_identity=dict(fi), frozen=fi)["decision"] == "PASS"
    drift = {**fi, "n_calls": 5, "call_order": fi["call_order"][:5], "rc3_request_sha256": fi["rc3_request_sha256"][:5]}
    assert am.decide(m, ran=True, observed_identity=drift, frozen=fi)["decision"] == "VOID"
    assert am.decide(m, ran=True, observed_identity={**fi, "model_id": "claude-opus-4-8"}, frozen=fi)[
        "decision"] == "VOID"


# extra metrics ------------------------------------------------------------------------------------------------------
def test_extra_metrics_separate_addressing_from_extraction():
    doc = {"benchmark": [{"c": 50.0 + i, "t": i - 59} for i in range(60)],
           "instrument": [{"c": 100.0 + i, "h": 101.0 + i, "l": 99.0 + i, "o": 100.0 + i, "v": 10.0 + i, "t": i - 59}
                          for i in range(60)]}
    raw = json.dumps({"claims": [
        {"claim": "The instrument close at t = 0 was 159.", "evidence_refs": ["/instrument/59/c"],
         "claim_type": "OBSERVATION", "uncertainty": "LOW"},                                     # correct
        {"claim": "The instrument close at t = -1 was 150.", "evidence_refs": ["/instrument/58/c"],
         "claim_type": "OBSERVATION", "uncertainty": "LOW"},                                     # contradiction
        {"claim": "The instrument close at t = -2 was 157.", "evidence_refs": ["/instrument/2/c"],
         "claim_type": "OBSERVATION", "uncertainty": "LOW"}]})                                    # mis-addressed
    x = ab.extra_metrics(raw, doc)
    assert x["response_valid"] and x["numeric_claims"] == 3
    # claim 2: right bar, wrong number; claim 3: wrong bar (mis-addressed) whose cited value also differs
    assert x["contradicting_claims"] == 2 and x["unsupported_numeric_claims"] == 2
    res = rc3.evaluate_response(raw, doc)["claims"]
    assert [c["t_pointer_consistent"] for c in res] == [True, True, False]        # addressing
    assert [c["t_value_correct"] for c in res] == [True, False, True]             # extraction
    assert x["refs"] == x["refs_resolving"] == 3
    assert ab.extra_metrics("```json {}```", doc)["response_valid"] is False


# 11. no network / model invocation --------------------------------------------------------------------------------
def test_no_network_or_model_code():
    tree = ast.parse((ROOT / ab.SCRIPT_REL).read_text(encoding="utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
        {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not mods & {"requests", "httpx", "httpx2", "urllib", "http", "aiohttp", "anthropic", "openai", "socket"}
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"OllamaRunner", "generate", "execute", "urlopen", "create", "stream"}


@needs_real
def test_build_runs_under_no_network(monkeypatch):
    calls = []
    real = bm.no_network
    monkeypatch.setattr(bm, "no_network", lambda: (calls.append(1), real())[1])
    ab.build()
    assert calls == [1]


# 12. immutability ---------------------------------------------------------------------------------------------------
@needs_real
def test_existing_artifacts_unchanged(built):
    prot = rc3.protected_hashes()
    rc3_dir = run.file_hashes(rc3.design_dir())
    prior = ab.prior_design_hashes()
    ab.build()
    assert rc3.protected_hashes() == prot == json.loads(built["anthropic_frozen_config.json"])["protected_sha256"]
    assert run.file_hashes(rc3.design_dir()) == rc3_dir and ab.prior_design_hashes() == prior
    refs = json.loads(built["anthropic_frozen_config.json"])["frozen_refs_sha256"]
    assert refs["scripts/ai_utility_rc3.py"] == json.loads(
        (rc3.design_dir() / "rc3_frozen_config.json").read_text(encoding="utf-8"))["evaluator"]["sha256"]
    assert f"{bm.DIR_NAME}/benchmark_frozen_config.json" in refs


# 13. deterministic generation + write-once ---------------------------------------------------------------------------
@needs_real
def test_deterministic_and_write_once(built, monkeypatch, tmp_path):
    assert ab.build() == built
    assert json.loads(built["anthropic_frozen_config.json"])["status"] == "DESIGN_READY"
    monkeypatch.setattr(ab, "design_dir", lambda: tmp_path / "d")
    ab.write_design()
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == sorted(ab.OUTPUTS)
    ab.verify()
    with pytest.raises(SystemExit, match="write-once"):
        ab.write_design()
