"""tests/test_ai_utility_resume.py: `--resume` for scripts/ai_utility_pilot_full.py (interrupted 1,440-call run).

No model and no network: the inner runner is a local fake and the Ollama tag lookup is stubbed. Every file lives in
pytest's tmp_path; the real persisted run under data/oos_cache is only ever read (by static_checks, via the frozen
run it compares against), never written.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace
import os

import pytest

import backtest.ai_utility_eval as ev
import backtest.ai_utility_pilot as pl
from backtest.baseline_data import PINS
from execution.store import _canonical

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("ai_utility_pilot_full", ROOT / "scripts" / "ai_utility_pilot_full.py")
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)
aup = fs.aup

FROZEN_RUN = "ai-utility-pilot-v1_20261129T000000Z"
_HAVE_DATA = all((p.snapshot_dir / "manifest.json").exists() for p in PINS.values()) and \
    (ROOT / pl.BASELINE_RUN / "P1" / "NET" / "trades.csv").exists() and (aup.OUT_ROOT / FROZEN_RUN).is_dir()
needs_data = pytest.mark.skipif(not _HAVE_DATA, reason="pinned snapshots / frozen run not present locally")


class Interrupted(BaseException):
    """Stands in for the reboot: escapes run_inference exactly like a killed process (nothing recorded)."""


class FakeInner:
    """Deterministic per request (not per call), so a resumed and a clean run must produce identical outputs."""

    model_id = "fake-model"
    settings = {"temperature": 0, "seed": 1, "think": False, "stream": False}

    def __init__(self, stop_at: int | None = None, fail_on: int | None = None) -> None:
        self.calls, self.stop_at, self.fail_on, self.requests = 0, stop_at, fail_on, []
        self.last_meta: dict = {}

    def generate(self, request: str) -> str:
        if self.stop_at is not None and self.calls == self.stop_at:
            raise Interrupted()
        self.calls += 1
        self.requests.append(request)
        self.last_meta = {"fake": True}
        if self.fail_on is not None and self.calls == self.fail_on:
            raise TimeoutError("runtime timeout")
        doc = json.loads(request.split("\nINPUT:\n", 1)[1])
        k = sorted(doc)[0]
        return json.dumps({"claims": [{"claim": f"input has key {k}", "evidence_refs": ["/" + k],
                                       "claim_type": "OBSERVATION", "uncertainty": "LOW"}]})


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    def _blocked(*a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(fs, "_get", lambda path, timeout=5.0: {
        "models": [{"name": FakeInner.model_id, "digest": fs.EXPECTED_DIGEST}]})


def _inputs_small() -> list[pl.ArmInput]:
    objs = [("u1", "B", {"context": {"target_source": "fallback"}}), ("u1", "C", {"instrument": []}),
            ("u1", "P", {"benchmark": []}), ("u2", "C", {"instrument": []}), ("u2", "P", {"benchmark": []})]
    return [pl.ArmInput(u, a, o, _canonical(o).decode(), pl.sha256_hex(_canonical(o))) for u, a, o in objs]


def _run_small(log_dir: Path, inner: FakeInner):
    """run_inference through InstrumentedRunner, as run_pilot does; returns (records, seq) or (None, seq) if cut."""
    inputs = _inputs_small()
    seq = fs.build_sequence(inputs, 3)
    log_dir.mkdir(parents=True, exist_ok=True)
    w = fs.InstrumentedRunner(inner, seq, lambda: log_dir, log_dir / "progress.json")
    try:
        recs, raw, checks = aup.run_inference(inputs, w)
    except Interrupted:
        return None, seq
    finally:
        if w.f:
            w.f.close()
    return (recs, raw, checks), seq


def _strip_timing(rows: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if k not in ("started_utc", "ended_utc", "wall_s")} for r in rows]


@pytest.fixture
def small_log(tmp_path):
    """A 7-of-15 interrupted small run: (log_path, rows, seq)."""
    _, seq = _run_small(tmp_path / "run", FakeInner(stop_at=7))
    log = tmp_path / "run" / "call_log.jsonl"
    rows, _ = fs.read_call_log(log)
    return log, rows, seq


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _lines(log: Path) -> list[bytes]:
    return log.read_bytes().split(b"\n")[:-1]


# ------------------------------------------------------------------------------------------- 1 fresh run unchanged
def test_fresh_instrumented_runner_starts_at_zero_and_logs_every_call(tmp_path):
    out, seq = _run_small(tmp_path / "run", FakeInner())
    rows, _ = fs.read_call_log(tmp_path / "run" / "call_log.jsonl")
    assert [r["call_index"] for r in rows] == list(range(15)) and len(out[0]) == 15
    prog = json.loads((tmp_path / "run" / "progress.json").read_text(encoding="utf-8"))
    assert prog["calls_done"] == 15 and prog["eta_h"] == 0.0


def test_fresh_run_pilot_still_refuses_an_existing_directory(tmp_path):
    (tmp_path / "x").mkdir()
    with pytest.raises(FileExistsError):
        aup.run_pilot("x", out_root=tmp_path)


def test_input_artifact_put_writes_fresh_and_only_verifies_on_resume(tmp_path):
    p = tmp_path / "a.json"
    aup._put_input_artifact(p, "{}\n", verify_only=False)
    assert p.read_bytes() == b"{}\n"
    aup._put_input_artifact(p, "{}\n", verify_only=True)               # identical: accepted, not rewritten
    with pytest.raises(pl.PilotDataError, match="differs"):
        aup._put_input_artifact(p, "{ }\n", verify_only=True)
    assert p.read_bytes() == b"{}\n"
    with pytest.raises(pl.PilotDataError):
        aup._put_input_artifact(tmp_path / "missing.json", "{}\n", verify_only=True)


# ------------------------------------------------------------------------------------------- 2, 3, 4, 12 resume
def test_resume_starts_at_first_missing_index_replays_and_appends(tmp_path, small_log):
    log, rows, seq = small_log
    before = log.read_bytes()
    n = fs.validate_persisted_calls(rows, seq)
    assert n == 7
    state = {"n": n, "rows": rows, "log_bytes": len(before),
             "counts": {"ok": 7, "runner_error": 0, "valid": 7, "invalid": 0}}
    inner = FakeInner()
    w = fs.InstrumentedRunner(inner, seq, lambda: log.parent, log.parent / "resume_progress.json", start=n,
                              counts=state["counts"], expect_log_bytes=state["log_bytes"],
                              expect_log_sha256=_sha(log))
    replay = fs.ReplayRunner(rows, w)
    recs, _, _ = aup.run_inference(_inputs_small(), replay)
    w.f.close()
    # 2/3: the model sees exactly calls 7..14, starting with the canonical request of call 7
    assert inner.calls == 8 and replay.i == 7 and w.n == 15
    assert ev.sha256_text(inner.requests[0]) == seq[7]["request_sha256"]
    # 4/12: append-only, the persisted bytes are an untouched prefix
    after = log.read_bytes()
    assert after.startswith(before) and len(_lines(log)) == 15
    full, _ = fs.read_call_log(log)
    assert [r["call_index"] for r in full] == list(range(15)) and len(recs) == 15
    prog = json.loads((log.parent / "resume_progress.json").read_text(encoding="utf-8"))
    assert prog["calls_done"] == 15 and prog["valid"] == 15


def test_resumed_records_equal_an_uninterrupted_run_including_runner_errors(tmp_path):
    clean, seq = _run_small(tmp_path / "clean", FakeInner(fail_on=2))
    _run_small(tmp_path / "cut", FakeInner(fail_on=2, stop_at=7))
    log = tmp_path / "cut" / "call_log.jsonl"
    rows, nbytes = fs.read_call_log(log)
    n = fs.validate_persisted_calls(rows, seq)
    assert n == 7 and rows[1]["error_class"] == "TimeoutError"
    w = fs.InstrumentedRunner(FakeInner(), seq, lambda: log.parent, log.parent / "p2.json", start=n,
                              counts={"ok": 6, "runner_error": 1, "valid": 6, "invalid": 1}, expect_log_bytes=nbytes,
                              expect_log_sha256=_sha(log))
    recs, raw, checks = aup.run_inference(_inputs_small(), fs.ReplayRunner(rows, w))
    w.f.close()
    assert recs == clean[0] and raw == clean[1] and checks == clean[2]
    assert recs[1].failure == "RUNNER_ERROR"
    a, _ = fs.read_call_log(tmp_path / "clean" / "call_log.jsonl")
    b, _ = fs.read_call_log(log)
    assert _strip_timing(a) == _strip_timing(b)


def test_append_refused_if_log_changed_after_validation(small_log):
    log, rows, seq = small_log
    n = fs.validate_persisted_calls(rows, seq)
    w = fs.InstrumentedRunner(FakeInner(), seq, lambda: log.parent, log.parent / "p.json", start=n,
                              expect_log_bytes=log.stat().st_size + 1, expect_log_sha256=_sha(log))
    req = ev.compose_request(_inputs_small()[2].text)
    with pytest.raises(fs.AbortRun, match="changed outside this runner before call 7"):
        w.generate(req)


def test_replay_refuses_a_request_that_differs_from_the_persisted_call(small_log):
    _, rows, seq = small_log
    replay = fs.ReplayRunner(rows, fs.InstrumentedRunner(FakeInner(), seq, lambda: None, Path("unused"), start=7))
    with pytest.raises(fs.AbortRun, match="request differs"):
        replay.generate("not the canonical request")


# ------------------------------------------------------------------------------------------- append-state tracking
def _resume_runner(log: Path, inner, progress: str = "p.json"):
    """What run_calls does for --resume, on the small fixture: (InstrumentedRunner, ReplayRunner, n)."""
    seq = fs.build_sequence(_inputs_small(), 3)
    rows, nbytes = fs.read_call_log(log)
    n = fs.validate_persisted_calls(rows, seq)
    err = sum(r["error_class"] is not None for r in rows)
    w = fs.InstrumentedRunner(inner, seq, lambda: log.parent, log.parent / progress, start=n,
                              counts={"ok": n - err, "runner_error": err, "valid": n - err, "invalid": err},
                              expect_log_bytes=nbytes, expect_log_sha256=_sha(log))
    return w, fs.ReplayRunner(rows, w), n


class Hook(FakeInner):
    """FakeInner that runs `hook(call_no)` inside generate, i.e. while the model call is in flight."""

    def __init__(self, hook, **kw):
        super().__init__(**kw)
        self.hook = hook

    def generate(self, request: str) -> str:
        self.hook(self.calls + 1)
        return super().generate(request)


def test_own_appends_advance_expected_state_over_many_calls(small_log):
    """Each legitimate append moves the expected size/hash; calls 7..14 all proceed without a false abort."""
    log, _, _ = small_log
    w, replay, n = _resume_runner(log, FakeInner())
    seen = []
    orig = w._advance_log
    w._advance_log = lambda b: (orig(b), seen.append((w.expect_log_bytes, w.expect_log_sha256)))
    aup.run_inference(_inputs_small(), replay)
    w.f.close()
    assert n == 7 and w.n == 15 and len(seen) == 8
    assert [s for s, _ in seen] == sorted({s for s, _ in seen})          # strictly growing, one state per call
    assert w.expect_log_bytes == log.stat().st_size and w.expect_log_sha256 == _sha(log)


def test_regression_concurrent_second_resume_aborts_and_is_detected_by_the_first(small_log):
    """The 2026-12-03 incident: resume #1 is running; resume #2 validates the same log, #1 appends, #2's first
    live call must abort. With per-call tracking #1 now also aborts on #2's (or anyone's) foreign write."""
    log, _, _ = small_log
    inputs = _inputs_small()
    w1, r1, n1 = _resume_runner(log, FakeInner(), "p1.json")
    req = [ev.compose_request(i.text) for i in inputs for _ in range(3)]
    for k in range(n1):                                                  # #1 replays 0..6, then makes live call 7
        r1.generate(req[k])
    r1.generate(req[7])
    w2, r2, n2 = _resume_runner(log, FakeInner(), "p2.json")             # #2 validates at 8 calls
    assert n2 == 8
    r1.generate(req[8])                                                  # #1 legitimately appends call 8
    for k in range(n2):
        r2.generate(req[k])
    with pytest.raises(fs.AbortRun, match="changed outside this runner before call 8"):
        r2.generate(req[8])                                              # exactly the observed AbortRun
    with log.open("ab") as f:                                            # a foreign append, e.g. by #2
        f.write(b'{"foreign": 1}\n')
    with pytest.raises(fs.AbortRun, match="changed outside this runner before call 9"):
        r1.generate(req[9])
    w1.f.close()


