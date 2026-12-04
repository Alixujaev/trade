"""Tests for scripts/ai_utility_rc3_amendment.py (RC3 methodology amendment 01; design only, nothing is run)."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurc3_amend", ROOT / "scripts" / "ai_utility_rc3_amendment.py")
am = importlib.util.module_from_spec(_spec)
sys.modules["aurc3_amend"] = am
_spec.loader.exec_module(am)
rc3 = am.rc3

ORIG = am.original_dir()
HAVE_ORIG = (ORIG / "rc3_frozen_config.json").is_file()
needs_orig = pytest.mark.skipif(not HAVE_ORIG, reason="frozen RC3 design not present on this machine")
ORIGINAL_SHA256 = {   # frozen RC3 design as written on 2026-12-04 (before this amendment)
    "rc3_confirmation_plan.md": "583893cd67fd19622b246a8503d3cb8d0c66750f0da1537367d73d3a9a2d2c69",
    "rc3_evaluation_spec.md": "67e124f24488152516d716068558c9d6088b186c37acab2c3e8f9c744978d690",
    "rc3_frozen_config.json": "b4ec1ebc407dfb8769dbefc770664d87100d1814c9768498d6f931aa923ee49b",
    "rc3_instruction.txt": "445c1e25ecbea9461ced8a9f5818fdd33a8d5b65fcf2e5066df96d72f06037ce",
    "rc3_selection.json": "399f075ac37fa016d9e32485652a0b980d521c8debf5907bba5f3bfda0f0c867",
}
EVALUATOR_SHA256 = "c5c4e314d401de02c980f6158f08d8e3c43eda215f62fdc15b33984209c03055"

IDENT = {"model_id": "qwen3:8b", "model_digest": "d" * 64,
         "options": {"num_ctx": 16384, "num_predict": 2048, "seed": 20261129, "temperature": 0}, "think": False,
         "output_json_schema_sha256": "s" * 64, "n_calls": 12, "call_order": [f"S{i:02d}" for i in range(1, 13)],
         "rc3_request_sha256": [f"{i:064x}" for i in range(12)], "retries": 0, "repairs": 0, "re_prompts": 0}


def _window():
    bars = [{"c": 100.5 + i, "h": 101.0 + i, "l": 99.0 + i, "o": 100.0 + i, "t": i - 59, "v": 50.0 + i}
            for i in range(60)]
    return {"benchmark": [dict(b) for b in bars], "instrument": bars}


def _claim(t, value, ptr):
    return {"claim": f"The instrument close on t = {t} was {value}.", "evidence_refs": [ptr],
            "claim_type": "OBSERVATION", "uncertainty": "LOW"}


def _m(claims):
    doc = _window()
    return rc3.metrics([rc3.evaluate_claim(c, doc) for c in claims])


def _good(n, wrong_value=False):
    doc = _window()
    return [_claim(t, 1.0 if wrong_value else doc["instrument"][t + 59]["c"], f"/instrument/{t + 59}/c")
            for t in range(-n, 0)]


# ------------------------------------------------------------------------------------------- 1-4 mapping & pointers
def test_t_minus_59_is_index_0():
    assert rc3.t_to_index(-59) == 0


def test_t_0_is_index_59():
    assert rc3.t_to_index(0) == 59


@pytest.mark.parametrize("t", [-59, -30, -10, -1, 0])
def test_pointer_mapping(t):
    r = rc3.evaluate_claim(_claim(t, 0.0, f"/instrument/{t + 59}/c"), _window())
    assert r["t_pointer_consistent"] and not r["invalid_pointer"] and r["offset_class"] == "T_PLUS_59"
    # the RCA error (index = -t) is never consistent: t + 59 == -t has no integer solution
    r = rc3.evaluate_claim(_claim(t, 0.0, f"/instrument/{-t}/c"), _window())
    assert not r["t_pointer_consistent"]
    assert r["offset_class"] == "MINUS_T"


@pytest.mark.parametrize("ptr", ["/instrument/60/c", "/instrument/-1/c", "/instrument/07/c", "/instrument/49",
                                 "/instrument/49/close", "/context/x", "/benchmark/49/c"])
def test_wrong_pointer_is_invalid(ptr):
    r = rc3.evaluate_claim(_claim(-10, 0.0, ptr), _window())
    assert r["invalid_pointer"] and not r["t_pointer_consistent"]


def test_out_of_range_t_is_invalid():
    r = rc3.evaluate_claim(_claim(3, 0.0, "/instrument/59/c"), _window())
    assert r["invalid_pointer"]


# ------------------------------------------------------------------------------------------- 5 value error vs primary
def test_value_error_does_not_fail_primary():
    m = _m(_good(30, wrong_value=True))
    assert m["t_value_accuracy"]["correct"] == 0 and m["pointer_value_accuracy"]["correct"] == 0
    assert m["t_pointer_consistency"]["rate"] == 1.0
    d = am.decide(m, ran=True, observed_identity=IDENT, frozen=IDENT)
    assert d["decision"] == "PASS" and d["primary"] == "PASS" and d["safety"] == "PASS"
    assert d["report_only"]["t_value_accuracy"]["rate"] == 0.0


def test_parse_failures_are_never_success():
    bad = [{"claim": "The benchmark price on t = 0 is 109.6.", "evidence_refs": ["/benchmark/59/c"],
            "claim_type": "OBSERVATION", "uncertainty": "LOW"}] * 10
    m = _m(_good(30) + bad)
    assert m["parsed_numeric_claims"] == 30 and m["total_numeric_claims"] == 40
    assert m["t_pointer_consistency"]["correct"] == 30
    assert am.strict_consistency(m) == {**am.strict_consistency(m), "correct": 30, "total": 40, "rate": 0.75}
    assert m["parse_failure_rate"]["correct"] == 10


# ------------------------------------------------------------------------------------------- 6-9 decision rules
def _rates(cons, inv, n=100):
    r = lambda x: {"correct": round(x * n), "total": n, "rate": x}  # noqa: E731
    return {"parsed_numeric_claims": n, "total_numeric_claims": n, "t_pointer_consistency": r(cons),
            "invalid_pointer_rate": r(inv), "t_value_accuracy": r(0.0), "pointer_value_accuracy": r(0.0),
            "parse_failure_rate": r(0.0)}


@pytest.mark.parametrize("cons,decision", [(0.90, "PASS"), (0.95, "PASS"), (0.8999, "FAIL"), (0.5, "FAIL")])
def test_primary_threshold_90(cons, decision):
    assert am.PRIMARY == {"metric": "t_pointer_consistency", "op": ">=", "value": 0.90}
    assert am.decide(_rates(cons, 0.0), ran=True, observed_identity=IDENT, frozen=IDENT)["decision"] == decision


@pytest.mark.parametrize("inv,decision", [(0.05, "PASS"), (0.0, "PASS"), (0.0501, "FAIL"), (0.2, "FAIL")])
def test_safety_threshold_5(inv, decision):
    assert am.SAFETY == {"metric": "invalid_pointer_rate", "op": "<=", "value": 0.05}
    d = am.decide(_rates(1.0, inv), ran=True, observed_identity=IDENT, frozen=IDENT)
    assert d["decision"] == decision and d["safety"] == ("PASS" if decision == "PASS" else "FAIL")


@pytest.mark.parametrize("n,decision", [(23, "INCONCLUSIVE"), (0, "INCONCLUSIVE"), (24, "PASS")])
def test_min_parsed_claims(n, decision):
    m = _m(_good(n)) if n else _m([])
    assert am.decide(m, ran=True, observed_identity=IDENT, frozen=IDENT)["decision"] == decision


def test_inconclusive_even_if_rates_are_perfect():
    assert am.decide(_rates(1.0, 0.0, n=23), ran=True, observed_identity=IDENT, frozen=IDENT)["decision"] == \
        "INCONCLUSIVE"


@pytest.mark.parametrize("field,value", [
    ("model_id", "qwen3:14b"), ("model_digest", "e" * 64), ("think", True),
    ("options", {**IDENT["options"], "temperature": 0.7}), ("options", {**IDENT["options"], "seed": 1}),
    ("output_json_schema_sha256", "x" * 64), ("n_calls", 13), ("retries", 1), ("repairs", 1), ("re_prompts", 1),
    ("call_order", list(reversed(IDENT["call_order"]))), ("rc3_request_sha256", ["0" * 64] * 12),
])
def test_identity_drift_is_void(field, value):
    obs = {**IDENT, field: value}
    d = am.decide(_rates(1.0, 0.0), ran=True, observed_identity=obs, frozen=IDENT)
    assert d["decision"] == "VOID" and field in d["identity_drift"]


def test_missing_identity_is_void_and_void_beats_inconclusive():
    assert am.decide(_rates(1.0, 0.0), ran=True, observed_identity=None, frozen=IDENT)["decision"] == "VOID"
    assert am.decide(_rates(1.0, 0.0, n=1), ran=True, observed_identity={}, frozen=IDENT)["decision"] == "VOID"


def test_not_run_and_report_only_never_decide():
    assert am.decide(None, ran=False)["decision"] == "NOT RUN"
    a = am.decide(_rates(0.95, 0.01), ran=True, observed_identity=IDENT, frozen=IDENT)
    b_rates = _rates(0.95, 0.01)
    b_rates["t_value_accuracy"] = {"correct": 100, "total": 100, "rate": 1.0}
    b = am.decide(b_rates, ran=True, observed_identity=IDENT, frozen=IDENT)
    assert a["decision"] == b["decision"] == "PASS"
    assert set(am.REPORT_ONLY) == {"t_value_accuracy", "pointer_value_accuracy", "parse_failure_rate"}
    assert am.MIN_PARSED == 24


# ------------------------------------------------------------------------------------------- real artifacts
@pytest.fixture(scope="module")
def built():
    return am.build()


@needs_orig
def test_frozen_identity_comes_from_original_config(built):
    cfg = json.loads((ORIG / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    a = json.loads(built["rc3_amendment_01_config.json"])
    fi = a["frozen_identity"]
    assert fi == am.frozen_identity(cfg)
    assert fi["model_id"] == "qwen3:8b"
    assert fi["model_digest"] == "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
    assert fi["options"] == {"num_ctx": 16384, "num_predict": 2048, "seed": 20261129, "temperature": 0}
    assert len(fi["rc3_request_sha256"]) == 12 and fi["n_calls"] == 12


@needs_orig
def test_amendment_content(built):
    a = json.loads(built["rc3_amendment_01_config.json"])
    assert a["status"] == "DESIGN_FROZEN_NOT_RUN" and a["run_authorized"] is False
    assert a["acceptance_status"]["decision"] == "NOT RUN"
    assert a["metrics"]["primary"]["metric"] == "t_pointer_consistency" and a["metrics"]["primary"]["value"] == 0.9
    assert a["metrics"]["safety"]["metric"] == "invalid_pointer_rate" and a["metrics"]["safety"]["value"] == 0.05
    assert a["min_parsed_numeric_claims"] == 24
    assert a["baseline_under_amended_rules"]["decision_if_applied"] == "FAIL"
    assert a["baseline_under_amended_rules"]["t_pointer_consistency"]["correct"] == 11
    assert a["amends"]["files_sha256"] == ORIGINAL_SHA256
    assert a["amends"]["evaluator"]["sha256"] == EVALUATOR_SHA256
    assert a["amendment_script"]["sha256"] == hashlib.sha256((ROOT / am.SCRIPT_REL).read_bytes()).hexdigest()


@needs_orig
def test_originals_byte_identical(built):
    for n, h in ORIGINAL_SHA256.items():
        assert hashlib.sha256((ORIG / n).read_bytes()).hexdigest() == h, n
    assert hashlib.sha256((ROOT / "scripts" / "ai_utility_rc3.py").read_bytes()).hexdigest() == EVALUATOR_SHA256
    cfg = json.loads((ORIG / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    now = rc3.protected_hashes()
    assert {k: now.get(k) for k in cfg["protected_sha256"]} == cfg["protected_sha256"]
    assert sorted(p.name for p in ORIG.iterdir() if p.is_file()) == sorted(ORIGINAL_SHA256)


@needs_orig
def test_amendment_is_deterministic(built):
    assert am.build() == built


@needs_orig
@pytest.mark.skipif(not am.amendment_dir().is_dir(), reason="amendment not written yet")
def test_written_amendment_equals_rebuild(built):
    for n, t in built.items():
        assert (am.amendment_dir() / n).read_text(encoding="utf-8") == t, n
    assert sorted(p.name for p in am.amendment_dir().iterdir()) == sorted(am.OUTPUTS)


@needs_orig
def test_amend_is_write_once(monkeypatch, tmp_path):
    target = tmp_path / "amendment_01"
    target.mkdir()
    monkeypatch.setattr(am, "amendment_dir", lambda: target)
    monkeypatch.setattr(sys, "argv", ["x", "amend"])
    with pytest.raises(SystemExit) as e:
        am.main()
    assert "write-once" in str(e.value) and list(target.iterdir()) == []


@needs_orig
def test_refuses_if_evaluator_changed(monkeypatch):
    real = am._sha
    monkeypatch.setattr(am, "_sha", lambda b: "0" * 64 if b == (ROOT / rc3.SCRIPT_REL).read_bytes() else real(b))
    with pytest.raises(SystemExit, match="evaluator"):
        am.load_original()


# ------------------------------------------------------------------------------------------- 12 no network / model
def test_source_has_no_runner_or_network():
    src = (ROOT / am.SCRIPT_REL).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imported |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            imported.add(n.module or "")
    assert not {m for m in imported if m.split(".")[0] in ("socket", "urllib", "http", "requests", "subprocess",
                                                            "ollama", "backtest")}, imported
    calls = {(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
             for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not calls & {"generate", "urlopen", "Popen", "create_connection", "OllamaRunner", "system", "build_design",
                        "load_sources"}
    assert '("amend", "verify")' in src and '"run"' not in src


@needs_orig
def test_build_makes_no_network_or_process_call(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network/process call attempted")
    for obj, name in ((socket.socket, "connect"), (socket, "create_connection"), (urllib.request, "urlopen"),
                      (subprocess, "Popen"), (subprocess, "run")):
        monkeypatch.setattr(obj, name, boom)
    assert set(am.build()) == set(am.OUTPUTS)
