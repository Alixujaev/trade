"""Offline tests for scripts/ai_utility_api_benchmark_design.py (no network, no API, no model)."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
from pathlib import Path
import socket
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aubm_t", ROOT / "scripts" / "ai_utility_api_benchmark_design.py")
bm = importlib.util.module_from_spec(_spec)
sys.modules["aubm_t"] = bm
_spec.loader.exec_module(bm)

HAVE = (bm.rc3.design_dir() / "rc3_frozen_config.json").is_file() and \
    (bm.run.runs_root() / bm.VOID_RUN_ID / "rc3_call_log.jsonl").is_file()
needs_real = pytest.mark.skipif(not HAVE, reason="frozen RC3 artifacts not present")


@pytest.fixture(scope="module")
def built():
    return bm.build()


# ------------------------------------------------------------------------------------------- no network / no API
def test_module_has_no_network_sdk_or_model_code():
    tree = ast.parse((ROOT / bm.SCRIPT_REL).read_text(encoding="utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
        {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not mods & {"requests", "httpx", "httpx2", "urllib", "http", "aiohttp", "anthropic", "openai", "google"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"OllamaRunner", "generate", "execute", "urlopen", "create", "responses", "messages"}


def test_no_network_guard_blocks_connections():
    with bm.no_network():
        with pytest.raises(bm.NetworkForbidden):
            socket.create_connection(("api.anthropic.com", 443))
        with pytest.raises(bm.NetworkForbidden):
            socket.getaddrinfo("api.openai.com", 443)
        s = socket.socket()
        try:
            with pytest.raises(bm.NetworkForbidden):
                s.connect(("127.0.0.1", 11434))
        finally:
            s.close()
    assert socket.create_connection is not None and socket.getaddrinfo.__name__ != "_refuse"


@needs_real
def test_build_runs_inside_no_network(monkeypatch):
    seen = []
    real = bm.no_network

    def spy():
        seen.append(True)
        return real()
    monkeypatch.setattr(bm, "no_network", spy)
    bm.build()
    assert seen == [True]


# ------------------------------------------------------------------------------------------- frozen inputs
@needs_real
def test_frozen_refs_match_files_and_missing_dependency_stops(monkeypatch, tmp_path):
    refs = bm.frozen_refs()
    assert refs["scripts/ai_utility_rc3.py"] == json.loads(
        (bm.rc3.design_dir() / "rc3_frozen_config.json").read_text(encoding="utf-8"))["evaluator"]["sha256"]
    assert refs["rc3/rc3_instruction.txt"] == bm._sha((bm.rc3.design_dir() / "rc3_instruction.txt").read_bytes())
    monkeypatch.setattr(bm.run, "runs_root", lambda: tmp_path)
    with pytest.raises(SystemExit, match="missing frozen dependencies"):
        bm.frozen_refs()


@needs_real
def test_selection_is_deterministic_and_frozen(built):
    assert bm.build() == built
    cfg = json.loads(built["benchmark_frozen_config.json"])
    rc3cfg = json.loads((bm.rc3.design_dir() / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    assert cfg["source_selection"]["signal_ids"] == rc3cfg["calls"]["order"]
    assert cfg["request"]["rc3_request_sha256"] == [c["rc3_request_sha256"] for c in rc3cfg["calls"]["per_call"]]
    assert cfg["calls"]["planned_total"] == 36 and cfg["calls"]["per_provider"] == 12
    assert cfg["calls"]["executable_now"] == 24 and cfg["blocked_providers"] == ["google"]
    assert cfg["calls"]["retries"] == cfg["calls"]["repairs"] == cfg["calls"]["re_prompts"] == 0
    assert cfg["status"] == "DESIGN_FROZEN_NOT_RUN" and cfg["run_authorized"] is False


@needs_real
def test_requests_carry_only_instruction_and_c_payload():
    plan, _, _ = bm.frozen_plan()
    for p in plan:
        assert set(p["doc"]) == {"benchmark", "instrument"}
        head, payload = p["request"].split("\n\nINPUT:\n", 1)
        assert head == bm.rc3.rc3_instruction() and json.loads(payload) == p["doc"]
        for banned in ("grade", "INCORRECT", "unblind", "controls_D", "NOVEL"):
            assert banned not in payload


# ------------------------------------------------------------------------------------------- providers / settings
def test_provider_statuses_are_explicit_and_not_substituted():
    assert {p: bm.PROVIDERS[p]["status"] for p in bm.PROVIDERS} == {
        "anthropic": "VERIFIED", "openai": "VERIFIED_WITH_OPEN_ITEMS", "google": "BLOCKED"}
    assert bm.PROVIDERS["google"]["api_model_id"] == "gemini-4-argon" and bm.SETTINGS["google"] is None
    for p in bm.PROVIDERS.values():
        assert p["sources"] and all(s.startswith("https://") for s in p["sources"])


def test_valid_settings_pass():
    for p in bm.PROVIDERS:
        assert bm.validate_settings(p, bm.SETTINGS[p]) == []


@pytest.mark.parametrize("provider,patch,needle", [
    ("anthropic", {"model": "claude-opus-5-5"}, "model"),
    ("anthropic", {"fallbacks": [{"model": "claude-opus-4-8"}]}, "fallbacks"),
    ("anthropic", {"temperature": 0}, "sampling"),
    ("anthropic", {"tools": [{"type": "web_search_20260209"}]}, "tools"),
    ("anthropic", {"output_config_format": {"type": "json_schema"}}, "structured"),
    ("anthropic", {"sdk_max_retries": 2}, "retries"),
    ("anthropic", {"max_tokens": 64000}, "output cap"),
    ("openai", {"store": True}, "store"),
    ("openai", {"reasoning": {"effort": "none"}}, "none"),
    ("openai", {"text_format": "json_schema"}, "structured"),
    ("openai", {"batch": True}, "batch"),
    ("openai", {"model": "gpt-6.2-sol"}, "model"),
])
def test_invalid_settings_rejected(provider, patch, needle):
    s = copy.deepcopy(bm.SETTINGS[provider])
    s.update(patch)
    errs = bm.validate_settings(provider, s)
    assert errs and any(needle in e for e in errs)


def test_blocked_provider_cannot_get_settings():
    assert bm.validate_settings("google", {"model": "gemini-4-carbon"})


# ------------------------------------------------------------------------------------------- secrets
def test_redaction_masks_env_values_and_key_shapes():
    env = {"ANTHROPIC_API_KEY": "sk-ant-api03-SECRETvalue123456", "OPENAI_API_KEY": "sk-proj-abcdefghijklmnop1234",
           "GEMINI_API_KEY": "AIzaSyA1234567890abcdefghijklmn"}
    msg = (f"headers x-api-key={env['ANTHROPIC_API_KEY']} Authorization: Bearer {env['OPENAI_API_KEY']} "
           f"key={env['GEMINI_API_KEY']} other sk-ant-zzzzzzzzzzzzzzzz")
    out = bm.redact(msg, env)
    for v in env.values():
        assert v not in out
    assert "sk-ant-zzzz" not in out and out.count(bm.REDACTED) >= 4
    assert bm.redact("t = -10 is index 49", env) == "t = -10 is index 49"


def test_key_status_never_returns_values():
    st = bm.key_status({"ANTHROPIC_API_KEY": "sk-ant-secretsecret"})
    assert st == {"anthropic": "SET", "openai": "MISSING", "google": "MISSING"}
    assert "secret" not in json.dumps(st)


@needs_real
def test_design_contains_no_key_material(built, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-SHOULDNEVERAPPEAR123")
    files = bm.build()
    for text in files.values():
        assert "SHOULDNEVERAPPEAR" not in text and bm.redact(text) == text


# ------------------------------------------------------------------------------------------- cost
def test_cost_calculation():
    a = bm.PROVIDERS["anthropic"]["pricing_usd_per_mtok"]
    o = bm.PROVIDERS["openai"]["pricing_usd_per_mtok"]
    assert bm.cost_usd(1_000_000, 0, a) == pytest.approx(8.0)
    assert bm.cost_usd(10_000, 16_000, a) == pytest.approx(0.08 + 0.64)
    assert bm.cost_usd(272_000, 1_000, o) == pytest.approx((272_000 * 8 + 1_000 * 40) / 1e6)
    assert bm.cost_usd(272_001, 1_000, o) == pytest.approx((272_001 * 16 + 1_000 * 60) / 1e6)
    with pytest.raises(ValueError):
        bm.cost_usd(-1, 0, a)


@needs_real
def test_cost_estimate_bounded(built):
    c = json.loads(built["cost_estimate.json"])
    assert len(c["per_request_tokens"]) == 12
    for t in c["per_request_tokens"]:
        assert t["upper_input_tokens"] >= t["expected_input_tokens_claude"] >= t["expected_input_tokens"]
    for p in ("anthropic", "openai"):
        pr = c["providers"][p]
        assert pr["expected_usd"] < pr["upper_usd"] <= bm.PROVIDER_CAP_USD
        assert pr["upper_per_call_usd"] == pytest.approx(
            bm.cost_usd(max(t["upper_input_tokens"] for t in c["per_request_tokens"]), bm.MAX_OUTPUT_TOKENS,
                        bm.PROVIDERS[p]["pricing_usd_per_mtok"]), abs=1e-4)
    assert c["upper_total_usd_36_calls"] <= c["hard_budget_usd"] == 30.0


# ------------------------------------------------------------------------------------------- evaluation helpers
def test_pointer_resolution_and_grounding():
    doc = {"instrument": [{"c": 1.0, "t": i - 59} for i in range(60)], "benchmark": []}
    assert bm.resolve_pointer(doc, "/instrument/59/c") == (True, 1.0)
    for bad in ("/instrument/60/c", "/instrument/-1/c", "/instrument/01/c", "/instrument/5/x", "instrument/1", "/x"):
        assert bm.resolve_pointer(doc, bad)[0] is False
    raw = json.dumps({"claims": [
        {"claim": "a", "evidence_refs": ["/instrument/59/c", "/instrument/70/c"], "claim_type": "OBSERVATION",
         "uncertainty": "LOW"},
        {"claim": "b", "evidence_refs": ["/instrument/0/t"], "claim_type": "OBSERVATION", "uncertainty": "LOW"}]})
    g = bm.grounding(raw, doc)
    assert (g["refs"], g["refs_resolving"], g["claims"], g["claims_fully_grounded"]) == (3, 2, 2, 1)
    assert bm.grounding("not json", doc)["schema_valid"] is False


# ------------------------------------------------------------------------------------------- integrity
@needs_real
def test_build_is_read_only_and_originals_unchanged(built):
    before = bm.rc3.protected_hashes()
    rc3_dir = bm.run.file_hashes(bm.rc3.design_dir())
    bm.build()
    assert bm.rc3.protected_hashes() == before == json.loads(built["benchmark_frozen_config.json"])["protected_sha256"]
    assert bm.run.file_hashes(bm.rc3.design_dir()) == rc3_dir


@needs_real
def test_design_is_write_once(monkeypatch, tmp_path):
    monkeypatch.setattr(bm, "design_dir", lambda: tmp_path / "d")
    bm.write_design()
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == sorted(bm.OUTPUTS)
    bm.verify()
    with pytest.raises(SystemExit, match="write-once"):
        bm.write_design()
    (tmp_path / "d" / "cost_estimate.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        bm.verify()
