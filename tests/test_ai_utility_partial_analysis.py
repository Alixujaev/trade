"""Tests for scripts/ai_utility_partial_analysis.py (read-only analysis of an early-stopped pilot run)."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

import backtest.ai_utility_eval as ev
import backtest.ai_utility_pilot as pl

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aupa", ROOT / "scripts" / "ai_utility_partial_analysis.py")
pa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pa)
aupf = pa.aupf

PILOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
REAL_RUN = "ai-utility-pilot-v1_full_20261130T053448Z"
FROZEN_RUN = "ai-utility-pilot-v1_20261129T000000Z"


# ------------------------------------------------------------------------------------------- synthetic fixtures
def _inputs(uids):
    out = []
    for u in uids:
        for arm in pl.MODEL_ARMS:
            obj = {"x": [1, 2, 3], "who": f"{u}{arm}"}
            text = json.dumps(obj, sort_keys=True)
            out.append(pl.ArmInput(u, arm, obj, text, hashlib.sha256(text.encode()).hexdigest()))
    return out


def _raw(uid, arm, rep):
    claims = [{"claim": f"claim {k} about {arm}", "evidence_refs": ["/x/0"], "claim_type": "OBSERVATION",
               "uncertainty": "LOW"} for k in range(2 + (rep == 3))]
    return json.dumps({"claims": claims})


def _rows(seq, upto, error_at=()):
    rows = []
    for s in seq[:upto]:
        r = {k: s[k] for k in aupf.SEQ_FIELDS}
        if s["call_index"] in error_at:
            r.update(raw=None, raw_sha256=None, valid=False, failure="RUNNER_ERROR", n_claims=0,
                     error_class="ConnectionResetError")
        else:
            raw = _raw(s["uid"], s["arm"], s["repeat"])
            v = ev.validate_output(raw)
            r.update(raw=raw, raw_sha256=ev.sha256_text(raw), valid=v.ok, failure=v.failure,
                     n_claims=len(v.claims), error_class=None)
        r.update(started_utc="t", ended_utc="t", wall_s=1.0, model_digest_before_call=aupf.EXPECTED_DIGEST,
                 meta={}, retries=0, repairs=0)
        rows.append(r)
    return rows


@pytest.fixture
def synth():
    uids = ["P1|AAA|2024-01-02", "P1|BBB|2024-01-03", "P1|CCC|2024-01-04", "P1|DDD|2024-01-05"]
    inputs = _inputs(uids)
    seq = aupf.build_sequence(inputs, 3)
    rows = _rows(seq, 2 * 12 + 9, error_at={12 + 9})     # 2 complete blocks, 3rd block A/B/C only; P1 error in block 2
    aupf.validate_persisted_calls(rows, seq)              # the same strict gate the real analysis uses
    objs = {(i.uid, i.arm): i.obj for i in inputs}
    pairs = {uids[0]: uids[1], uids[1]: uids[2], uids[2]: uids[3], uids[3]: uids[0]}
    return uids, seq, rows, objs, pairs


# ------------------------------------------------------------------------------------------- populations
def test_coverage_identifies_complete_and_partial_blocks(synth):
    uids, seq, rows, _, _ = synth
    cov = pa.block_coverage(rows, seq)
    assert cov["complete_uids"] == uids[:2]
    assert cov["partial_uids"] == {uids[2]: {"present": ["A1", "A2", "A3", "B1", "B2", "B3", "C1", "C2", "C3"],
                                             "missing": ["P1", "P2", "P3"]}}
    assert cov["unstarted_uids"] == 1


def test_primary_excludes_incomplete_blocks_and_secondary_has_no_p(synth):
    uids, seq, rows, objs, pairs = synth
    a = pa.analyse(rows, seq, objs, pairs)
    prim_uids = {r.uid for r in pa.split_populations([pa.record_from_row(r) for r in rows],
                                                     pa.block_coverage(rows, seq))[0]}
    assert prim_uids == set(uids[:2])
    assert a["primary"]["uids"] == 2 and a["primary"]["calls"] == 24
    assert a["secondary"]["uids"] == 1 and a["secondary"]["calls"] == 9
    assert set(a["secondary"]["coverage"]) == {"A", "B", "C"}
    assert a["secondary"]["placebo"].startswith("NOT_AVAILABLE")
    # every primary per-arm metric counts only complete blocks: 2 uids x 3 repeats
    for arm in pl.MODEL_ARMS:
        assert a["primary"]["reproducibility_frozen_metric"][arm]["runs"] == 6
        assert a["primary"]["reproducibility_frozen_metric"][arm]["units"] == 2


def test_secondary_cannot_leak_into_primary_metrics(synth):
    uids, seq, rows, objs, pairs = synth
    base = pa.analyse(rows, seq, objs, pairs)["primary"]
    # change every secondary output: primary results must be byte-identical
    mutated = copy.deepcopy(rows)
    for r in mutated:
        if r["uid"] == uids[2]:
            r["raw"] = json.dumps({"claims": []})
            r["raw_sha256"], r["n_claims"] = ev.sha256_text(r["raw"]), 0
    assert json.dumps(pa.analyse(mutated, seq, objs, pairs)["primary"], sort_keys=True) == \
        json.dumps(base, sort_keys=True)


def test_split_refuses_records_outside_both_populations(synth):
    _, seq, rows, _, _ = synth
    recs = [pa.record_from_row(r) for r in rows]
    cov = pa.block_coverage(rows, seq)
    cov["partial_uids"] = {}
    with pytest.raises(pa.AnalysisRefused):
        pa.split_populations(recs, cov)


def test_runner_error_is_never_a_valid_result(synth):
    _, seq, rows, objs, pairs = synth
    a = pa.analyse(rows, seq, objs, pairs)
    assert a["valid_calls"] == 32 and a["invalid_calls"] == 1
    assert a["runner_errors"] == [{"call_index": 21, "uid": "P1|BBB|2024-01-03", "arm": "P", "repeat": 1,
                                   "error_class": "ConnectionResetError", "failure": "RUNNER_ERROR"}]
    p = a["primary"]
    assert p["coverage"]["P"]["1"] == {"persisted": 2, "valid": 1, "runner_error": 1, "invalid_output": 0}
    assert p["distribution"]["P"]["valid_output"]["numerator"] == 5
    assert p["reproducibility_frozen_metric"]["P"]["runner_failure"]["numerator"] == 1
    assert p["reproducibility_frozen_metric"]["P"]["invalid_output"]["numerator"] == 0
    # pairs touching the error call are excluded, not scored
    pr = p["repeat_stability"]["P"]["r1_vs_r2"]
    assert (pr["valid_pairs"], pr["excluded_pairs_non_valid"]) == (1, 1)


def test_repeat_stability_values(synth):
    _, seq, rows, objs, pairs = synth
    rs = pa.analyse(rows, seq, objs, pairs)["primary"]["repeat_stability"]["A"]
    assert rs["r1_vs_r2"]["jaccard"]["mean"] == 1.0
    assert rs["r1_vs_r2"]["identical_raw_output"]["rate"] == 1.0
    assert rs["r2_vs_r3"]["jaccard"]["mean"] == pytest.approx(2 / 3)
    assert rs["r1_vs_r3"]["identical_raw_output"]["rate"] == 0.0


def test_analysis_does_not_mutate_rows(synth):
    _, seq, rows, objs, pairs = synth
    before = copy.deepcopy(rows)
    pa.analyse(rows, seq, objs, pairs)
    assert rows == before


def test_bootstrap_is_deterministic_and_brackets_mean():
    per = {f"u{i}": [i / 10, i / 20] for i in range(20)}
    a, b = pa.cluster_bootstrap(per, b=500), pa.cluster_bootstrap(per, b=500)
    assert a == b
    assert a["ci95"][0] <= a["mean"] <= a["ci95"][1]
    assert pa.cluster_bootstrap({})["mean"] is None


def test_utility_vs_control_is_not_estimated(synth):
    _, seq, rows, objs, pairs = synth
    a = pa.analyse(rows, seq, objs, pairs)
    assert a["status"] == "PARTIAL_EARLY_STOPPED"
    assert a["primary"]["utility_vs_control_D"]["status"] == "NOT_EVALUABLE"
    assert a["primary"]["hallucination_frozen_metric"]["denominator"] == 0


# ------------------------------------------------------------------------------------------- real persisted run
real = pytest.mark.skipif(not (PILOT / REAL_RUN / "call_log.jsonl").is_file(), reason="real run not present")


@pytest.fixture(scope="module")
def real_state():
    run_dir, frozen = PILOT / REAL_RUN, PILOT / FROZEN_RUN
    log = run_dir / "call_log.jsonl"
    sha = hashlib.sha256(log.read_bytes()).hexdigest()
    lines = (frozen / "inputs.jsonl").read_text(encoding="utf-8").splitlines()
    inputs = [pl.ArmInput(d["uid"], d["arm"], json.loads(d["input"]), d["input"], d["input_sha256"])
              for d in map(json.loads, lines)]
    seq = aupf.build_sequence(inputs, 3)
    rows, _ = aupf.read_call_log(log)
    aupf.validate_persisted_calls(rows, seq)
    return log, sha, rows, seq


@real
def test_real_run_counts(real_state):
    _, _, rows, seq = real_state
    assert len(seq) == 1440
    assert len(rows) == 1029 and [r["call_index"] for r in rows] == list(range(1029))
    assert sum(r["valid"] is True for r in rows) == 1028
    err = [r for r in rows if r["error_class"] is not None]
    assert [(r["call_index"], r["arm"], r["repeat"], r["error_class"]) for r in err] == \
        [(1017, "P", 1, "ConnectionResetError")]


@real
def test_real_run_blocks(real_state):
    _, _, rows, seq = real_state
    cov = pa.block_coverage(rows, seq)
    assert len(cov["complete_uids"]) == 85
    assert list(cov["partial_uids"].values()) == [{"present": ["A1", "A2", "A3", "B1", "B2", "B3", "C1", "C2", "C3"],
                                                   "missing": ["P1", "P2", "P3"]}]
    assert cov["unstarted_uids"] == 120 - 86


@real
def test_real_run_is_not_mutated(real_state):
    log, sha, rows, seq = real_state
    pa.split_populations([pa.record_from_row(r) for r in rows], pa.block_coverage(rows, seq))
    assert hashlib.sha256(log.read_bytes()).hexdigest() == sha
