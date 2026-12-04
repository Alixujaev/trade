"""Tests for scripts/ai_utility_rc3.py (RC3 confirmation experiment: design only, nothing is run)."""

from __future__ import annotations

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
_spec = importlib.util.spec_from_file_location("aurc3", ROOT / "scripts" / "ai_utility_rc3.py")
rc3 = importlib.util.module_from_spec(_spec)
sys.modules["aurc3"] = rc3
_spec.loader.exec_module(rc3)

import backtest.ai_utility_eval as ev  # noqa: E402

DESIGN = rc3.design_dir()
REAL = (rc3.OUT_ROOT / rc3.RUN_ID / "call_log.jsonl").is_file()
needs_real = pytest.mark.skipif(not REAL, reason="frozen pilot artifacts not present on this machine")


def _window():
    bars = [{"c": 100.5 + i, "h": 101.0 + i, "l": 99.0 + i, "o": 100.0 + i, "t": i - 59, "v": 50.0 + i}
            for i in range(60)]
    return {"benchmark": [{**b, "c": b["c"] + 1000} for b in bars], "instrument": bars}


def _c(text, refs):
    return {"claim": text, "evidence_refs": refs, "claim_type": "OBSERVATION", "uncertainty": "LOW"}


# ------------------------------------------------------------------------------------------- 1-5 mapping
@pytest.mark.parametrize("t,idx", [(-59, 0), (-58, 1), (-10, 49), (-1, 58), (0, 59)])
def test_t_to_index(t, idx):
    assert rc3.t_to_index(t) == idx
    assert rc3.index_to_t(idx) == t


@pytest.mark.parametrize("t", [1, 5, -60, -100, 0.5, True, None, "0"])
def test_out_of_range_t(t):
    assert rc3.t_to_index(t) is None


@pytest.mark.parametrize("i", [-1, 60, 61, True])
def test_out_of_range_index(i):
    assert rc3.index_to_t(i) is None


def test_mapping_matches_window_layout():
    doc = _window()
    rc3.check_window(doc)
    for t in range(-59, 1):
        assert doc["instrument"][rc3.t_to_index(t)]["t"] == t
    bad = _window()
    bad["instrument"] = list(reversed(bad["instrument"]))
    with pytest.raises(ValueError):
        rc3.check_window(bad)


# ------------------------------------------------------------------------------------------- 6 field/value extraction
@pytest.mark.parametrize("text,t,series,field,value", [
    ("The instrument close on t = -10 was 101.25.", -10, "instrument", "c", 101.25),
    ("The benchmark high on t = 0 was 125.62.", 0, "benchmark", "h", 125.62),
    ("The benchmark index had a volume of 54.0 on the bar with t = -59.", -59, "benchmark", "v", 54.0),
    ("The instrument closed at 107.52 on t = 0.", 0, "instrument", "c", 107.52),
    ("Low at t=−3 is 99.5", -3, "instrument", "l", 99.5),
    ("The opening value on t = 5 was 100.0.", 5, "instrument", "o", 100.0),     # out of range is still PARSED
])
def test_parse_claim_extracts(text, t, series, field, value):
    p = rc3.parse_claim(text)
    assert (p.kind, p.t, p.series, p.field, p.value) == ("PARSED", t, series, field, value)


@pytest.mark.parametrize("text,reason", [
    ("The window has 60 bars with a close above 100.", "NO_T"),
    ("The close on t = 0 was 101.2 and on t = -1 was 100.9.", "MULTI_T"),
    ("The close on t = -1.5 was 101.2.", "NON_INTEGER_T"),
    ("The instrument closed at 103.26, higher than its close on t = -1.", "COMPARATIVE"),
    ("The benchmark price on t = 0 is 109.62.", "NO_FIELD"),
    ("The high on t = 0 was 104.68 above the low.", "MULTI_FIELD"),
    ("The instrument and benchmark close on t = 0 was 101.0.", "MULTI_SERIES"),
    ("The close on t = 0 was 101.2, up 1.2.", "MULTI_NUMBER"),
])
def test_parse_failures(text, reason):
    p = rc3.parse_claim(text)
    assert (p.kind, p.reason) == ("PARSE_FAILURE", reason)
    assert reason in rc3.PARSE_FAILURES