@pytest.mark.parametrize("tamper", [
    lambda b: b + b'{"call_index": 99}\n',                               # appended
    lambda b: b[:5] + bytes([b[5] ^ 1]) + b[6:],                         # same size, one bit flipped
    lambda b: b[:len(b) // 2],                                           # truncated
])
def test_external_modification_after_an_own_append_aborts_before_next_call(small_log, tamper):
    log, _, _ = small_log
    inner = FakeInner()
    w, replay, n = _resume_runner(log, inner)
    req = [ev.compose_request(i.text) for i in _inputs_small() for _ in range(3)]
    for k in range(n + 2):                                               # replay 0..6, live 7 and 8
        replay.generate(req[k])
    log.write_bytes(tamper(log.read_bytes()))                            # between two legitimate appends
    with pytest.raises(fs.AbortRun, match="changed outside this runner before call 9"):
        replay.generate(req[9])
    w.f.close()
    assert inner.calls == 2 and w.n == 9                                 # the model was not called again


def test_modification_during_the_model_call_is_caught_right_after_the_append(small_log):
    log, _, _ = small_log

    def hook(call_no):
        if call_no == 1:
            with log.open("ab") as f:
                f.write(b'{"x": 1}\n')

    w, replay, _ = _resume_runner(log, Hook(hook))
    with pytest.raises(fs.AbortRun, match="after appending call 7"):
        aup.run_inference(_inputs_small(), replay)
    w.f.close()


def test_interrupted_resume_restarts_from_first_missing_index_and_matches_clean(tmp_path):
    clean, seq = _run_small(tmp_path / "clean", FakeInner(fail_on=2))
    _run_small(tmp_path / "cut", FakeInner(fail_on=2, stop_at=7))
    log = tmp_path / "cut" / "call_log.jsonl"
    first = log.read_bytes()
    w, replay, n = _resume_runner(log, FakeInner(stop_at=3))             # resume #1 dies after 3 live calls
    with pytest.raises(Interrupted):
        aup.run_inference(_inputs_small(), replay)
    w.f.close()
    second = log.read_bytes()
    assert n == 7 and second.startswith(first) and len(_lines(log)) == 10
    inner = FakeInner()
    w, replay, n = _resume_runner(log, inner)                            # resume #2 picks up at 10
    recs, raw, checks = aup.run_inference(_inputs_small(), replay)
    w.f.close()
    assert n == 10 and inner.calls == 5 and ev.sha256_text(inner.requests[0]) == seq[10]["request_sha256"]
    assert log.read_bytes().startswith(second) and (recs, raw, checks) == clean
    a, _ = fs.read_call_log(tmp_path / "clean" / "call_log.jsonl")
    b, _ = fs.read_call_log(log)
    assert _strip_timing(a) == _strip_timing(b)


def test_expected_size_and_hash_must_be_given_together(small_log):
    log, _, seq = small_log
    with pytest.raises(ValueError):
        fs.InstrumentedRunner(FakeInner(), seq, lambda: log.parent, log.parent / "p.json", start=7,
                              expect_log_bytes=10)


def test_fresh_run_has_no_resume_tracking(tmp_path):
    w = fs.InstrumentedRunner(FakeInner(), [], lambda: tmp_path, tmp_path / "p.json")
    assert w.expect_log_bytes is None and w.expect_log_sha256 is None
    w._verify_log(tmp_path / "missing", "x")                             # no-op for fresh runs


# ------------------------------------------------------------------------------------------- 5 - 10 refusals
def test_gap_is_refused(small_log):
    _, rows, seq = small_log
    with pytest.raises(fs.ResumeRefused, match="gap"):
        fs.validate_persisted_calls(rows[:3] + rows[4:], seq)
    with pytest.raises(fs.ResumeRefused, match="gap"):
        fs.validate_persisted_calls(rows[1:], seq)                    # index 0 missing


def test_duplicate_is_refused(small_log):
    _, rows, seq = small_log
    with pytest.raises(fs.ResumeRefused, match="duplicate"):
        fs.validate_persisted_calls(rows + [rows[-1]], seq)
    with pytest.raises(fs.ResumeRefused, match="duplicate"):
        fs.validate_persisted_calls(rows[:3] + [rows[2]] + rows[3:], seq)


@pytest.mark.parametrize("field,value", [("uid", "u2"), ("arm", "P"), ("repeat", 3), ("request_sha256", "0" * 64),
                                         ("input_sha256", "0" * 64), ("position_in_uid_block", 9),
                                         ("uid_block_index", 5), ("arm_b_ordinal", 7)])
def test_canonical_call_order_mismatch_is_refused(small_log, field, value):
    _, rows, seq = small_log
    bad = [dict(r) for r in rows]
    bad[4][field] = value
    with pytest.raises(fs.ResumeRefused, match="canonical call order"):
        fs.validate_persisted_calls(bad, seq)


def test_reordered_lines_and_foreign_sequence_are_refused(small_log):
    _, rows, seq = small_log
    with pytest.raises(fs.ResumeRefused, match="ascending"):
        fs.validate_persisted_calls([rows[1], rows[0], *rows[2:]], seq)
    other = fs.build_sequence(list(reversed(_inputs_small())), 3)   # a different call order
    with pytest.raises(fs.ResumeRefused, match="canonical call order"):
        fs.validate_persisted_calls(rows, other)


@pytest.mark.parametrize("mutate,match", [
    (lambda r: r.update(raw=r["raw"] + " "), "SHA-256"),
    (lambda r: r.update(valid=False), "re-validation"),
    (lambda r: r.update(n_claims=5), "re-validation"),
    (lambda r: r.update(model_digest_before_call="x"), "digest"),
    (lambda r: r.update(retries=1), "retry or repair"),
    (lambda r: r.update(error_class="TimeoutError"), "runner-error"),
    (lambda r: r.update(extra=1), "unexpected record fields"),
    (lambda r: r.pop("meta"), "unexpected record fields"),
    (lambda r: r.update(call_index="3"), "not an integer"),
])
def test_inconsistent_persisted_record_is_refused(small_log, mutate, match):
    _, rows, seq = small_log
    bad = [dict(r) for r in rows]
    mutate(bad[3])
    with pytest.raises(fs.ResumeRefused, match=match):
        fs.validate_persisted_calls(bad, seq)


@pytest.mark.parametrize("damage,match", [
    (lambda b: b[:-20], "incomplete"),                                # torn final write
    (lambda b: b + b"{not json}\n", "malformed at line 8"),
    (lambda b: b + b"\n", "malformed at line 8"),                       # blank line
    (lambda b: b + b"[1, 2]\n", "not a JSON object"),
    (lambda b: b"", "empty"),
    (lambda b: b[:10] + b"\xff" + b[11:], "malformed at line 1"),
])
def test_malformed_call_log_is_refused_and_not_repaired(small_log, damage, match):
    log, _, _ = small_log
    log.write_bytes(damage(log.read_bytes()))
    snapshot = log.read_bytes()
    with pytest.raises(fs.ResumeRefused, match=match):
        fs.read_call_log(log)
    assert log.read_bytes() == snapshot


def test_missing_call_log_is_refused(tmp_path):
    with pytest.raises(fs.ResumeRefused, match="does not exist"):
        fs.read_call_log(tmp_path / "call_log.jsonl")


def test_already_complete_run_is_refused(tmp_path):
    _, seq = _run_small(tmp_path / "run", FakeInner())
    rows, _ = fs.read_call_log(tmp_path / "run" / "call_log.jsonl")
    with pytest.raises(fs.ResumeRefused, match="already complete"):
        fs.validate_persisted_calls(rows, seq)
    with pytest.raises(fs.ResumeRefused, match="exceed"):
        fs.validate_persisted_calls(rows, seq[:10])


# ------------------------------------------------------------------------------------------- 8 frozen config
def _frozen_fixture(tmp_path: Path):
    run_dir = tmp_path / "r"
    run_dir.mkdir()
    sha = {}
    for f in fs.FROZEN_FILES:
        (run_dir / f).write_text(f"content of {f}\n", encoding="utf-8", newline="\n")
        sha[f] = hashlib.sha256((run_dir / f).read_bytes()).hexdigest()
    checks = {"instruction_sha256": "i", "schema_sha256": "s", "frozen_file_sha256": sha, "total_inferences": 15,
              "arm_order_within_uid": ["A1"], "sample_size": 2, "model_arms": ["A", "B", "C", "P"],
              "control_arm": "D"}
    original = {"run_id": "r", "frozen_run": "F", "preflight_ok": True,
                "checks": {**json.loads(json.dumps(checks)), "options": dict(fs.EXPECTED_OPTIONS)},
                "identity": {"model_digest": fs.EXPECTED_DIGEST}}
    return run_dir, checks, original


def test_frozen_config_accepts_identical_state(tmp_path):
    run_dir, checks, original = _frozen_fixture(tmp_path)
    fs.check_frozen_config(original, checks, run_id="r", frozen_run="F", run_dir=run_dir)


@pytest.mark.parametrize("mutate,match", [
    (lambda o, c, d: o["checks"].update(instruction_sha256="other"), "instruction_sha256"),
    (lambda o, c, d: c.update(schema_sha256="other"), "schema_sha256"),
    (lambda o, c, d: c.update(total_inferences=1441), "total_inferences"),
    (lambda o, c, d: c.update(arm_order_within_uid=["B1"]), "arm_order_within_uid"),
    (lambda o, c, d: c["frozen_file_sha256"].update({"inputs.jsonl": "0" * 64}), "frozen_file_sha256"),
    (lambda o, c, d: o["checks"]["options"].update(temperature=0.7), "options"),
    (lambda o, c, d: o.update(frozen_run="G"), "frozen-run"),
    (lambda o, c, d: o.update(run_id="other"), "different run_id"),
    (lambda o, c, d: o.update(preflight_ok=False), "did not pass"),
    (lambda o, c, d: o["identity"].update(model_digest="x"), "digest"),
    (lambda o, c, d: (d / "inputs.jsonl").write_text("tampered\n", encoding="utf-8"), "run directory inputs"),
    (lambda o, c, d: (d / "controls_D.json").unlink(), "run directory inputs"),
])
def test_frozen_config_mismatch_is_refused(tmp_path, mutate, match):
    run_dir, checks, original = _frozen_fixture(tmp_path)
    mutate(original, checks, run_dir)
    with pytest.raises(fs.ResumeRefused, match=match):
        fs.check_frozen_config(original, checks, run_id="r", frozen_run="F", run_dir=run_dir)


def test_prepare_resume_refuses_finalised_or_unknown_runs(tmp_path):
    with pytest.raises(fs.ResumeRefused, match="does not exist"):
        fs.prepare_resume(tmp_path, "nope", "F", {}, [])
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "metrics.json").write_text("{}", encoding="utf-8")
    with pytest.raises(fs.ResumeRefused, match="already finalised"):
        fs.prepare_resume(tmp_path, "r", "F", {}, [])
    (tmp_path / "r" / "metrics.json").unlink()
    with pytest.raises(fs.ResumeRefused, match="original preflight"):
        fs.prepare_resume(tmp_path, "r", "F", {}, [])


