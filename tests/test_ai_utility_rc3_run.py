"""Offline tests for scripts/ai_utility_rc3_run.py (fake runner, temp dirs; never contacts Ollama)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurc3_run_t", ROOT / "scripts" / "ai_utility_rc3_run.py")
run = importlib.util.module_from_spec(_spec)
sys.modules["aurc3_run_t"] = run
_spec.loader.exec_module(run)
rc3, am = run.rc3, run.am

HAVE = (rc3.design_dir() / "rc3_frozen_config.json").is_file() and (am.amendment_dir() / am.OUTPUTS[0]).is_file()
needs_real = pytest.mark.skipif(not HAVE, reason="frozen RC3 design/amendment not present")

DIGEST = "d" * 64
OPTS = {"temperature": 0, "seed": 20261129, "num_ctx": 16384, "num_predict": 2048}


def _window():
    bars = [{"c": 100.5 + i, "h": 101.0 + i, "l": 99.0 + i, "o": 100.0 + i, "t": i - 59, "v": 50.0 + i}
            for i in range(60)]
    return {"benchmark": [dict(b) for b in bars], "instrument": bars}


def _plan(n=12):
    return [{"signal_id": f"S{i:02d}", "uid": f"U{i}", "request": f"req{i}",
             "request_sha256": run.ev.sha256_text(f"req{i}"), "c_input_sha256": "x", "doc": _window()}
            for i in range(1, n + 1)]


def _ident(plan):
    return {"model_id": "qwen3:8b", "model_digest": DIGEST, "options": OPTS, "think": False,
            "output_json_schema_sha256": "s" * 64, "n_calls": len(plan), "call_order": [p["signal_id"] for p in plan],
            "rc3_request_sha256": [p["request_sha256"] for p in plan], "retries": 0, "repairs": 0, "re_prompts": 0}


def _good_raw(k=3):
    doc = _window()
    return json.dumps({"claims": [
        {"claim": f"The instrument close on t = {t} was {doc['instrument'][t + 59]['c']}.",
         "evidence_refs": [f"/instrument/{t + 59}/c"], "claim_type": "OBSERVATION", "uncertainty": "LOW"}
        for t in range(-k, 0)]})


class FakeRunner:
    model_id = "qwen3:8b"

    def __init__(self, fail_on=(), raw=None):
        self.options = dict(OPTS)
        self.settings = {"think": False, "stream": False, "format": "json_schema",
                         "output_json_schema_sha256": "s" * 64, "options": dict(OPTS)}
        self.calls, self.fail_on, self.raw, self.last_meta = [], set(fail_on), raw or _good_raw(), {}

    def generate(self, request):
        self.calls.append(request)
        self.last_meta = {"model": "qwen3:8b", "done_reason": "stop"}
        if len(self.calls) in self.fail_on:
            raise TimeoutError("simulated")
        return self.raw


def _exec(tmp_path, runner, plan=None, digest=DIGEST):
    plan = plan or _plan()
    out = tmp_path / "run"
    out.mkdir()
    rows = run.execute(out, plan, runner, _ident(plan), tags_fn=lambda: [{"name": "qwen3:8b", "digest": digest}],
                       ps_fn=lambda: [])
    return out, plan, rows


# ------------------------------------------------------------------------------------------- execution
def test_exactly_one_call_per_signal_in_order(tmp_path):
    r = FakeRunner()
    out, plan, rows = _exec(tmp_path, r)
    assert r.calls == [p["request"] for p in plan]
    assert [x["signal_id"] for x in rows] == [p["signal_id"] for p in plan]
    logged = [json.loads(x) for x in (out / "rc3_call_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert logged == rows
    for x in rows:
        assert x["retries"] == x["repairs"] == x["re_prompts"] == 0
        assert (out / run.RAW_DIR / f"{x['signal_id']}.txt").read_text(encoding="utf-8") == x["raw"]
        for k in ("signal_id", "request_sha256", "model", "model_digest_before_call", "settings", "call_index",
                  "request_utc", "response_utc", "raw_sha256", "raw", "completion_status", "error_class"):
            assert k in x


def test_failed_call_is_recorded_not_retried(tmp_path):
    r = FakeRunner(fail_on={3})
    _, plan, rows = _exec(tmp_path, r)
    assert len(r.calls) == 12
    bad = rows[2]
    assert bad["completion_status"] == "ERROR" and bad["error_class"] == "TimeoutError" and bad["raw"] is None


def test_digest_mismatch_skips_call_and_voids(tmp_path):
    r = FakeRunner()
    _, plan, rows = _exec(tmp_path, r, digest="e" * 64)
    assert r.calls == [] and all(x["error_class"] == "DigestMismatch" for x in rows)
    oi = run.observed_identity(rows, "qwen3:8b")
    assert am.identity_drift(oi, _ident(plan)) == ["model_digest"]
    assert am.decide(None, ran=True, observed_identity=oi, frozen=_ident(plan))["decision"] == "VOID"


def test_call_log_detects_foreign_writer(tmp_path):
    log = run.CallLog(tmp_path / "rc3_call_log.jsonl")
    log.append({"a": 1})
    log.verify("ok")
    with (tmp_path / "rc3_call_log.jsonl").open("a", encoding="utf-8") as f:
        f.write("{}\n")
    with pytest.raises(RuntimeError, match="outside this runner"):
        log.verify("after")
    log.close()


def test_call_log_is_write_once(tmp_path):
    (tmp_path / "rc3_call_log.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run.CallLog(tmp_path / "rc3_call_log.jsonl")


def test_observed_identity_matches_when_clean(tmp_path):
    _, plan, rows = _exec(tmp_path, FakeRunner())
    assert am.identity_drift(run.observed_identity(rows, "qwen3:8b"), _ident(plan)) == []


# ------------------------------------------------------------------------------------------- evaluation
@needs_real
def test_evaluate_run_uses_frozen_identity_and_decision(tmp_path):
    cfg = json.loads((rc3.design_dir() / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    fi = am.frozen_identity(cfg)
    plan = [{**p, "signal_id": sid, "request_sha256": h} for p, sid, h in
            zip(_plan(), fi["call_order"], fi["rc3_request_sha256"])]
    rows = [{"signal_id": p["signal_id"], "uid": p["uid"], "raw": _good_raw(3), "error_class": None,
             "completion_status": "VALID", "model_digest_before_call": fi["model_digest"],
             "settings": {"options": fi["options"], "think": False,
                          "output_json_schema_sha256": fi["output_json_schema_sha256"]},
             "meta": {"model": "qwen3:8b"}, "request_sha256": p["request_sha256"], "retries": 0, "repairs": 0,
             "re_prompts": 0} for p in plan]
    e = run.evaluate_run(rows, {p["signal_id"]: p["doc"] for p in plan}, cfg, "qwen3:8b")
    assert e["decision"]["decision"] == "PASS" and e["aggregate"]["parsed_numeric_claims"] == 36
    rows[0]["settings"] = {**rows[0]["settings"], "options": {**fi["options"], "temperature": 0.5}}
    assert run.evaluate_run(rows, {p["signal_id"]: p["doc"] for p in plan}, cfg, "qwen3:8b")["decision"][
        "decision"] == "VOID"


@needs_real
def test_static_preflight_passes_on_frozen_artifacts():
    checks, plan, cfg, acfg = run.static_preflight()
    assert run.static_ok(checks) == []
    assert len(plan) == 12 and [p["signal_id"] for p in plan] == cfg["calls"]["order"]


def test_refuses_second_run(monkeypatch, tmp_path):
    root = tmp_path / "runs"
    (root / "rc3-run_x").mkdir(parents=True)
    monkeypatch.setattr(run, "runs_root", lambda: root)
    monkeypatch.setattr(sys, "argv", ["x", "run"])
    with pytest.raises(SystemExit, match="ONE run"):
        run.main()