@pytest.mark.parametrize("text", ["The setup was confirmed on t = 0.", "Prices are rebased as of t = 0",
                                  "The trend is up."])
def test_non_numeric(text):
    assert rc3.parse_claim(text).kind == "NON_NUMERIC"


def test_vocabulary_equals_rca():
    rca = rc3._load("aurca_t", "scripts/ai_utility_rca.py")
    assert rc3.FIELD_WORD == rca.FIELD_WORD
    assert rc3.NUM_RE.pattern == rca.NUM_RE.pattern


# ------------------------------------------------------------------------------------------- 7-8 pointers
@pytest.mark.parametrize("p,status,idx,key", [
    ("/instrument/49/c", "OK", 49, "c"), ("/benchmark/0/v", "OK", 0, "v"), ("/instrument/59/t", "OK", 59, "t"),
    ("/instrument/49", "NO_KEY", 49, None), ("/instrument/49/close", "UNKNOWN_KEY", 49, "close"),
    ("/instrument/60/c", "INDEX_OUT_OF_RANGE", 60, "c"), ("/instrument/-1/c", "INDEX_OUT_OF_RANGE", -1, "c"),
    ("/instrument/07/c", "INDEX_OUT_OF_RANGE", 7, "c"), ("/context/target_source", "NOT_BAR", None, None),
    ("instrument/1/c", "NOT_BAR", None, None),
])
def test_parse_pointer(p, status, idx, key):
    r = rc3.parse_pointer(p, _window())
    assert (r.status, r.index, r.key) == (status, idx, key)


@pytest.mark.parametrize("t", [-59, -58, -10, -1, 0])
def test_pointer_to_index_mapping(t):
    doc = _window()
    p = rc3.parse_pointer(f"/instrument/{t + 59}/c", doc)
    assert p.status == "OK" and rc3.index_to_t(p.index) == t
    assert doc["instrument"][p.index]["t"] == t


def test_primary_pointer_prefers_claimed_field():
    doc = _window()
    p = rc3.primary_pointer(["/benchmark/49/c", "/instrument/49/t", "/instrument/49/c"], "instrument", "c", doc)
    assert p.raw == "/instrument/49/c"
    assert rc3.primary_pointer(["/benchmark/49/c"], "instrument", "c", doc) is None


# ------------------------------------------------------------------------------------------- 9-11 checks
def test_t_value_and_pointer_value_correct():
    doc = _window()
    v = doc["instrument"][49]["c"]
    r = rc3.evaluate_claim(_c(f"The instrument close on t = -10 was {v}.", ["/instrument/49/c"]), doc)
    assert r["t_value_correct"] and r["pointer_value_correct"] and r["t_pointer_consistent"]
    assert not r["invalid_pointer"] and r["offset_class"] == "T_PLUS_59"


def test_t_value_wrong():
    doc = _window()
    r = rc3.evaluate_claim(_c("The instrument close on t = -10 was 1.0.", ["/instrument/49/c"]), doc)
    assert not r["t_value_correct"] and not r["pointer_value_correct"] and r["t_pointer_consistent"]


def test_old_minus_t_error_is_inconsistent():
    """RCA pattern: value of t = -10 stated, pointer /instrument/10 cited."""
    doc = _window()
    v = doc["instrument"][49]["c"]
    r = rc3.evaluate_claim(_c(f"The instrument close on t = -10 was {v}.", ["/instrument/10/c"]), doc)
    assert r["t_value_correct"] and not r["pointer_value_correct"] and not r["t_pointer_consistent"]
    assert r["offset_class"] == "MINUS_T" and not r["invalid_pointer"]