def test_run_pilot_resume_refuses_existing_final_outputs(tmp_path):
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "report.md").write_text("x", encoding="utf-8")
    with pytest.raises(pl.PilotDataError, match="final outputs already exist"):
        aup.run_pilot("r", runner=FakeInner(), out_root=tmp_path, resume=True)
    with pytest.raises(pl.PilotDataError, match="does not exist"):
        aup.run_pilot("q", runner=FakeInner(), out_root=tmp_path, resume=True)
    with pytest.raises(pl.PilotDataError, match="runner is required"):
        aup.run_pilot("r", out_root=tmp_path, resume=True)


def test_cli_requires_explicit_run_id_for_resume(monkeypatch):
    monkeypatch.setattr("sys.argv", ["x", "--frozen-run", "F", "--resume"])
    with pytest.raises(SystemExit):
        fs.main()
    monkeypatch.setattr("sys.argv", ["x", "--frozen-run", "F", "--dry-run"])
    with pytest.raises(SystemExit):
        fs.main()


# ------------------------------------------------------------------------------------------- end to end, real inputs
@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    """Real frozen inputs and the real 1,440-call sequence, fake model. A run cut after 1,016 calls (as the real run
    was) is resumed; a clean uninterrupted run with the same run_id is the reference."""
    mp = pytest.MonkeyPatch()
    mp.setattr(fs, "_get", lambda path, timeout=5.0: {
        "models": [{"name": FakeInner.model_id, "digest": fs.EXPECTED_DIGEST}]})
    try:
        frozen = aup.OUT_ROOT / FROZEN_RUN
        checks, seq = fs.static_checks(frozen)                        # reads the frozen run; writes nothing
        assert fs.static_ok(checks)
        cut_root, clean_root = tmp_path_factory.mktemp("cut"), tmp_path_factory.mktemp("clean")
        rid = "ai-utility-pilot-v1_full_TEST"
        with pytest.raises(Interrupted):
            fs.run_calls(rid, cut_root, FakeInner(stop_at=1016), seq, cut_root / "p.json")
        original = {"run_id": rid, "frozen_run": FROZEN_RUN, "preflight_ok": True,
                    "checks": {**checks, "options": dict(fs.EXPECTED_OPTIONS)},
                    "identity": {"model_digest": fs.EXPECTED_DIGEST}}
        (cut_root / f"{rid}.preflight.json").write_text(json.dumps(original, default=str), encoding="utf-8")
        log = cut_root / rid / "call_log.jsonl"
        before = log.read_bytes()
        state = fs.prepare_resume(cut_root, rid, FROZEN_RUN, checks, seq)
        inner = FakeInner()
        res, wrapped, replay = fs.run_calls(rid, cut_root, inner, seq, cut_root / "rp.json", state)
        clean_res, _, _ = fs.run_calls(rid, clean_root, FakeInner(), seq, clean_root / "p.json")
        yield {"frozen": frozen, "seq": seq, "state": state, "inner": inner, "wrapped": wrapped, "replay": replay,
               "res": res, "before": before, "log": log, "run_dir": cut_root / rid, "clean_dir": clean_root / rid}
    finally:
        mp.undo()


