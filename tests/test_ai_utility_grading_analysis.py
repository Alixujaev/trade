"""Tests for scripts/ai_utility_grading_analysis.py (unblinding + paired analysis of the grading pilot)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import socket

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("augan", ROOT / "scripts" / "ai_utility_grading_analysis.py")
an = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(an)
ga, gp = an.ga, an.gp

PILOT_ROOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
RUN = "ai-utility-pilot-v1_full_20261130T053448Z"
FROZEN = "ai-utility-pilot-v1_20261129T000000Z"
RUN_DIR, FROZEN_DIR = PILOT_ROOT / RUN, PILOT_ROOT / FROZEN
REAL = RUN_DIR / gp.PILOT_DIR


# ------------------------------------------------------------------------------------------- statistics (synthetic)
def test_sign_flip_exact_small_cases():
    assert an.sign_flip_p([1.0, 1.0, 1.0]) == pytest.approx(2 / 8)        # only all-+ and all-- are as extreme
    assert an.sign_flip_p([0.0, 0.0]) == 1.0
    assert an.sign_flip_p([2.0, -2.0]) == 1.0


def test_holm_adjustment():
    adj = an.holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert adj == {"a": pytest.approx(0.03), "c": pytest.approx(0.06), "b": pytest.approx(0.06)}


def test_bootstrap_deterministic_and_degenerate():
    d = [1.0, 2.0, 0.0, -1.0, 3.0]
    assert an.bootstrap_ci(d, b=500) == an.bootstrap_ci(d, b=500)
    assert an.bootstrap_ci([2.0] * 6, b=200) == (2.0, 2.0)


def _synthetic():
    recs = []
    for i in range(1, 13):
        for j, (arm, tot) in enumerate(zip(an.ARMS, (4, 3, 2, 1)), 1):
            sc = {"factual_correctness": 1, "evidence_grounding": 1, "trading_usefulness": tot // 4,
                  "non_redundancy": tot - 2 - tot // 4 if tot >= 2 else 0}
            sc["evidence_grounding"] = tot - sc["factual_correctness"] - sc["trading_usefulness"] - sc["non_redundancy"]
            recs.append({"signal_id": f"S{i:02d}", "response_id": f"R{j}", "arm": arm, **sc,
                         "total": sum(sc.values()), "confidence": "high"})
    return recs


def test_aggregation_and_paired_differences_synthetic():
    res = an.analyse(_synthetic())
    assert res["arm"]["A"]["total"]["mean"] == 4 and res["arm"]["P"]["total"]["mean"] == 1
    ab = res["primary"]["A vs B"]
    assert ab["diffs"] == [1] * 12 and (ab["wins"], ab["ties"], ab["losses"]) == (12, 0, 0)
    assert ab["mean_diff"] == 1 and ab["median_diff"] == 1 and ab["ci95"] == [1.0, 1.0]
    assert ab["p_perm"] == pytest.approx(2 / 4096)
    assert set(res["primary"]) == {"A vs B", "A vs C", "A vs P", "B vs C", "B vs P", "C vs P"}
    assert len(res["secondary"]) == 24


# ------------------------------------------------------------------------------------------- real artifacts
real = pytest.mark.skipif(not (REAL / "grading_completed.csv").is_file()
                          or not (REAL / an.AUDIT_REPORT).is_file(), reason="completed grading not present")


def _hashes(d: Path) -> dict:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*"))
            if p.is_file()}


@pytest.fixture(scope="module")
def real_run():
    before = {"pilot": _hashes(REAL), "frozen": _hashes(FROZEN_DIR),
              "log": hashlib.sha256((RUN_DIR / "call_log.jsonl").read_bytes()).hexdigest()}
    real_connect = socket.socket.connect

    def _no_net(*a, **k):
        raise AssertionError("network used")
    socket.socket.connect = _no_net
    try:
        args = (REAL, FROZEN_DIR, RUN_DIR, REAL / "grading_completed.csv", REAL / an.AUDIT_REPORT)
        a, b = an.run(*args), an.run(*args)
    finally:
        socket.socket.connect = real_connect
    return a, b, before


@real
def test_real_mapping_is_complete_and_valid(real_run):
    files, _, _ = real_run
    recs = json.loads(files["unblinded_mapping.json"])["records"]
    assert len(recs) == 48 and len({(r["signal_id"], r["response_id"]) for r in recs}) == 48
    assert sorted({r["signal_id"] for r in recs}) == [f"S{i:02d}" for i in range(1, 13)]
    for s in {r["signal_id"] for r in recs}:
        rs = [r for r in recs if r["signal_id"] == s]
        assert sorted(r["arm"] for r in rs) == list(an.ARMS)
        assert sorted(r["response_id"] for r in rs) == ["R1", "R2", "R3", "R4"]
        assert len({r["repeat"] for r in rs}) == 1
    assert all(r["call_index"] != 1017 and "CSCO|2023-07-28" not in r["uid"] for r in recs)


@real
def test_real_aggregation_matches_records(real_run):
    files, _, _ = real_run
    recs = json.loads(files["unblinded_mapping.json"])["records"]
    res = an.analyse(recs)
    for a in an.ARMS:
        rs = [r for r in recs if r["arm"] == a]
        assert len(rs) == 12
        assert res["arm"][a]["total"]["mean"] == pytest.approx(sum(r["total"] for r in rs) / 12)
        assert all(r["total"] == sum(r[c] for c in an.CRITERIA) for r in rs)
    for k, v in res["primary"].items():
        x, y = k.split(" vs ")
        assert v["mean_diff"] == pytest.approx(res["arm"][x]["total"]["mean"] - res["arm"][y]["total"]["mean"])
        assert v["wins"] + v["ties"] + v["losses"] == 12


@real
def test_real_scores_equal_completed_file(real_run):
    files, _, _ = real_run
    _, rows, _ = ga.parse_csv((REAL / "grading_completed.csv").read_bytes())
    recs = {(r["signal_id"], r["response_id"]): r for r in json.loads(files["unblinded_mapping.json"])["records"]}
    for r in rows:
        assert all(recs[(r["signal_id"], r["response_id"])][c] == int(r[c]) for c in an.CRITERIA)


@real
def test_real_output_deterministic_and_sources_unchanged(real_run):
    a, b, before = real_run
    assert a == b and set(a) == set(an.OUTPUTS)
    assert before == {"pilot": _hashes(REAL), "frozen": _hashes(FROZEN_DIR),
                      "log": hashlib.sha256((RUN_DIR / "call_log.jsonl").read_bytes()).hexdigest()}


@real
def test_gate_refuses_changed_completed_file(tmp_path):
    d = tmp_path / "p"
    shutil.copytree(REAL, d, ignore=shutil.ignore_patterns(*an.OUTPUTS))
    p = d / "grading_completed.csv"
    p.write_bytes(p.read_bytes().replace(b",high,", b",low,", 1))
    with pytest.raises(SystemExit, match="differs from the one the audit checked"):
        an.gate(d, p, d / an.AUDIT_REPORT)


@real
def test_gate_refuses_blocking_audit(tmp_path):
    d = tmp_path / "p"
    shutil.copytree(REAL, d, ignore=shutil.ignore_patterns(*an.OUTPUTS))
    with pytest.raises(SystemExit, match="does not allow unblinding"):
        an.gate(d, d / "grading_completed.csv", d / ga.REPORT_NAME)   # the earlier (ungraded) audit: BLOCK


@real
def test_unblind_rejects_inconsistent_key(real_run):
    files, _, _ = real_run
    key = json.loads((REAL / "unblinding_key.json").read_text(encoding="utf-8"))["entries"]
    _, rows, _ = ga.parse_csv((REAL / "grading_completed.csv").read_bytes())
    bad = [dict(e) for e in key]
    bad[0]["arm"], bad[1]["arm"] = bad[1]["arm"], bad[0]["arm"]
    call_rows, *_ = ga.load_sources(FROZEN_DIR, RUN_DIR)
    with pytest.raises(ValueError):
        an.unblind(rows, bad, call_rows)


def test_decision_and_robustness_synthetic():
    res = an.analyse(_synthetic())
    assert res["decision"]["decision"] == "UTILITY_SIGNAL_FOUND"
    rb = an.robustness(res)
    assert rb["A"]["grades_to_flip"] == 1 and rb["A"]["zero_variance"] is True
    assert rb["B"]["grades_to_flip"] is None