def test_pointer_value_right_but_t_wrong():
    doc = _window()
    v = doc["instrument"][10]["c"]
    r = rc3.evaluate_claim(_c(f"The instrument close on t = -10 was {v}.", ["/instrument/10/c"]), doc)
    assert not r["t_value_correct"] and r["pointer_value_correct"] and not r["t_pointer_consistent"]


def test_field_mismatch_and_series():
    doc = _window()
    v = doc["benchmark"][59]["c"]
    r = rc3.evaluate_claim(_c(f"The benchmark close on t = 0 was {v}.", ["/benchmark/59/h"]), doc)
    assert r["t_value_correct"] and not r["t_pointer_consistent"] and not r["pointer_value_correct"]
    r = rc3.evaluate_claim(_c(f"The benchmark close on t = 0 was {v}.", ["/instrument/59/c"]), doc)
    assert r["pointer_status"] == "NO_SERIES_POINTER" and r["invalid_pointer"]


def test_t_key_pointer_never_counts_as_value():
    doc = _window()
    r = rc3.evaluate_claim(_c("The instrument close on t = 0 was -59.", ["/instrument/0/t"]), doc)
    assert not r["pointer_value_correct"]


@pytest.mark.parametrize("text,refs,status", [
    ("The instrument close on t = 3 was 100.0.", ["/instrument/62/c"], "INDEX_OUT_OF_RANGE"),
    ("The instrument close on t = 0 was 159.5.", ["/instrument/-0/c"], "INDEX_OUT_OF_RANGE"),
    ("The instrument close on t = 0 was 159.5.", ["/instrument/59"], "NO_KEY"),
])
def test_invalid_pointer(text, refs, status):
    r = rc3.evaluate_claim(_c(text, refs), _window())
    assert r["invalid_pointer"] and not r["t_pointer_consistent"]
    assert r["pointer_status"] == status


def test_out_of_range_t_is_invalid_not_parse_failure():
    r = rc3.evaluate_claim(_c("The instrument close on t = 3 was 100.0.", ["/instrument/59/c"]), _window())
    assert r["kind"] == "PARSED" and not r["t_in_range"] and r["invalid_pointer"] and not r["t_value_correct"]


def test_evaluate_response_schema_invalid_is_not_repaired():
    res = rc3.evaluate_response("not json", _window())
    assert res == {"schema_valid": False, "failure": "NOT_JSON", "claims": []}


def test_metrics_and_verdict():
    doc = _window()
    good = [_c(f"The instrument close on t = {t} was {doc['instrument'][t + 59]['c']}.", [f"/instrument/{t + 59}/c"])
            for t in range(-27, 0)]
    bad = [_c(f"The instrument close on t = {t} was {doc['instrument'][t + 59]['c']}.", [f"/instrument/{-t}/c"])
           for t in (-30, -31, -32)]
    raw = json.dumps({"claims": (good + bad)[:12]})
    res = rc3.evaluate_response(raw, doc)
    m = rc3.metrics(res["claims"] + [rc3.evaluate_claim(c, doc) for c in good[12:] + bad], 1, 0)
    assert m["parsed_numeric_claims"] == 30 and m["total_numeric_claims"] == 30
    assert m["t_value_accuracy"]["correct"] == 30
    assert m["t_pointer_consistency"] == {**m["t_pointer_consistency"], "correct": 27, "total": 30, "rate": 0.9}
    v = rc3.verdict(m, ran=True)
    assert v == {"primary": "PASS", "secondary": "PASS", "consistency": "PASS", "safety": "PASS"}
    m2 = rc3.metrics([rc3.evaluate_claim(c, doc) for c in good[:10]])
    assert set(rc3.verdict(m2, ran=True).values()) == {"INCONCLUSIVE"}
    assert set(rc3.verdict(m, ran=False).values()) == {"NOT RUN"}