@needs_data
def test_e2e_fresh_run_pilot_writes_inputs_identical_to_the_frozen_run(e2e):
    for f in fs.FROZEN_FILES:
        assert (e2e["run_dir"] / f).read_bytes() == (e2e["frozen"] / f).read_bytes(), f
        assert (e2e["clean_dir"] / f).read_bytes() == (e2e["frozen"] / f).read_bytes(), f


@needs_data
def test_e2e_resume_identifies_1016_and_runs_only_the_remaining_424(e2e):
    assert e2e["state"]["n"] == 1016 and e2e["seq"][1016]["call_index"] == 1016
    assert e2e["inner"].calls == 424 and e2e["replay"].i == 1016 and e2e["wrapped"].n == 1440
    assert ev.sha256_text(e2e["inner"].requests[0]) == e2e["seq"][1016]["request_sha256"]


@needs_data
def test_e2e_persisted_1016_records_unchanged_and_log_append_only(e2e):
    after = e2e["log"].read_bytes()
    assert after.startswith(e2e["before"]) and len(after.split(b"\n")) - 1 == 1440
    assert hashlib.sha256(after[:len(e2e["before"])]).hexdigest() == e2e["state"]["log_sha256"]
    rows, _ = fs.read_call_log(e2e["log"])
    assert [r["call_index"] for r in rows] == list(range(1440))


