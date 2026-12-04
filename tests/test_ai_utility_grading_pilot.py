"""Tests for scripts/ai_utility_grading_pilot.py (blind human grading pilot; preparation only)."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import socket

import pytest

import backtest.ai_utility_pilot as pl

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("augp", ROOT / "scripts" / "ai_utility_grading_pilot.py")
gp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gp)
aupf = gp.aupf

PILOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
RUN = "ai-utility-pilot-v1_full_20261130T053448Z"
FROZEN = "ai-utility-pilot-v1_20261129T000000Z"
CSCO = "P2|CSCO|2023-07-28"
CRM = "P2|CRM|2024-11-19"
pytestmark = pytest.mark.skipif(not (PILOT / RUN / "call_log.jsonl").is_file(), reason="real run not present")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _all_files(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def src():
    frozen = PILOT / FROZEN
    inputs, input_objs, controls, manifest = gp.load_frozen(frozen)
    arm_inputs = [pl.ArmInput(d["uid"], d["arm"], json.loads(d["input"]), d["input"], d["input_sha256"])
                  for d in inputs]
    seq = aupf.build_sequence(arm_inputs, 3)
    rows, _ = aupf.read_call_log(PILOT / RUN / "call_log.jsonl")
    aupf.validate_persisted_calls(rows, seq)
    return rows, seq, input_objs, controls, manifest


@pytest.fixture(scope="module")
def built(src):
    before = _all_files(PILOT)
    rows, seq, input_objs, controls, manifest = src
    real_connect = socket.socket.connect

    def _no_net(*a, **k):
        raise AssertionError("network used")
    socket.socket.connect = _no_net
    try:
        files = gp.build_pilot(rows, seq, input_objs, controls, manifest, run_id=RUN, source_hashes={"x": "y"})
        again = gp.build_pilot(rows, seq, input_objs, controls, manifest, run_id=RUN, source_hashes={"x": "y"})
    finally:
        socket.socket.connect = real_connect
    return files, again, before


def _template(files):
    return list(csv.DictReader(io.StringIO(files["grading_template.csv"])))


def _key(files):
    return json.loads(files["unblinding_key.json"])["entries"]


def test_eligibility_excludes_partial_and_invalid_blocks(src):
    rows, seq, *_ = src
    eligible, excluded = gp.eligible_uids(rows, seq)
    assert len(eligible) == 84
    assert CSCO not in eligible and CRM not in eligible
    assert excluded[CSCO].startswith("partial block")
    assert "1017/P1/RUNNER_ERROR" in excluded[CRM]
    for u in eligible:
        calls = [r for r in rows if r["uid"] == u]
        assert len(calls) == 12 and all(r["valid"] is True for r in calls)
        assert {(r["arm"], r["repeat"]) for r in calls} == {(a, k) for a in gp.ARMS for k in (1, 2, 3)}


def test_exactly_12_selected_from_eligible_and_reproducible(src, built):
    rows, seq, input_objs, controls, manifest = src
    files, again, _ = built
    sel = json.loads(files["selection.json"])
    eligible, _ = gp.eligible_uids(rows, seq)
    assert sel["n_selected"] == 12 and len(set(sel["selected_uids"])) == 12
    assert set(sel["selected_uids"]) <= set(eligible)
    assert CSCO not in sel["selected_uids"] and CRM not in sel["selected_uids"]
    period = {s["uid"]: s["period"] for s in manifest}
    chosen, alloc = gp.select_signals(eligible, period)
    assert chosen == gp.select_signals(list(reversed(eligible)), period)[0]     # input order does not matter
    assert sorted(chosen) == sel["selected_uids"]
    assert sum(a["selected"] for a in alloc.values()) == 12


def test_selection_ignores_model_outputs(src):
    rows, seq, _, _, manifest = src
    eligible, _ = gp.eligible_uids(rows, seq)
    altered = [dict(r, raw=r["raw"][::-1] if r["raw"] else r["raw"]) for r in rows]
    assert gp.eligible_uids(altered, seq)[0] == eligible       # eligibility uses coverage/validity flags only
    period = {s["uid"]: s["period"] for s in manifest}
    assert gp.select_signals(eligible, period) == gp.select_signals(eligible, period)


def test_four_blinded_responses_per_signal_no_duplicates(built):
    files, _, _ = built
    t = _template(files)
    assert len(t) == 48
    assert len({(r["signal_id"], r["response_id"]) for r in t}) == 48
    by = {}
    for r in t:
        by.setdefault(r["signal_id"], []).append(r["response_id"])
    assert sorted(by) == [f"S{i:02d}" for i in range(1, 13)]
    assert all(v == ["R1", "R2", "R3", "R4"] for v in by.values())
    assert all(r["response_text"].strip() for r in t)
    assert all(r[c] == "" for r in t for c in (*gp.CRITERIA, "confidence", "grader_notes"))   # not graded


def test_no_arm_or_model_leakage_in_grader_files(built):
    files, _, _ = built
    assert tuple(_template(files)[0].keys()) == gp.TEMPLATE_COLUMNS
    bad = re.compile(r"\b(arm|arms|placebo|qwen\w*|ollama|model[_ ]?id|control D|repeat)\b", re.I)
    for name in ("grading_template.csv", "grading_packet.md"):
        assert not bad.search(files[name]), name
    for k in _key(files):
        assert k["uid"] not in files["grading_packet.md"] and k["uid"] not in files["grading_template.csv"]
        assert k["raw_sha256"] not in files["grading_template.csv"]


def test_unblinding_key_is_correct_and_separate(src, built):
    rows, *_ = src
    files, _, _ = built
    key = _key(files)
    assert len(key) == 48 and "arm" not in files["grading_template.csv"].splitlines()[0]
    by_idx = {r["call_index"]: r for r in rows}
    t = {(r["signal_id"], r["response_id"]): r["response_text"] for r in _template(files)}
    for sid in {k["signal_id"] for k in key}:
        ks = [k for k in key if k["signal_id"] == sid]
        assert sorted(k["arm"] for k in ks) == list(gp.ARMS)
        assert len({k["repeat"] for k in ks}) == 1 and len({k["uid"] for k in ks}) == 1
    for k in key:
        r = by_idx[k["call_index"]]
        assert (r["uid"], r["arm"], r["repeat"], r["raw_sha256"]) == (k["uid"], k["arm"], k["repeat"], k["raw_sha256"])
        assert r["valid"] is True and r["error_class"] is None and k["call_index"] != 1017
        first_claim = json.loads(r["raw"])["claims"][0]["claim"]
        assert first_claim in t[(k["signal_id"], k["response_id"])]


def test_output_is_deterministic(built):
    files, again, _ = built
    assert files == again
    assert set(files) == set(gp.FILES)


def test_no_mutation_of_source_files(built):
    _, _, before = built
    assert _all_files(PILOT) == before


def test_cli_is_write_once(tmp_path, monkeypatch):
    out = tmp_path / "exists"
    out.mkdir()
    monkeypatch.setattr("sys.argv", ["x", "--frozen-run", FROZEN, "--run-id", RUN, "--out", str(out)])
    with pytest.raises(SystemExit, match="write-once"):
        gp.main()
    assert list(out.iterdir()) == []