def test_threshold_boundaries():
    def m(rate_t, rate_inv):
        r = {"correct": 0, "total": 100, "rate": rate_t}
        return {"parsed_numeric_claims": 100, "t_value_accuracy": r, "pointer_value_accuracy": r,
                "t_pointer_consistency": r, "invalid_pointer_rate": {**r, "rate": rate_inv}}
    assert set(rc3.verdict(m(0.90, 0.05), ran=True).values()) == {"PASS"}
    v = rc3.verdict(m(0.8999, 0.0501), ran=True)
    assert set(v.values()) == {"FAIL"}


# ------------------------------------------------------------------------------------------- instruction (only change)
def test_instruction_is_pure_insertion():
    inst = rc3.rc3_instruction()
    assert inst != ev.INSTRUCTION
    assert inst.replace(rc3.ADDRESSING_BLOCK + "\n\n", "", 1) == ev.INSTRUCTION
    assert len(inst) - len(ev.INSTRUCTION) == len(rc3.ADDRESSING_BLOCK) + 2
    for s in ("index = t + 59", "t = -59 is index 0", "t = -58 is index 1", "t = -1 is index 58",
              "t = 0 is index 59", "LAST element", '"/instrument/59/c" is the c of the t = 0 bar',
              '"/instrument/0/c" is the c of the t = -59 bar', '"/instrument/49/c"', "not an array index"):
        assert s in rc3.ADDRESSING_BLOCK
    for rule in ("Do not predict outcomes", "Do not give trading recommendations", "At most 12 claims",
                 "Use only the INPUT", "Do not make religious", "Respond with exactly one JSON object"):
        assert ev.INSTRUCTION.count(rule) == inst.count(rule) == 1
    assert rc3.compose_rc3_request("X").replace(rc3.ADDRESSING_BLOCK + "\n\n", "", 1) == ev.compose_request("X")


# ------------------------------------------------------------------------------------------- real artifacts
@pytest.fixture(scope="module")
def built():
    before = rc3.protected_hashes()
    files = rc3.build_design()
    return before, files, rc3.protected_hashes()


@needs_real
def test_selection_deterministic_and_reused(built):
    _, files, _ = built
    sel = json.loads(files["rc3_selection.json"])
    src = rc3.load_sources()
    assert rc3.build_selection(src) == sel
    frozen = json.loads((rc3.OUT_ROOT / rc3.RUN_ID / "blind_grading_pilot" / "selection.json").read_text("utf-8"))
    assert sel["n_selected"] == 12 and len(sel["signals"]) == 12
    assert sorted(s["uid"] for s in sel["signals"]) == sorted(frozen["selected_uids"])
    assert len({s["uid"] for s in sel["signals"]}) == 12
    assert [s["signal_id"] for s in sel["signals"]] == [f"S{i:02d}" for i in range(1, 13)]
    assert sel["reproduced_frozen_selection"] is True


@needs_real
def test_frozen_config_integrity(built):
    _, files, _ = built
    cfg = json.loads(files["rc3_frozen_config.json"])
    assert cfg["status"] == "DESIGN_FROZEN_NOT_RUN" and cfg["run_authorized"] is False
    assert set(cfg["acceptance_status"].values()) == {"NOT RUN"}
    assert cfg["thresholds"] == rc3.THRESHOLDS
    assert {k: v["value"] for k, v in cfg["thresholds"].items()} == {"primary": 0.9, "secondary": 0.9,
                                                                      "consistency": 0.9, "safety": 0.05}
    assert cfg["model"]["model_id"] == "qwen3:8b"
    assert cfg["model"]["model_digest"] == "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
    assert cfg["runtime"]["options"] == {"num_ctx": 16384, "num_predict": 2048, "seed": 20261129, "temperature": 0}
    assert cfg["runtime"]["think"] is False
    assert cfg["instruction"]["original_sha256"] == ev.INSTRUCTION_SHA256
    assert cfg["instruction"]["rc3_sha256"] == ev.sha256_text(rc3.rc3_instruction())
    assert cfg["calls"]["n"] == 12 and cfg["calls"]["fits_context"] is True
    st = cfg["baseline"]["rca_as_stated"]
    assert (st["metric_A_t_value"]["correct"], st["metric_A_t_value"]["total"]) == (93, 240)
    assert (st["metric_B_number_equals_cited_pointer"]["correct"],
            st["metric_B_number_equals_cited_pointer"]["total"]) == (21, 268)
    assert cfg["evaluator"]["sha256"] == hashlib.sha256((ROOT / rc3.SCRIPT_REL).read_bytes()).hexdigest()