@needs_data
def test_e2e_final_artifacts_equal_a_clean_uninterrupted_run(e2e):
    assert e2e["res"]["status"] == "INFERENCE_COMPLETE_GRADING_PENDING"
    assert e2e["res"]["metrics"]["model_runs_executed"] == 1440
    for f in aup.FINAL_OUTPUTS:
        a, b = e2e["run_dir"] / f, e2e["clean_dir"] / f
        if f == "experiment_manifest.json":
            ja, jb = (json.loads(p.read_text(encoding="utf-8")) for p in (a, b))
            ja.pop("created_utc"), jb.pop("created_utc")
            assert ja == jb
        else:
            assert a.read_bytes() == b.read_bytes(), f
    ra, _ = fs.read_call_log(e2e["log"])
    rb, _ = fs.read_call_log(e2e["clean_dir"] / "call_log.jsonl")
    assert _strip_timing(ra) == _strip_timing(rb)


# ------------------------------------------------------------------------------------------- runner ownership locks
_HOLDER = r"""
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("ai_utility_pilot_full_holder", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
with m.runner_locks(Path(sys.argv[2]), sys.argv[3], "test-holder"):
    import os
    print("HELD", os.getpid(), flush=True)
    sys.stdin.readline()
print("RELEASED", flush=True)
"""


