"""Offline tests for scripts/ai_utility_rc3_finalize.py (temp copies only; never contacts Ollama)."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurc3_fin_t", ROOT / "scripts" / "ai_utility_rc3_finalize.py")
fin = importlib.util.module_from_spec(_spec)
sys.modules["aurc3_fin_t"] = fin
_spec.loader.exec_module(fin)

RUN_ID = "rc3-run_20261204T065712Z"
REAL = fin.run.runs_root() / RUN_ID
HAVE = (REAL / "rc3_call_log.jsonl").is_file() and (fin.rc3.design_dir() / "rc3_frozen_config.json").is_file()
needs_real = pytest.mark.skipif(not HAVE, reason="interrupted RC3 run not present")


def _copy(tmp_path, monkeypatch):
    root = tmp_path / "runs"
    dst = root / RUN_ID
    dst.mkdir(parents=True)
    shutil.copy2(REAL / "rc3_call_log.jsonl", dst / "rc3_call_log.jsonl")
    shutil.copytree(REAL / fin.run.RAW_DIR, dst / fin.run.RAW_DIR)
    monkeypatch.setattr(fin.run, "runs_root", lambda: root)
    return dst


def test_no_model_or_network_code():
    tree = ast.parse((ROOT / fin.SCRIPT_REL).read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
        {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not names & {"OllamaRunner", "generate", "execute", "runner_locks", "_get", "loopback_probe", "urlopen"}
    assert not mods & {"urllib.request", "requests", "http.client", "socket", "backtest.ai_utility_ollama"}


@needs_real
def test_finalize_writes_void_reports_and_preserves_run_data(tmp_path, monkeypatch):
    out = _copy(tmp_path, monkeypatch)
    before = fin.run.file_hashes(out)
    fin.finalize(RUN_ID)
    after = fin.run.file_hashes(out)
    assert {k: after[k] for k in before} == before
    assert set(after) - set(before) == set(fin.NEW_FILES)
    assert (out / "rc3_integrity_report.json").is_file() and not (out / "rc3_run_manifest.json").exists()
    e = json.loads((out / "rc3_evaluation.json").read_text(encoding="utf-8"))
    d = e["decision"]
    assert d["decision"] == "VOID" and set(d["identity_drift"]) == {"n_calls", "call_order", "rc3_request_sha256"}
    a = e["aggregate"]
    assert (a["t_pointer_consistency"]["correct"], a["t_pointer_consistency"]["total"]) == (46, 46)
    assert (a["t_value_accuracy"]["correct"], a["t_value_accuracy"]["total"]) == (21, 46)
    rep = (out / "rc3_final_report.md").read_text(encoding="utf-8")
    for s in ("Decision: VOID", "Completed calls: 5/12", "S06 was interrupted without a persisted response",
              "S07–S12 were never sent", "cannot establish RC3 PASS or FAIL", "No AI utility conclusion is supported",
              "46/46", "21/46"):
        assert s in rep
    integ = json.loads((out / "rc3_integrity_report.json").read_text(encoding="utf-8"))
    assert integ["protected_unchanged"] and integ["design_dir_unchanged"] and integ["existing_run_data_unchanged"]
    assert integ["model_calls_made"] == 0 and integ["calls"]["completed"] == 5
    fin.verify(RUN_ID)


@needs_real
def test_finalize_is_write_once(tmp_path, monkeypatch):
    out = _copy(tmp_path, monkeypatch)
    (out / "rc3_evaluation.md").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="write-once"):
        fin.finalize(RUN_ID)
    assert (out / "rc3_evaluation.md").read_text(encoding="utf-8") == "x"
    assert not (out / "rc3_evaluation.json").exists()


@needs_real
def test_tampered_raw_response_refuses(tmp_path, monkeypatch):
    out = _copy(tmp_path, monkeypatch)
    f = out / fin.run.RAW_DIR / "S03.txt"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(SystemExit, match="run data check failed"):
        fin.finalize(RUN_ID)
    assert not any((out / n).exists() for n in fin.NEW_FILES)


@needs_real
def test_extra_raw_file_or_settings_drift_detected(tmp_path, monkeypatch):
    out = _copy(tmp_path, monkeypatch)
    _, plan, cfg, _ = fin.run.static_preflight()
    fi = fin.am.frozen_identity(cfg)
    rows = fin.load_rows(out)
    assert fin.check_run_data(out, rows, plan, fi)["ok"]
    (out / fin.run.RAW_DIR / "S06.txt").write_text("{}", encoding="utf-8")
    assert not fin.check_run_data(out, rows, plan, fi)["raw_files_exactly_logged"]
    (out / fin.run.RAW_DIR / "S06.txt").unlink()
    rows[1]["settings"] = {**rows[1]["settings"], "options": {**fi["options"], "temperature": 0.7}}
    assert not fin.check_run_data(out, rows, plan, fi)["ok"]
