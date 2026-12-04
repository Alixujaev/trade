"""Offline tests for scripts/ai_utility_openai_rc4_run.py.

Every test runs with all sockets blocked (bm.no_network) and a fake transport; runs and locks go to tmp dirs only.
No real API key is read: tests pass a fake value in a private env dict, never os.environ.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import socket
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurc4r_t", ROOT / "scripts" / "ai_utility_openai_rc4_run.py")
r = importlib.util.module_from_spec(_spec)
sys.modules["aurc4r_t"] = r
_spec.loader.exec_module(r)
d, v1, od, bm, am, rc3, ev = r.d, r.v1, r.od, r.bm, r.am, r.rc3, r.ev

HAVE = (d.design_dir() / "rc4_frozen_config.json").is_file()
pytestmark = pytest.mark.skipif(not HAVE, reason="RC4 design not present")

FAKE_KEY = "sk-proj-FAKEKEYFORTESTS0123456789abcdef"
ENV = {"OPENAI_API_KEY": FAKE_KEY}
RUN_ID = "rc4-run_20990101T000000Z"
RUN_B = "rc4-run_20990101T000001Z"
USAGE = {"input_tokens": 5300, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 900,
         "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 6200}


@pytest.fixture(autouse=True)
def offline():
    with bm.no_network():
        yield


@pytest.fixture(scope="module")
def real_pre():
    with bm.no_network():
        return r.preflight(ENV)


@pytest.fixture
def fast(monkeypatch, real_pre, tmp_path):
    """Real preflight computed once per module (it is also tested directly); runs root in tmp."""
    def pf(env=None):
        c, plan, cfg, cost = copy.deepcopy(real_pre)
        c["api_key_present"] = bool((env if env is not None else {}).get("OPENAI_API_KEY"))
        return c, plan, cfg, cost
    monkeypatch.setattr(r, "preflight", pf)
    monkeypatch.setattr(r, "runs_root", lambda: tmp_path / "runs")
    return tmp_path


@pytest.fixture(scope="module")
def plan(real_pre):
    return real_pre[1]


def atomic_text(doc: dict, n: int = 12) -> str:
    claims = []
    for j in range(n):
        s, k, t = ("instrument", "benchmark")[j % 2], rc3.VALUE_KEYS[j % 5], -(5 * j)
        claims.append(d.render_claim(s, k, t, doc[s][t + 59][k]))
    return json.dumps({"claims": claims})


def multibar_text(doc: dict) -> str:
    I = doc["instrument"]
    return json.dumps({"claims": [d._c(f"The instrument close rose from {I[58 - j]['c']} at t = {-1 - j} to "
                                       f"{I[59 - j]['c']} at t = {-j}.", [f"/instrument/{58 - j}/c",
                                                                         f"/instrument/{59 - j}/c"])
                                  for j in range(8)]})


def api_body(text, *, model="gpt-6.2-astra", status="completed", usage=None, incomplete=None, refusal=None,
             **extra) -> str:
    content = []
    if text is not None:
        content.append({"type": "output_text", "text": text, "annotations": []})
    if refusal is not None:
        content.append({"type": "refusal", "refusal": refusal})
    output = [{"type": "reasoning", "id": "rs_1", "summary": []}]
    if content:
        output.append({"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                       "content": content})
    obj = {"id": "resp_1", "object": "response", "model": model, "status": status, "incomplete_details": incomplete,
           "output": output, "max_output_tokens": 16000, "reasoning": {"effort": "low", "summary": None},
           "store": False, "service_tier": "default", "usage": USAGE if usage is None else usage, **extra}
    return json.dumps(obj)


def err_body(status, code, typ="invalid_request_error"):
    return status, {"x-request-id": "req_e"}, json.dumps({"error": {"message": f"x {FAKE_KEY}", "type": typ,
                                                                    "code": code}})


class Fake(r.Transport):
    def __init__(self, plan, script=None, text_fn=atomic_text):
        self.docs = [p["doc"] for p in plan]
        self.sent, self.script, self.text_fn = [], script or {}, text_fn

    def send(self, url, headers, body, timeout_s):
        i = len(self.sent)
        self.sent.append({"url": url, "headers": dict(headers), "body": json.loads(body), "timeout": timeout_s})
        s = self.script.get(i)
        if isinstance(s, BaseException):
            raise s
        if callable(s):
            return s(i, self.docs[i])
        return 200, {"x-request-id": f"req_{i}"}, api_body(self.text_fn(self.docs[i]))


def cfg_sha():
    return r._sha(r.config_path().read_bytes())


def _auth(run_id=RUN_ID):
    return r.authorize(True, cfg_sha(), run_id, r.runner_sha256())


def _run(tmp, transport, run_id=RUN_ID, env=ENV):
    return r.do_run(_auth(run_id), transport, env=env, lock_root=tmp)


def _rows(out):
    return r.load_log(out)


def _done(out):
    return [x for x in _rows(out) if x["row"] == "DONE"]


# ------------------------------------------------------------------------------------------- preflight / hashes
def test_real_preflight_passes_offline(real_pre):
    c = real_pre[0]
    assert r.preflight_failures(c, need_key=True) == []
    assert all(c[k] is True for k in r.OFFLINE_KEYS)


def test_preflight_reads_key_presence_only():
    c, *_ = r.preflight({})
    assert c["api_key_present"] is False
    assert r.preflight_failures(c, need_key=False) == [] and r.preflight_failures(c, need_key=True) == \
        ["api_key_present"]


def test_all_12_frozen_request_hashes(plan, real_pre):
    cfg, cost = real_pre[2], real_pre[3]
    expected = cfg["selection"]["rc4_request_sha256"]
    assert len(plan) == 12 and [p["signal_id"] for p in plan] == [f"S{i:02d}" for i in range(1, 13)]
    instr = (d.design_dir() / "rc4_instruction.txt").read_text(encoding="utf-8")
    for i, p in enumerate(plan):
        head, inp = p["request"].split(d.INPUT_SEP, 1)
        assert head == instr == d.rc4_instruction()
        assert ev.sha256_text(p["request"]) == p["request_sha256"] == expected[i] == \
            cfg["frozen_identity"]["rc3_request_sha256"][i] == cost["per_call"][i]["request_sha256"]
        assert bm._sha(inp.encode("utf-8")) == p["c_input_sha256"] == cfg["selection"]["c_input_sha256"][i]


def test_body_is_exact_frozen_template(plan, real_pre):
    cfg = real_pre[2]
    for p in plan:
        b = v1.build_body(cfg, p["request"])
        assert set(b) == {"model", "input", "max_output_tokens", "reasoning", "store"}
        assert (b["model"], b["reasoning"], b["max_output_tokens"], b["store"]) == \
            ("gpt-6.2-astra", {"effort": "low"}, 16000, False)
        assert b["input"] == [{"role": "user", "content": p["request"]}]


def test_preflight_detects_tampered_config(monkeypatch):
    real = r.load_frozen
    for mutate, key in ((lambda c, k: c.update(status="BLOCKED"), "status_design_ready"),
                        (lambda c, k: c["calls"].update(retries=1), "no_retry_policy"),
                        (lambda c, k: c["evaluation"]["decision_layer"]["primary"].update(value=0.8),
                         "thresholds_frozen"),
                        (lambda c, k: k.update(budget_status="EXCEEDS_BUDGET"), "budget_within"),
                        (lambda c, k: c["selection"]["rc4_request_sha256"].reverse(), "request_hashes_ok"),
                        (lambda c, k: c["frozen_refs_sha256"].update(x="y"), "frozen_refs_unchanged")):
        def lf(mutate=mutate):
            c, k = real()
            mutate(c, k)
            return c, k
        monkeypatch.setattr(r, "load_frozen", lf)
        c, *_ = r.preflight(ENV)
        assert key in r.preflight_failures(c, need_key=True), key


# ------------------------------------------------------------------------------------------- authorization
def test_authorization_gate(monkeypatch, tmp_path):
    monkeypatch.setattr(r, "runs_root", lambda: tmp_path / "runs")
    with pytest.raises(r.NotAuthorized):
        r.authorize(False, cfg_sha(), RUN_ID, r.runner_sha256())
    with pytest.raises(r.NotAuthorized):
        r.authorize(True, "0" * 64, RUN_ID, r.runner_sha256())
    with pytest.raises(r.NotAuthorized):
        r.authorize(True, cfg_sha(), RUN_ID, "0" * 64)
    for bad in (None, "openai-run_20990101T000000Z", "rc4-run_2099", "rc4-run_20990101T000000Z/../x"):
        with pytest.raises(r.NotAuthorized):
            r.authorize(True, cfg_sha(), bad, r.runner_sha256())
    with pytest.raises(r.NotAuthorized):
        r.Authorization(object(), "x", RUN_ID, "y")
    with pytest.raises(r.NotAuthorized):
        r.execute(tmp_path, [], {}, {}, r.Transport(), auth="yes")
    with pytest.raises(r.NotAuthorized):
        r.do_run("yes", r.Transport())
    with pytest.raises(r.NotAuthorized):
        r.HttpxTransport()                                     # real transport refuses under pytest
    assert isinstance(_auth(), r.Authorization)


@pytest.mark.parametrize("argv", [["x", "run"], ["x", "run", "--run-id", RUN_ID],
                                  ["x", "run", "--run-id", RUN_ID, "--authorized-by-owner"]])
def test_cli_run_refuses_without_full_authorization(monkeypatch, tmp_path, argv):
    monkeypatch.setattr(r, "runs_root", lambda: tmp_path / "runs")
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as e:
        r.main()
    assert "REFUSED" in str(e.value)
    assert not (tmp_path / "runs").exists()


def test_cli_run_with_full_authorization_still_refuses_under_pytest(monkeypatch, tmp_path):
    monkeypatch.setattr(r, "runs_root", lambda: tmp_path / "runs")
    monkeypatch.setattr(sys, "argv", ["x", "run", "--run-id", RUN_ID, "--config-sha256", cfg_sha(),
                                      "--runner-sha256", r.runner_sha256(), "--authorized-by-owner"])
    with pytest.raises(SystemExit) as e:
        r.main()
    assert "REFUSED" in str(e.value) and "pytest" in str(e.value)
    assert not (tmp_path / "runs").exists()


def test_default_command_is_offline_preflight():
    src = (ROOT / r.SCRIPT_REL).read_text(encoding="utf-8")
    assert 'nargs="?", default="preflight"' in src
    assert 'choices=("preflight", "prepare", "verify", "finalize", "run")' in src


# ------------------------------------------------------------------------------------------- happy path
def test_full_fake_run_pass(fast, plan):
    t = Fake(plan)
    out, e = _run(fast, t)
    assert len(t.sent) == 12 and e["decision"]["decision"] == "PASS"
    assert e["aggregate"]["parsed_numeric_claims"] == 144
    for i, s in enumerate(t.sent):
        assert s["url"] == "https://api.openai.com/v1/responses" and s["timeout"] == 900
        assert s["body"]["input"][0]["content"] == plan[i]["request"]
        assert s["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
    ro = e["rc4_report_only"]
    assert ro["atomic_conformance"]["conforming"] == ro["atomic_conformance"]["claims"] == 144
    assert ro["distinct_t"] == 12 and ro["parsed_at_t0"] == 12
    for n in r.RESULT_FILES + (r.CALL_LOG,):
        assert (out / n).is_file()
    assert sorted(p.name for p in (out / r.RAW_DIR).iterdir()) == [f"S{i:02d}.txt" for i in range(1, 13)]
    integ = json.loads((out / r.INTEGRITY).read_text(encoding="utf-8"))
    assert integ["frozen_refs_unchanged"] and integ["rc4_design_unchanged"] and integ["model_calls_by_finalize"] == 0


def test_key_never_persisted(fast, plan):
    t = Fake(plan, script={3: lambda i, doc: (200, {}, api_body(atomic_text(doc), note=f"echo {FAKE_KEY}"))})
    out, _ = _run(fast, t)
    for p in out.rglob("*"):
        if p.is_file():
            assert FAKE_KEY not in p.read_text(encoding="utf-8")
    row = [x for x in _done(out) if x["signal_id"] == "S04"][0]
    assert row["raw_redacted"] is True and row["headers_sent"]["authorization"] == "Bearer <$OPENAI_API_KEY>"


def test_cost_basis_input_at_10(fast, plan):
    out, e = _run(fast, Fake(plan))
    row = _done(out)[0]
    assert row["cost_usd"] == round((5300 * 10 + 900 * 40) / 1e6, 6)
    assert r.call_cost_usd({"input_tokens": 100_000, "output_tokens": 0}) == pytest.approx(1.0)
    assert r.call_cost_usd({"input_tokens": 300_000, "output_tokens": 0}) == pytest.approx(4.8)   # long ctx
    assert r.call_cost_usd({"input_tokens": None, "output_tokens": 1}) is None
    assert r.call_cost_usd({"input_tokens": True, "output_tokens": 1}) is None


def test_run3_style_multibar_is_inconclusive(fast, plan):
    _, e = _run(fast, Fake(plan, text_fn=multibar_text))
    assert e["decision"]["decision"] == "INCONCLUSIVE" and e["aggregate"]["parsed_numeric_claims"] == 0
    assert e["aggregate"]["parse_failure_reasons"] == {"MULTI_T": 96}


def test_minus_t_addressing_fails(fast, plan):
    def txt(doc):
        return json.dumps({"claims": [d._c(f"The instrument close at t = {-j} was {doc['instrument'][59 - j]['c']}.",
                                           [f"/instrument/{j}/c"]) for j in range(1, 13)]})
    _, e = _run(fast, Fake(plan, text_fn=txt))
    assert e["decision"]["decision"] == "FAIL" and e["decision"]["primary"] == "FAIL"
    assert e["decision"]["safety"] == "PASS"


# ------------------------------------------------------------------------------------------- auth failures / stops
@pytest.mark.parametrize("status,at", [(401, 0), (403, 0), (401, 6), (403, 11)])
def test_auth_failure_stops_immediately(fast, plan, status, at):
    t = Fake(plan, script={at: lambda i, doc: err_body(status, "invalid_api_key")})
    out, e = _run(fast, t)
    assert len(t.sent) == at + 1
    stops = [x for x in _rows(out) if x["row"] == "EARLY_STOP"]
    assert [s["reason"] for s in stops] == [f"AUTH_FAILED_HTTP_{status}"]
    assert e["decision"]["decision"] == "VOID"
    assert FAKE_KEY not in (out / r.CALL_LOG).read_text(encoding="utf-8")


def test_first_call_400_stops(fast, plan):
    t = Fake(plan, script={0: lambda i, doc: err_body(400, "unsupported_value")})
    out, e = _run(fast, t)
    assert len(t.sent) == 1 and e["decision"]["decision"] == "VOID"
    assert [x["reason"] for x in _rows(out) if x["row"] == "EARLY_STOP"] == ["FIRST_CALL_HTTP_400"]


def test_later_400_recorded_not_retried(fast, plan):
    t = Fake(plan, script={4: lambda i, doc: err_body(400, "x")})
    out, e = _run(fast, t)
    assert len(t.sent) == 12
    row = _done(out)[4]
    assert row["completion_status"] == "ERROR" and row["retries"] == 0


@pytest.mark.parametrize("at,kw", [(0, {"model": "gpt-6.2-astra-mini"}), (5, {"model": "gpt-6.2-astra-2026-11-01"}),
                                   (0, {"service_tier": "priority"}), (2, {"reasoning": {"effort": "high"}}),
                                   (3, {"max_output_tokens": 32000})])
def test_identity_mismatch_stops_and_voids(fast, plan, at, kw):
    t = Fake(plan, script={at: lambda i, doc: (200, {}, api_body(atomic_text(doc), **kw))})
    out, e = _run(fast, t)
    assert len(t.sent) == at + 1
    assert [x["reason"] for x in _rows(out) if x["row"] == "EARLY_STOP"] == ["IDENTITY_FAILED"]
    assert e["decision"]["decision"] == "VOID"


def test_dated_snapshot_consistent_is_allowed(fast, plan):
    t = Fake(plan, script={i: (lambda i, doc: (200, {}, api_body(atomic_text(doc), model="gpt-6.2-astra-2026-11-01")))
                           for i in range(12)})
    _, e = _run(fast, t)
    assert len(t.sent) == 12 and e["decision"]["decision"] == "PASS"


# ------------------------------------------------------------------------------------------- response parsing
@pytest.mark.parametrize("name,fn,status_s,reason", [
    ("incomplete", lambda i, doc: (200, {}, api_body(atomic_text(doc), status="incomplete",
                                                     incomplete={"reason": "max_output_tokens"})),
     "INVALID", "STATUS_incomplete:max_output_tokens"),
    ("refusal", lambda i, doc: (200, {}, api_body(None, refusal="no")), "INVALID", "REFUSAL"),
    ("no_text", lambda i, doc: (200, {}, api_body(None)), "INVALID", "NO_TEXT"),
    ("fenced", lambda i, doc: (200, {}, api_body("```json\n" + atomic_text(doc) + "\n```")), "INVALID", "NOT_JSON"),
    ("empty_text", lambda i, doc: (200, {}, api_body("")), "INVALID", "EMPTY"),
    ("malformed_body", lambda i, doc: (200, {}, "{not json"), "ERROR", "MALFORMED_RESPONSE"),
    ("no_output_list", lambda i, doc: (200, {}, json.dumps({"model": "gpt-6.2-astra", "status": "completed"})),
     "ERROR", "MALFORMED_RESPONSE"),
    ("server_500", lambda i, doc: err_body(500, "server_error", "server_error"), "ERROR", "APIError"),
])
def test_response_classification_no_retry(fast, plan, name, fn, status_s, reason):
    t = Fake(plan, script={1: fn})
    out, e = _run(fast, t)
    row = _done(out)[1]
    assert (row["completion_status"], row["invalid_reason"]) == (status_s, reason)
    assert len(t.sent) == 12 and all(x["retries"] == 0 for x in _done(out))
    assert e["per_signal"][1]["parsed_numeric_claims"] == 0


def test_timeout_charges_upper_and_continues(fast, plan, real_pre):
    t = Fake(plan, script={2: TimeoutError(f"timed out {FAKE_KEY}")})
    out, _ = _run(fast, t)
    row = _done(out)[2]
    upper = real_pre[3]["per_call"][2]["upper_usd"]
    assert row["error_class"] == "Timeout" and row["cost_usd"] is None and FAKE_KEY not in row["error_message"]
    assert row["spent_usd_after"] == pytest.approx(_done(out)[1]["spent_usd_after"] + upper, abs=1e-6)


# ------------------------------------------------------------------------------------------- budget
def test_budget_guard_stops_before_exceeding(fast, plan):
    big = {"input_tokens": 100_000, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 16_000,
           "output_tokens_details": {"reasoning_tokens": 15_000}, "total_tokens": 116_000}     # $1.64 per call
    t = Fake(plan, script={i: (lambda i, doc: (200, {}, api_body(atomic_text(doc), usage=big))) for i in range(12)})
    out, e = _run(fast, t)
    stops = [x for x in _rows(out) if x["row"] == "BUDGET_STOP"]
    assert len(stops) == 1 and len(t.sent) == stops[0]["call_index"] < 12
    assert stops[0]["spent_usd"] + stops[0]["next_upper_usd"] > 10.0
    assert all(x["spent_usd_after"] <= 10.0 for x in _done(out))
    assert e["decision"]["decision"] == "VOID"


def test_budget_guard_unknown_usage_counts_upper(fast, plan, real_pre):
    t = Fake(plan, script={i: TimeoutError("t") for i in range(12)})
    out, e = _run(fast, t)
    ups = [x["upper_usd"] for x in real_pre[3]["per_call"]]
    assert sum(ups) <= 10.0 and len(t.sent) == 12            # the frozen worst case fits: all 12 may be sent
    assert _done(out)[-1]["spent_usd_after"] == pytest.approx(sum(ups), abs=1e-5)
    assert e["decision"]["decision"] == "VOID"


def test_guard_function():
    assert od.guard_allows(9.0, 1.0) and not od.guard_allows(9.0, 1.01)


# ------------------------------------------------------------------------------------------- interruption / resume
def test_interrupt_finalizes_void_and_blocks_resume(fast, plan):
    t = Fake(plan, script={3: KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        _run(fast, t)
    out = fast / "runs" / RUN_ID
    assert v1.log_state(_rows(out))["interrupted_calls"] == [3]
    e = json.loads((out / r.EVAL_JSON).read_text(encoding="utf-8"))
    assert e["decision"]["decision"] == "VOID"
    assert "KeyboardInterrupt" in json.loads((out / r.MANIFEST).read_text(encoding="utf-8"))["aborted"]
    with pytest.raises(r.NotAuthorized):
        _auth(RUN_ID)                                            # same id: exists
    with pytest.raises(r.NotAuthorized, match="interrupted|model response"):
        _auth(RUN_B)                                             # any new id: blocked
    with pytest.raises(SystemExit, match="write-once"):
        r.do_finalize(RUN_ID, lock_root=fast)


def test_unfinalized_run_blocks_then_finalize_voids(fast, plan, real_pre):
    _, _, cfg, cost = copy.deepcopy(real_pre)
    auth = _auth(RUN_B)
    out = fast / "runs" / RUN_ID
    out.mkdir(parents=True)
    rows = r.execute(out, plan[:5], cfg, cost, Fake(plan), auth, ENV)   # crashed before finalize
    assert len(rows) == 5
    assert any("not finalized" in p for p in r.prior_run_problems(fast / "runs"))
    e = r.do_finalize(RUN_ID, lock_root=fast)
    assert e["decision"]["decision"] == "VOID" and "n_calls" in e["decision"]["identity_drift"]
    assert any("model response" in p for p in r.prior_run_problems(fast / "runs"))


def test_out_dir_and_raw_files_are_write_once(fast, plan, real_pre):
    _, _, cfg, cost = copy.deepcopy(real_pre)
    out = fast / "x"
    out.mkdir()
    r.execute(out, plan[:1], cfg, cost, Fake(plan), _auth(), ENV)
    with pytest.raises(FileExistsError):
        r.execute(out, plan[:1], cfg, cost, Fake(plan), _auth(), ENV)


def test_foreign_log_append_aborts(fast, plan):
    class Tamper(Fake):
        def send(self, url, headers, body, timeout_s):
            if len(self.sent) == 2:
                with (fast / "runs" / RUN_ID / r.CALL_LOG).open("a", encoding="utf-8") as f:
                    f.write('{"row": "DONE"}\n')
            return super().send(url, headers, body, timeout_s)
    with pytest.raises(RuntimeError, match="changed outside"):
        _run(fast, Tamper(plan))


# ------------------------------------------------------------------------------------------- run ids / resampling
def test_duplicate_run_id_and_no_resampling(fast, plan):
    _run(fast, Fake(plan))
    with pytest.raises(r.NotAuthorized, match="already exists"):
        _auth(RUN_ID)
    with pytest.raises(r.NotAuthorized, match="model response"):
        _auth(RUN_B)


def test_zero_output_run_allows_next_run_id(fast, plan):
    _, e = _run(fast, Fake(plan, script={0: lambda i, doc: err_body(401, "invalid_api_key")}))
    assert e["decision"]["decision"] == "VOID"
    assert r.prior_run_problems(fast / "runs") == []
    out, e2 = _run(fast, Fake(plan), run_id=RUN_B)
    assert e2["decision"]["decision"] == "PASS"


def test_tampered_prior_run_blocks(fast, plan):
    out, _ = _run(fast, Fake(plan, script={0: lambda i, doc: err_body(401, "invalid_api_key")}))
    (out / r.RAW_DIR / "S01.txt").write_text("x", encoding="utf-8")
    assert any("changed since finalization" in p for p in r.prior_run_problems(fast / "runs"))
    (fast / "runs" / "stray.txt").write_text("x", encoding="utf-8")
    assert any("unexpected file" in p for p in r.prior_run_problems(fast / "runs"))


def test_authorization_bound_to_run_id(fast, plan):
    auth = _auth(RUN_ID)
    (fast / "runs" / RUN_ID).mkdir(parents=True)                # someone took the id after authorization
    with pytest.raises(SystemExit, match="already exists"):
        r.do_run(auth, Fake(plan), env=ENV, lock_root=fast)


def test_runner_change_after_authorization_refused(fast, plan, monkeypatch):
    auth = _auth()
    monkeypatch.setattr(r, "runner_sha256", lambda: "f" * 64)
    t = Fake(plan)
    with pytest.raises(SystemExit, match="runner changed"):
        r.do_run(auth, t, env=ENV, lock_root=fast)
    assert t.sent == [] and not (fast / "runs" / RUN_ID).exists()


def test_missing_key_refused_before_sending(fast, plan):
    t = Fake(plan)
    with pytest.raises(SystemExit, match="api_key_present"):
        r.do_run(_auth(), t, env={}, lock_root=fast)
    assert t.sent == [] and not (fast / "runs" / RUN_ID).exists()


# ------------------------------------------------------------------------------------------- locks
@pytest.mark.parametrize("which", ["design", "run"])
def test_lock_contention_blocks_run(fast, plan, which):
    aupf = r.lock_module()
    name = r.DESIGN_LOCK if which == "design" else f"{RUN_ID}.run.lock"
    t = Fake(plan)
    with aupf.OwnershipLock(fast / name, run_id="other", mode="test"):
        with pytest.raises(aupf.RunLocked):
            r.do_run(_auth(), t, env=ENV, lock_root=fast)
    assert t.sent == [] and not (fast / "runs" / RUN_ID).exists()


def test_lock_contention_blocks_finalize(fast, plan, real_pre):
    aupf = r.lock_module()
    _, _, cfg, cost = copy.deepcopy(real_pre)
    auth = _auth()
    out = fast / "runs" / RUN_ID
    out.mkdir(parents=True)
    r.execute(out, plan[:2], cfg, cost, Fake(plan), auth, ENV)
    with aupf.OwnershipLock(fast / r.DESIGN_LOCK, run_id="live", mode="rc4-run"):
        with pytest.raises(aupf.RunLocked):
            r.do_finalize(RUN_ID, lock_root=fast)
    assert not (out / r.EVAL_JSON).exists()


def test_lock_names_are_rc4_specific():
    assert r.DESIGN_LOCK == "openai_rc4_atomic_claims_v1.run.lock" != v1.DESIGN_LOCK


# ------------------------------------------------------------------------------------------- verify / reproducibility
def test_verify_reproduces_and_detects_tampering(fast, plan, capsys):
    out, _ = _run(fast, Fake(plan))
    assert r.do_verify(RUN_ID) is True
    assert "evaluation_reproduces=True run_files_unchanged=True decision=PASS" in capsys.readouterr().out
    p = out / r.EVAL_MD
    p.write_text(p.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert r.do_verify(RUN_ID) is False
    raw = out / r.RAW_DIR / "S05.txt"
    raw.write_text(raw.read_text(encoding="utf-8").replace("instrument", "benchmark", 1), encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed on disk"):
        r.do_verify(RUN_ID)


def test_evaluation_is_deterministic(fast, plan, real_pre):
    out, e = _run(fast, Fake(plan))
    again = r.evaluate(out, r.load_log(out), plan, real_pre[2])
    assert bm._json(again) == (out / r.EVAL_JSON).read_text(encoding="utf-8") == bm._json(e)


def test_decision_uses_unmodified_amendment(fast, plan):
    _, e = _run(fast, Fake(plan))
    assert e["thresholds"] == {"primary": am.PRIMARY, "safety": am.SAFETY, "min_parsed": 24}
    assert e["observed_identity"] == e["frozen_identity"]


def test_report_only_metrics_do_not_gate(fast, plan):
    """All 12 claims at t = 0 bars of different keys -> distinct_t 1, still PASS (no t-distribution gate)."""
    def txt(doc):
        cl = [d.render_claim(s, k, 0, doc[s][59][k]) for s in rc3.SERIES for k in rc3.VALUE_KEYS]
        return json.dumps({"claims": cl})
    _, e = _run(fast, Fake(plan, text_fn=txt))
    assert e["rc4_report_only"]["distinct_t"] == 1 and e["decision"]["decision"] == "PASS"


# ------------------------------------------------------------------------------------------- prepare / integrity
def test_prepare_real_state_ready_and_writes_nothing():
    before = sorted(p.name for p in d.design_dir().iterdir())
    res = r.do_prepare("rc4-run_20990101T000000Z", ENV)
    assert res["ready"] is True and res["problems"] == [] and res["authorized"] is False
    assert res["config_sha256"] == cfg_sha() and res["runner_sha256"] == r.runner_sha256()
    assert res["owner_command"] == (f"python {r.SCRIPT_REL} run --run-id rc4-run_20990101T000000Z --config-sha256 "
                                    f"{cfg_sha()} --runner-sha256 {r.runner_sha256()} --authorized-by-owner")
    assert sorted(p.name for p in d.design_dir().iterdir()) == before
    assert not r.runs_root().exists()


def test_prepare_without_key_not_ready():
    res = r.do_prepare("rc4-run_20990101T000000Z", {})
    assert res["ready"] is False and "api_key_present" in res["problems"]


def test_network_blocked():
    with pytest.raises(bm.NetworkForbidden):
        socket.create_connection(("api.openai.com", 443))


def test_frozen_material_unchanged_by_fake_runs(fast, plan):
    before = r.snapshot()
    _run(fast, Fake(plan))
    assert r.snapshot() == before
    cfg = json.loads(r.config_path().read_text(encoding="utf-8"))
    assert d.frozen_refs() == cfg["frozen_refs_sha256"]


def test_v1_runner_not_modified_and_pinned():
    cfg = json.loads(r.config_path().read_text(encoding="utf-8"))
    assert r._sha((ROOT / r.V1_RUNNER_REL).read_bytes()) == cfg["frozen_refs_sha256"][f"script/{r.V1_RUNNER_REL}"] == \
        "9a850ea68ce115558e108ea1a979dab575e1e937cde8644c7597651befb444ef"


def test_runner_never_touches_ollama_or_other_runs():
    src = (ROOT / r.SCRIPT_REL).read_text(encoding="utf-8")
    for bad in ("ollama_runner.lock", "OllamaRunner", "keep_awake", "openai_only_benchmark_v1/runs"):
        assert bad not in src
    assert r.runs_root() == d.design_dir() / "runs"