class Holder:
    """Another live runner process that owns the locks for run_id until told to finish (or is killed)."""

    def __init__(self, out_root: Path, run_id: str):
        self.p = subprocess.Popen([sys.executable, "-c", _HOLDER, str(ROOT / "scripts" / "ai_utility_pilot_full.py"),
                                   str(out_root), run_id], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        line = self.p.stdout.readline().split()
        assert line[:1] == ["HELD"], line
        self.pid = int(line[1])              # the interpreter's pid (a venv launcher may sit in between)

    def finish(self) -> str:
        out, _ = self.p.communicate("\n", timeout=60)
        return out.strip()

    def kill(self) -> None:
        """Hard-kill the lock-owning interpreter itself (no cleanup runs), then the launcher if any."""
        subprocess.run(["taskkill", "/F", "/PID", str(self.pid)] if sys.platform == "win32"
                       else ["kill", "-9", str(self.pid)], capture_output=True)
        self.p.kill()
        self.p.wait(timeout=60)


def _held() -> set[str]:
    return {Path(p).name for p in fs._HELD}


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    """main_resume/_fresh with every expensive or live step replaced by an event recorder. Nothing real is touched."""
    out = tmp_path / "out"
    rid = "rid"
    (out / rid).mkdir(parents=True)
    log = out / rid / "call_log.jsonl"
    log.write_bytes(b'{"call_index": 0}\n')
    (out / f"{rid}.preflight.json").write_text("{}", encoding="utf-8")
    ev_ = []
    seq = [{"call_index": i, "uid": "u", "arm": "A", "repeat": 1} for i in range(3)]
    ident = {"model_digest": fs.EXPECTED_DIGEST}

    def static(frozen):
        ev_.append(("validate", _held()))
        return {"options": dict(fs.EXPECTED_OPTIONS)}, seq

    def prepare(*a):
        ev_.append(("prepare", _held()))
        return {"n": 1, "counts": {}, "log_bytes": 18, "log_sha256": "x",
                "original_preflight": {"identity": ident, "checks": {"options": dict(fs.EXPECTED_OPTIONS)}}}

    def restart():
        ev_.append(("restart_ollama", _held()))
        return {"fake": True}

    class FakeOllama:
        options = dict(fs.EXPECTED_OPTIONS)
        settings = {"think": False, "stream": False}
        model_id = "m"

        def __init__(self):
            ev_.append(("ollama_runner", _held()))

        def runtime_identity(self):
            return dict(ident)

    def run_calls(*a, **k):
        ev_.append(("model_calls", _held()))
        return {"run_dir": str(out / rid), "status": "x"}, SimpleNamespace(n=3), SimpleNamespace(i=1)

    for name, val in [("static_checks", static), ("static_ok", lambda c: True), ("prepare_resume", prepare),
                      ("keep_awake", lambda: None), ("loopback_probe", lambda: {"loopback_only": True}),
                      ("restart_ollama", restart), ("OllamaRunner", FakeOllama), ("run_calls", run_calls),
                      ("postflight", lambda *a: {})]:
        monkeypatch.setattr(fs, name, val)
    args = SimpleNamespace(run_id=rid, frozen_run="F", resume=True, dry_run=False)
    return SimpleNamespace(out=out, rid=rid, log=log, events=ev_, args=args, frozen=out / "F")


BOTH = {"rid.run.lock", fs.OLLAMA_LOCK_NAME}


def test_lock_is_held_before_validation_restart_and_any_model_call(fake_env):          # B
    fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
    names = [e for e, _ in fake_env.events]
    assert names == ["validate", "prepare", "ollama_runner", "restart_ollama", "model_calls"]
    assert all(held == BOTH for _, held in fake_env.events)
    assert _held() == set()                                                              # C: released


def test_fresh_run_also_holds_both_locks_before_restart(fake_env, monkeypatch):
    monkeypatch.setattr(aup, "OUT_ROOT", fake_env.out)
    monkeypatch.setattr("sys.argv", ["x", "--frozen-run", "F", "--run-id", "fresh-rid"])
    fs.main()
    assert [e for e, _ in fake_env.events] == ["validate", "ollama_runner", "restart_ollama", "model_calls"]
    assert all(h == {"fresh-rid.run.lock", fs.OLLAMA_LOCK_NAME} for _, h in fake_env.events) and _held() == set()


def test_second_runner_refused_before_anything_while_first_is_live(fake_env):          # A
    before = fake_env.log.read_bytes()
    h = Holder(fake_env.out, fake_env.rid)
    try:
        with pytest.raises(SystemExit) as ex:
            fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
        assert str(ex.value.code).startswith("RUN LOCKED: rid.run.lock is owned by another live runner")
        assert fake_env.events == []                       # no validation, no Ollama restart, no runner, no call
        assert fake_env.log.read_bytes() == before         # nothing appended
        assert not list(fake_env.out.glob("*.resume_*"))   # no resume preflight/progress written
        rec = fs.read_lock_record(fake_env.out / "rid.run.lock")
        assert rec["state"] == "held" and rec["pid"] == h.pid    # runner #1 untouched and still the owner
        with pytest.raises(fs.RunLocked):
            fs.runner_locks(fake_env.out, fake_env.rid, "probe")
    finally:
        assert h.finish() == "RELEASED"
    assert fs.read_lock_record(fake_env.out / "rid.run.lock")["state"] == "released"


def test_runner_of_another_run_cannot_take_ollama(fake_env):
    """The restart is machine-wide: a runner for a different run_id is refused by the Ollama lock."""
    h = Holder(fake_env.out, "some-other-run")
    try:
        with pytest.raises(SystemExit) as ex:
            fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
        assert fs.OLLAMA_LOCK_NAME in str(ex.value.code) and fake_env.events == []
        rid_rec = fs.read_lock_record(fake_env.out / "rid.run.lock")
        assert rid_rec["state"] == "released" and rid_rec["pid"] == os.getpid()   # all-or-nothing: given back
    finally:
        h.finish()


def test_normal_completion_releases_and_records(fake_env):                              # C
    fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
    for p in fs.lock_paths(fake_env.out, fake_env.rid):
        rec = fs.read_lock_record(p)
        assert rec["state"] == "released" and rec["pid"] == os.getpid() and rec["mode"] == "resume"
        assert rec["run_id"] == "rid" and rec["acquired_utc"] <= rec["released_utc"]
    with fs.runner_locks(fake_env.out, fake_env.rid, "again"):
        pass


@pytest.mark.parametrize("failure", ["refused", "abort", "preflight", "interrupt"])
def test_handled_failures_release_the_lock(fake_env, monkeypatch, failure):             # D
    if failure == "refused":
        monkeypatch.setattr(fs, "prepare_resume", lambda *a: (_ for _ in ()).throw(fs.ResumeRefused("gap")))
        exc = SystemExit
    elif failure == "abort":
        monkeypatch.setattr(fs, "run_calls", lambda *a, **k: (_ for _ in ()).throw(fs.AbortRun("digest changed")))
        exc = fs.AbortRun
    elif failure == "preflight":
        monkeypatch.setattr(fs, "loopback_probe", lambda: {"loopback_only": False})
        exc = SystemExit
    else:
        monkeypatch.setattr(fs, "run_calls", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
        exc = KeyboardInterrupt
    with pytest.raises(exc):
        fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
    assert _held() == set()
    assert all(fs.read_lock_record(p)["state"] == "released" for p in fs.lock_paths(fake_env.out, fake_env.rid))
    with fs.runner_locks(fake_env.out, fake_env.rid, "again"):
        pass


def test_killed_owner_is_recovered_only_because_the_os_freed_its_lock(fake_env):
    """Stale handling: a killed owner leaves its 'held' record, but the OS has dropped the lock, so the next runner
    may take it and records the previous owner. No age or timeout is involved."""
    h = Holder(fake_env.out, fake_env.rid)
    dead_pid = h.pid
    h.kill()
    rec = fs.read_lock_record(fake_env.out / "rid.run.lock")
    assert rec["state"] == "held" and rec["pid"] == dead_pid                 # leftover artifact
    for _ in range(100):                                                      # Windows frees it asynchronously
        try:
            stack = fs.runner_locks(fake_env.out, fake_env.rid, "next")
            break
        except fs.RunLocked:
            time.sleep(0.05)
    else:
        pytest.fail("lock of a killed process was never freed by the OS")
    with stack:
        cur = fs.read_lock_record(fake_env.out / "rid.run.lock")
        assert cur["pid"] == os.getpid() and cur["previous_owner_ended_without_release"]["pid"] == dead_pid


def test_old_held_record_without_live_owner_is_not_ownership(fake_env):
    """A record saying 'held' (any age) is never trusted: only the OS lock decides."""
    p = fake_env.out / "rid.run.lock"
    p.write_text(json.dumps({"state": "held", "pid": 999999, "acquired_utc": "2000-01-01T00:00:00+00:00"}))
    with fs.OwnershipLock(p, run_id="rid", mode="t") as lk:
        assert lk.record["previous_owner_ended_without_release"]["pid"] == 999999


def test_live_owner_is_never_overwritten_whatever_its_record_says(fake_env):
    h = Holder(fake_env.out, fake_env.rid)
    try:
        p = fake_env.out / "rid.run.lock"
        before = p.read_bytes()
        for _ in range(3):
            with pytest.raises(fs.RunLocked):
                fs.OwnershipLock(p, run_id="rid", mode="t").acquire()
        assert p.read_bytes() == before
    finally:
        h.finish()


def test_dry_run_takes_no_lock_and_never_blocks_a_real_runner(fake_env, capsys):        # G
    fake_env.args.dry_run = True
    h = Holder(fake_env.out, fake_env.rid)                   # works even while a real runner is active
    try:
        before = {p: p.read_bytes() for p in fs.lock_paths(fake_env.out, fake_env.rid)}
        fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
        assert [e for e, _ in fake_env.events] == ["validate", "prepare"]
        assert all(held == set() for _, held in fake_env.events)
        assert {p: p.read_bytes() for p in before} == before
        assert "DRY RUN" in capsys.readouterr().out
    finally:
        h.finish()
    fake_env.events.clear()
    for p in fs.lock_paths(fake_env.out, fake_env.rid):
        p.unlink()
    fs.main_resume(fake_env.args, fake_env.out, fake_env.frozen)
    assert not any(p.exists() for p in fs.lock_paths(fake_env.out, fake_env.rid))   # dry run creates no lock file


def test_process_start_metadata_is_recorded():
    if sys.platform == "win32":
        ts = fs._process_start_utc()
        assert ts is not None and datetime.fromisoformat(ts) <= datetime.now(timezone.utc)