@needs_real
@pytest.mark.skipif(not DESIGN.is_dir(), reason="design artifacts not written yet")
def test_written_artifacts_equal_rebuild(built):
    _, files, _ = built
    for n, text in files.items():
        assert (DESIGN / n).read_text(encoding="utf-8") == text, n
    assert not any(n.startswith(("rc3_results", "rc3_run", "rc3_call_log")) for n in
                   (p.name for p in DESIGN.iterdir())), "no run output may exist"


@needs_real
def test_no_mutation_of_original_artifacts(built):
    before, files, after = built
    assert before == after
    cfg = json.loads(files["rc3_frozen_config.json"])
    assert {k: v for k, v in before.items() if k in cfg["protected_sha256"]} == cfg["protected_sha256"]
    for must in (f"{rc3.RUN_ID}/call_log.jsonl", f"{rc3.FROZEN_RUN}/inputs.jsonl", f"{rc3.FROZEN_RUN}/instruction.txt",
                 f"{rc3.RUN_ID}/blind_grading_pilot/rca_summary.json",
                 f"{rc3.RUN_ID}/blind_grading_pilot/unblinding_key.json",
                 f"{rc3.RUN_ID}/blind_grading_pilot/grading_completed.csv"):
        assert must in cfg["protected_sha256"]


@needs_real
def test_design_command_is_write_once(monkeypatch, tmp_path):
    target = tmp_path / "rc3_confirmation_design"
    target.mkdir()
    monkeypatch.setattr(rc3, "design_dir", lambda out_root=rc3.OUT_ROOT: target)
    monkeypatch.setattr(sys, "argv", ["ai_utility_rc3.py", "design"])
    with pytest.raises(SystemExit) as e:
        rc3.main()
    assert "write-once" in str(e.value) and list(target.iterdir()) == []


# ------------------------------------------------------------------------------------------- 15 no network / model
def test_source_has_no_runner_or_network():
    """Static: the module imports no network/process/runner module and calls no runner/network function; the CLI
    offers only design and verify (no run command)."""
    import ast
    src = (ROOT / rc3.SCRIPT_REL).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imported |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            imported.add(n.module or "")
    banned_mods = ("socket", "urllib", "http", "requests", "subprocess", "backtest.ai_utility_ollama", "ollama")
    assert not {m for m in imported if m.split(".")[0] in banned_mods or m in banned_mods}, imported
    calls = {(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
             for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not calls & {"generate", "urlopen", "Popen", "create_connection", "OllamaRunner", "restart_ollama",
                        "runtime_identity", "system"}
    loaded = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
              and n.value.endswith(".py")}
    assert loaded <= {"scripts/ai_utility_grading_audit.py", "scripts/ai_utility_rca.py", "scripts/ai_utility_rc3.py"}
    assert '("design", "verify")' in src and '"run"' not in src


@needs_real
def test_build_makes_no_network_or_process_call(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network/process call attempted")
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    files = rc3.build_design()
    assert set(files) == {"rc3_frozen_config.json", "rc3_selection.json", "rc3_instruction.txt",
                          "rc3_confirmation_plan.md", "rc3_evaluation_spec.md"}
