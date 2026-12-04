"""Offline tests for scripts/ai_utility_openai_run.py.

Every test runs with all sockets blocked (bm.no_network) and a fake transport; runs are written to tmp dirs only.
No API key is read: tests use a fake value in a private env dict, never os.environ.
"""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("auor_t", ROOT / "scripts" / "ai_utility_openai_run.py")
orr = importlib.util.module_from_spec(_spec)
sys.modules["auor_t"] = orr
_spec.loader.exec_module(orr)
od, bm, am, rc3 = orr.od, orr.bm, orr.am, orr.rc3

HAVE = (od.design_dir() / "openai_frozen_config.json").is_file()
pytestmark = pytest.mark.skipif(not HAVE, reason="OpenAI design not present")

FAKE_KEY = "sk-proj-FAKEKEYFORTESTS0123456789abcdef"
ENV = {"OPENAI_API_KEY": FAKE_KEY}
RUN_ID = "openai-run_20990101T000000Z"
USAGE = {"input_tokens": 9000, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 3000,
         "output_tokens_details": {"reasoning_tokens": 2000}, "total_tokens": 12000}


@pytest.fixture(autouse=True)
def offline():
    with bm.no_network():
        yield


@pytest.fixture(scope="module")
def plan():
    with bm.no_network():
        return bm.frozen_plan()[0]


def good_text(doc: dict, k: int = 3) -> str:
    return json.dumps({"claims": [
        {"claim": f"The instrument close at t = {t} was {doc['instrument'][t + 59]['c']}.",
         "evidence_refs": [f"/instrument/{t + 59}/c"], "claim_type": "OBSERVATION", "uncertainty": "LOW"}
        for t in range(-k, 0)]})


def api_body(text: str | None, *, model="gpt-6.2-astra", status="completed", usage=None, incomplete=None,
             refusal=None, **extra) -> str:
    content = []
    if text is not None:
        content.append({"type": "output_text", "text": text, "annotations": []})
    if refusal is not None:
        content.append({"type": "refusal", "refusal": refusal})
    output = [{"type": "reasoning", "id": "rs_1", "summary": []}]
    if content:
        output.append({"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                       "content": content})
    obj = {"id": "resp_1", "object": "response", "model": model, "status": status,
           "incomplete_details": incomplete, "output": output, "max_output_tokens": 16000,
           "reasoning": {"effort": "low", "summary": None}, "store": False,
           "usage": USAGE if usage is None else usage, **extra}
    return json.dumps(obj)


class FakeTransport(orr.Transport):
    def __init__(self, plan, script=None):
        self.docs = [p["doc"] for p in plan]
        self.sent, self.script = [], script or {}

    def send(self, url, headers, body, timeout_s):
        i = len(self.sent)
        self.sent.append({"url": url, "headers": dict(headers), "body": json.loads(body), "raw": body,
                          "timeout": timeout_s})
        s = self.script.get(i)
        if isinstance(s, BaseException):
            raise s
        if callable(s):
            return s(i, self.docs[i])
        return 200, {"x-request-id": f"req_{i}"}, api_body(good_text(self.docs[i]))


def cfg_sha():
    return orr._sha(orr.config_path().read_bytes())


def _auth(run_id=RUN_ID):
    return orr.authorize(True, cfg_sha(), run_id, orr.runner_sha256())


def _run(tmp_path, monkeypatch, transport, env=ENV):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    return orr.do_run(_auth(), transport, run_id=RUN_ID, env=env, lock_root=tmp_path)


def _done(out):
    return {r["signal_id"]: r for r in orr.load_log(out) if r["row"] == "DONE"}


# ------------------------------------------------------------------------------------------- authorization gate
def test_cannot_run_without_explicit_authorization(monkeypatch, tmp_path):
    with pytest.raises(orr.NotAuthorized):
        orr.authorize(False, cfg_sha())
    with pytest.raises(orr.NotAuthorized):
        orr.authorize(True, "0" * 64)
    with pytest.raises(orr.NotAuthorized):
        orr.Authorization(object(), "x")
    with pytest.raises(orr.NotAuthorized):
        orr.execute(tmp_path, [], {}, {}, orr.Transport(), auth="yes")
    with pytest.raises(orr.NotAuthorized):
        orr.do_run("yes", orr.Transport())
    with pytest.raises(orr.NotAuthorized):
        orr.HttpxTransport()                                   # real transport refuses under pytest
    for argv in (["x", "run"], ["x", "run", "--config-sha256", cfg_sha()]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit, match="REFUSED"):
            orr.main()


def test_default_command_is_offline_preflight(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["x"])
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(SystemExit) as ex:
        orr.main()
    assert ex.value.code == 0
    out = capsys.readouterr().out
    assert "offline_preflight_ok=True" in out and "api_key_present=False" in out and "network_used=False" in out


def test_preflight_key_presence_only():
    c, *_ = orr.preflight({})
    assert orr.preflight_failures(c, need_key=False) == []
    assert orr.preflight_failures(c, need_key=True) == ["api_key_present"]
    c2, *_ = orr.preflight(ENV)
    assert c2["api_key_present"] is True and FAKE_KEY not in json.dumps(c2)


def test_missing_key_stops_before_anything(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan)
    with pytest.raises(SystemExit, match="api_key_present"):
        _run(tmp_path, monkeypatch, t, env={})
    assert t.sent == [] and not (tmp_path / "runs").exists()


# ------------------------------------------------------------------------------------------- request construction
def test_request_construction_and_hashes(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan)
    out, e = _run(tmp_path, monkeypatch, t)
    cfg, _ = orr.load_frozen()
    assert len(t.sent) == 12
    for i, (s, p) in enumerate(zip(t.sent, plan)):
        assert s["url"] == "https://api.openai.com/v1/responses" and s["timeout"] == 900
        assert s["headers"] == {"authorization": f"Bearer {FAKE_KEY}", "content-type": "application/json"}
        b = s["body"]
        assert b == {"model": "gpt-6.2-astra", "input": [{"role": "user", "content": p["request"]}],
                     "max_output_tokens": 16000, "reasoning": {"effort": "low"}, "store": False}
        assert orr.ev.sha256_text(b["input"][0]["content"]) == cfg["selection"]["rc3_request_sha256"][i]
    rows = orr.load_log(out)
    inflight = [r for r in rows if r["row"] == "IN_FLIGHT"]
    assert [r["body_sha256"] for r in inflight] == [orr._sha(s["raw"]) for s in t.sent]
    assert [r["request_sha256"] for r in _done(out).values()] == cfg["selection"]["rc3_request_sha256"]


def test_tampered_request_aborts_before_sending(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    cfg, cost = orr.load_frozen()
    bad = [dict(p) for p in plan]
    bad[0]["request"] += " "
    t = FakeTransport(plan)
    out = tmp_path / "r"
    out.mkdir()
    with pytest.raises(RuntimeError, match="frozen hash"):
        orr.execute(out, bad, cfg, cost, t, _auth(), ENV)
    assert t.sent == []


def test_httpx_request_is_exactly_the_frozen_request_without_retries(plan):
    import httpx
    cfg, _ = orr.load_frozen()
    body = json.dumps(orr.build_body(cfg, plan[0]["request"]), ensure_ascii=False).encode("utf-8")
    client = orr.HttpxTransport.make_client()
    try:
        req = orr.HttpxTransport.build_request(client, cfg["request_template"]["url"],
                                               orr.real_headers(cfg, ENV), body, 900)
        assert req.method == "POST" and str(req.url) == "https://api.openai.com/v1/responses"
        assert req.read() == body
        h = {k.lower() for k in req.headers}
        assert h - {"authorization", "content-type"} <= {"host", "accept", "accept-encoding", "connection",
                                                         "user-agent", "content-length"}
        assert req.extensions["timeout"] == {"connect": 900, "read": 900, "write": 900, "pool": 900}
        assert client.follow_redirects is False and client._transport._pool._retries == 0
        assert isinstance(client._transport, httpx.HTTPTransport)
    finally:
        client.close()


# ------------------------------------------------------------------------------------------- finalize + evaluator
def test_clean_run_passes_and_is_write_once(tmp_path, monkeypatch, plan):
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan))
    assert e["decision"]["decision"] == "PASS" and e["aggregate"]["parsed_numeric_claims"] == 36
    assert e["aggregate"]["t_pointer_consistency"]["correct"] == 36
    assert e["additional"]["contradicting_claims"] == 0
    assert e["usage_totals"]["reasoning_tokens"] == 24000
    for n in orr.RESULT_FILES:
        assert (out / n).is_file()
    assert orr.do_verify(RUN_ID)
    with pytest.raises(SystemExit, match="write-once"):
        orr.finalize(out, RUN_ID, plan, orr.load_frozen()[0], orr.snapshot(), None)
    with pytest.raises(orr.NotAuthorized, match="already exists"):     # same run id is never re-executed
        _run(tmp_path, monkeypatch, FakeTransport(plan))
    integ = json.loads((out / "openai_integrity_report.json").read_text(encoding="utf-8"))
    assert all(integ[k] for k in ("protected_unchanged", "design_unchanged", "prior_designs_unchanged",
                                  "rc3_design_and_void_run_unchanged"))


def test_raw_file_tamper_detected(tmp_path, monkeypatch, plan):
    out, _ = _run(tmp_path, monkeypatch, FakeTransport(plan))
    f = out / orr.RAW_DIR / "S04.txt"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed on disk"):
        orr.do_verify(RUN_ID)


# ------------------------------------------------------------------------------------------- identity
@pytest.mark.parametrize("model,ok", [("gpt-6.2-astra", True), ("gpt-6.2-astra-2026-11-20", True),
                                      ("gpt-6.2-sol", False), ("gpt-6.2-astra-mini", False), ("", False)])
def test_identity_rule_unit(model, ok):
    p = orr.parse_response(200, api_body("{}", model=model))
    assert orr.identity_check(p, None)["ok"] is ok


def test_first_call_wrong_model_stops_after_one_call(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan, {0: lambda i, d: (200, {}, api_body(good_text(d), model="gpt-6.2-sol"))})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 1 and e["decision"]["decision"] == "VOID"
    stop = [r for r in orr.load_log(out) if r["row"] == "EARLY_STOP"]
    assert stop[0]["reason"] == "IDENTITY_FAILED" and stop[0]["call_index"] == 0


@pytest.mark.parametrize("kind", ["changes", "fast_tier", "effort_echo", "cap_echo"])
def test_later_identity_failure_stops_and_voids(tmp_path, monkeypatch, plan, kind):
    def resp(i, d):
        kw = {"changes": {"model": "gpt-6.2-astra-2026-11-20"}, "fast_tier": {"service_tier": "priority"},
              "effort_echo": {"reasoning": {"effort": "medium"}}, "cap_echo": {"max_output_tokens": 25000}}[kind]
        body = json.loads(api_body(good_text(d)))
        body.update(kw)
        return 200, {}, json.dumps(body)
    t = FakeTransport(plan, {4: resp})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 5 and e["decision"]["decision"] == "VOID"
    assert _done(out)["S05"]["identity"]["ok"] is False


def test_first_call_http_400_stops_run_void(tmp_path, monkeypatch, plan):
    err = json.dumps({"error": {"message": "Unsupported value: 'low' is not supported with this model.",
                                "type": "invalid_request_error", "param": "reasoning.effort",
                                "code": "unsupported_value"}})
    t = FakeTransport(plan, {0: lambda i, d: (400, {"x-request-id": "req_x"}, err)})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 1 and e["decision"]["decision"] == "VOID"
    row = _done(out)["S01"]
    assert row["error_class"] == "APIError" and "unsupported_value" in row["error_message"]
    assert row["request_id"] == "req_x" and row["http_status"] == 400
    assert [r["reason"] for r in orr.load_log(out) if r["row"] == "EARLY_STOP"] == ["FIRST_CALL_HTTP_400"]
    assert t.sent[0]["body"]["reasoning"] == {"effort": "low"}         # never substituted


# ------------------------------------------------------------------------------------------- parsing / validation
def test_response_classes_strict_no_retry(tmp_path, monkeypatch, plan):
    script = {
        1: lambda i, d: (200, {}, "not json"),                                                   # malformed
        2: lambda i, d: (200, {}, json.dumps({"model": "gpt-6.2-astra", "status": "completed"})),  # no output
        3: lambda i, d: (500, {}, json.dumps({"error": {"type": "server_error", "message": "boom"}})),
        4: lambda i, d: (200, {}, api_body(good_text(d)[:50], status="incomplete",
                                           incomplete={"reason": "max_output_tokens"})),       # truncated
        5: lambda i, d: (200, {}, api_body(None, refusal="I can't help with that.")),         # refusal
        6: lambda i, d: (200, {}, api_body("```json\n" + good_text(d) + "\n```")),             # fenced: no repair
        7: lambda i, d: (200, {}, api_body(None, usage={})),                                    # no text / usage
        8: lambda i, d: (200, {}, api_body(good_text(d), status="incomplete",
                                           incomplete={"reason": "content_filter"})),
    }
    t = FakeTransport(plan, script)
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 12
    d = _done(out)
    assert d["S01"]["completion_status"] == "VALID"
    assert d["S02"]["error_class"] == "MALFORMED_RESPONSE" and d["S03"]["error_class"] == "MALFORMED_RESPONSE"
    assert d["S04"]["error_class"] == "APIError" and "server_error" in d["S04"]["error_message"]
    assert d["S05"]["completion_status"] == "INVALID" and d["S05"]["invalid_reason"] == \
        "STATUS_incomplete:max_output_tokens"
    assert d["S06"]["invalid_reason"] == "REFUSAL" and d["S06"]["refusal"].startswith("I can't")
    assert d["S07"]["completion_status"] == "INVALID" and d["S07"]["invalid_reason"] == "NOT_JSON"
    assert d["S08"]["invalid_reason"] == "NO_TEXT" and d["S08"]["cost_usd"] is None
    assert d["S09"]["invalid_reason"] == "STATUS_incomplete:content_filter"
    per = {s["signal_id"]: s for s in e["per_signal"]}
    for s in ("S05", "S06", "S07", "S09"):
        assert per[s]["claims"] == []                       # invalid responses contribute no claims
    assert e["aggregate"]["schema_invalid_responses"] == 8
    assert all(r["retries"] == 0 for r in d.values())


def test_parse_response_unit():
    p = orr.parse_response(200, api_body("{}"))
    assert p["text"] == "{}" and p["usage"] == {"input_tokens": 9000, "cached_tokens": 0, "output_tokens": 3000,
                                                 "reasoning_tokens": 2000, "total_tokens": 12000}
    assert p["output_types"] == ["reasoning", "message"] and p["returned_model"] == "gpt-6.2-astra"
    two = json.loads(api_body("ab"))
    two["output"][1]["content"].append({"type": "output_text", "text": "cd"})
    assert orr.parse_response(200, json.dumps(two))["text"] == "abcd"         # concatenated in order, no strip
    assert orr.parse_response(200, None)["parse_error"] == "MALFORMED_RESPONSE"
    bad = json.loads(api_body("x"))
    bad["output"][1]["content"][0]["text"] = 5
    assert orr.parse_response(200, json.dumps(bad))["parse_error"] == "MALFORMED_RESPONSE"


# ------------------------------------------------------------------------------------------- errors, no retry
def test_timeout_and_connection_errors_recorded_not_retried(tmp_path, monkeypatch, plan):
    import httpx
    script = {2: httpx.ReadTimeout("read timed out"), 3: httpx.ConnectError("refused"), 4: TimeoutError("t"),
              5: ConnectionResetError("reset")}
    t = FakeTransport(plan, script)
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 12
    d = _done(out)
    assert [d[s]["error_class"] for s in ("S03", "S04", "S05", "S06")] == \
        ["Timeout", "ConnectionError", "Timeout", "ConnectionError"]
    up = {x["signal_id"]: x["upper_usd"] for x in orr.load_frozen()[1]["per_call"]}
    for s in ("S03", "S04", "S05", "S06"):
        assert d[s]["raw_sha256"] is None and d[s]["cost_basis"].startswith("unknown")
    per = (9000 * 8 + 3000 * 40) / 1e6
    assert d["S12"]["spent_usd_after"] == pytest.approx(8 * per + sum(up[s] for s in ("S03", "S04", "S05", "S06")),
                                                        abs=1e-5)
    assert e["observed_identity"]["n_calls"] == 12


def test_no_retry_loops_in_runner():
    tree = ast.parse((ROOT / orr.SCRIPT_REL).read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.While)]
    src = (ROOT / orr.SCRIPT_REL).read_text(encoding="utf-8")
    assert "retries=0" in src and "follow_redirects=False" in src
    for k in ('"temperature"', '"tools"', '"background": True', '"stream": True', '"text": {"format"'):
        assert k not in src


# ------------------------------------------------------------------------------------------- cost + budget
def test_cost_accounting():
    assert orr.call_cost_usd({"input_tokens": 100_000, "output_tokens": 0}) == pytest.approx(0.8)
    assert orr.call_cost_usd({"input_tokens": 10_000, "output_tokens": 16_000}) == pytest.approx(0.72)
    assert orr.call_cost_usd({"input_tokens": 100_000, "cached_tokens": 100_000, "output_tokens": 0}) == \
        pytest.approx(0.04)
    assert orr.call_cost_usd({"input_tokens": 300_000, "output_tokens": 0}) == pytest.approx(4.8)   # long context
    assert orr.call_cost_usd({"input_tokens": None, "output_tokens": 5}) is None
    assert orr.call_cost_usd({"input_tokens": True, "output_tokens": 5}) is None


def test_spent_accumulates_from_usage_incl_reasoning(tmp_path, monkeypatch, plan):
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan))
    per = (9000 * 8 + 3000 * 40) / 1e6                     # reasoning tokens are inside output_tokens
    d = list(_done(out).values())
    assert all(r["cost_usd"] == pytest.approx(per) for r in d)
    assert d[-1]["spent_usd_after"] == pytest.approx(12 * per) == e["cost_usd_total_known"]


def test_budget_guard_before_every_request(tmp_path, monkeypatch, plan):
    real = orr.load_frozen

    def pricey():
        cfg, cost = real()
        return cfg, {**cost, "per_call": [{**x, "upper_usd": 4.0} for x in cost["per_call"]]}
    monkeypatch.setattr(orr, "load_frozen", pricey)
    t = FakeTransport(plan, {i: (lambda i, d: (200, {}, api_body(good_text(d), usage={}))) for i in range(12)})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 2                                # 0+4, 4+4 ok; 8+4 > 10 -> stop before call 3
    stop = [r for r in orr.load_log(out) if r["row"] == "BUDGET_STOP"]
    assert len(stop) == 1 and stop[0]["call_index"] == 2 and stop[0]["spent_usd"] == pytest.approx(8.0)
    assert e["decision"]["decision"] == "VOID"


def test_guard_checked_before_each_send(tmp_path, monkeypatch, plan):
    calls = []
    real = orr.od.guard_allows

    def spy(spent, nxt, *a):
        calls.append((len(t.sent), round(spent, 6)))
        return real(spent, nxt, *a)
    t = FakeTransport(plan)
    monkeypatch.setattr(orr.od, "guard_allows", spy)
    _run(tmp_path, monkeypatch, t)
    assert [c[0] for c in calls] == list(range(12))       # one guard check immediately before each send


# ------------------------------------------------------------------------------------------- secrets
def test_api_key_never_logged_or_persisted(tmp_path, monkeypatch, plan):
    script = {0: lambda i, d: (200, {}, api_body(good_text(d)).replace("resp_1", f"resp_{FAKE_KEY}")),
              1: RuntimeError(f"auth failed for Bearer {FAKE_KEY}"),
              2: lambda i, d: (401, {}, json.dumps({"error": {"type": "invalid_request_error",
                                                              "message": f"Incorrect API key {FAKE_KEY}"}}))}
    out, _ = _run(tmp_path, monkeypatch, FakeTransport(plan, script))
    for f in out.rglob("*"):
        if f.is_file():
            assert FAKE_KEY not in f.read_text(encoding="utf-8"), f
    d = list(_done(out).values())
    assert all(r["headers_sent"]["authorization"] == "Bearer <$OPENAI_API_KEY>" for r in d)
    assert d[0]["raw_redacted"] is True and bm.REDACTED in d[1]["error_message"]


# ------------------------------------------------------------------------------------------- interruption / log
def test_interrupted_call_detected_never_resumed(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan, {3: KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, monkeypatch, t)
    out = tmp_path / "runs" / RUN_ID
    rows = orr.load_log(out)
    assert [r["row"] for r in rows] == ["IN_FLIGHT", "DONE"] * 3 + ["IN_FLIGHT"]
    assert orr.log_state(rows)["interrupted_calls"] == [3]
    assert not any((out / n).exists() for n in orr.RESULT_FILES)
    with pytest.raises(orr.NotAuthorized, match="already exists"):
        _run(tmp_path, monkeypatch, FakeTransport(plan))
    with pytest.raises(orr.NotAuthorized, match="not finalized"):     # nor any new id while one is unfinalized
        _auth("openai-run_20990101T000001Z")
    e = orr.do_finalize(RUN_ID)
    assert e["decision"]["decision"] == "VOID" and len(t.sent) == 4
    assert orr.do_verify(RUN_ID)


def test_call_log_tamper_aborts(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    cfg, cost = orr.load_frozen()
    out = tmp_path / "r"
    out.mkdir()

    def tamper(i, d):
        with (out / orr.CALL_LOG).open("a", encoding="utf-8") as f:
            f.write("{}\n")
        return 200, {}, api_body(good_text(d))
    with pytest.raises(RuntimeError, match="outside this runner"):
        orr.execute(out, plan, cfg, cost, FakeTransport(plan, {0: tamper}), _auth(), ENV)


# ------------------------------------------------------------------------------------------- isolation
def test_runner_has_no_ollama_code():
    src = (ROOT / orr.SCRIPT_REL).read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"OllamaRunner", "loopback_probe", "keep_awake", "runner_locks"}
    assert "11434" not in src


def _real_runs_hashes() -> dict:
    root = od.design_dir() / orr.RUNS_DIR
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): orr._sha(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def test_frozen_artifacts_untouched_by_tests(tmp_path, monkeypatch, plan):
    before, runs_before = orr.snapshot(), _real_runs_hashes()
    _run(tmp_path, monkeypatch, FakeTransport(plan))
    assert orr.snapshot() == before
    assert _real_runs_hashes() == runs_before          # tests write to tmp only; the real runs/ is never touched


# ------------------------------------------------------------------------------------------- auth fail-fast
EXPIRED = json.dumps({"error": {"message": "Your API key has expired. Create a new API key to continue.",
                                "type": "invalid_request_error", "param": None, "code": "expired_secret_key"}})
FORBIDDEN = json.dumps({"error": {"message": "You are not allowed to access this model.",
                                  "type": "invalid_request_error", "param": None, "code": "model_not_permitted"}})


@pytest.mark.parametrize("status,body,code", [(401, EXPIRED, "expired_secret_key"),
                                              (403, FORBIDDEN, "model_not_permitted")])
def test_first_call_auth_failure_stops_after_one_request(tmp_path, monkeypatch, plan, status, body, code):
    t = FakeTransport(plan, {0: lambda i, d: (status, {"x-request-id": "req_auth"}, body)})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 1                                          # nothing after the auth failure
    rows = orr.load_log(out)
    assert [r["signal_id"] for r in rows if r["row"] in ("IN_FLIGHT", "DONE")] == ["S01", "S01"]
    assert sorted(p.name for p in (out / orr.RAW_DIR).iterdir()) == ["S01.txt"]
    stop = [r for r in rows if r["row"] == "EARLY_STOP"]
    assert len(stop) == 1 and stop[0]["reason"] == f"AUTH_FAILED_HTTP_{status}" and stop[0]["call_index"] == 0
    assert stop[0]["http_status"] == status and stop[0]["error_class"] == "APIError"
    row = _done(out)["S01"]
    assert row["http_status"] == status and row["request_id"] == "req_auth" and row["retries"] == 0
    assert row["error_message"] == f"invalid_request_error ({code}): " + json.loads(body)["error"]["message"]
    assert stop[0]["error_message"] == row["error_message"]          # exact sanitized error, recorded twice
    assert row["identity"] == {"ok": None} and row["returned_model"] is None
    assert e["decision"]["decision"] == "VOID" and e["observed_identity"]["model_id"] == "NO_RESPONSE"
    assert e["log_state"]["early_stop"][0]["reason"] == f"AUTH_FAILED_HTTP_{status}"


@pytest.mark.parametrize("status", [401, 403])
def test_later_auth_failure_sends_no_further_signals(tmp_path, monkeypatch, plan, status):
    t = FakeTransport(plan, {3: lambda i, d: (status, {}, EXPIRED)})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 4                                          # S01-S03 ok, S04 auth fail, S05-S12 never sent
    assert [r["signal_id"] for r in orr.load_log(out) if r["row"] == "DONE"] == ["S01", "S02", "S03", "S04"]
    assert [r["reason"] for r in orr.load_log(out) if r["row"] == "EARLY_STOP"] == [f"AUTH_FAILED_HTTP_{status}"]
    assert e["decision"]["decision"] == "VOID"


def test_auth_failure_with_non_json_body_still_stops(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan, {0: lambda i, d: (401, {}, "<html>401 Unauthorized</html>")})
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 1
    stop = [r for r in orr.load_log(out) if r["row"] == "EARLY_STOP"][0]
    assert stop["reason"] == "AUTH_FAILED_HTTP_401" and stop["error_class"] == "MALFORMED_RESPONSE"
    assert e["observed_identity"]["model_id"] == "NO_RESPONSE" and e["decision"]["decision"] == "VOID"


def test_auth_failure_error_is_sanitized(tmp_path, monkeypatch, plan):
    leaky = json.dumps({"error": {"message": f"Incorrect API key provided: {FAKE_KEY}.",
                                  "type": "invalid_request_error", "code": "invalid_api_key"}})
    t = FakeTransport(plan, {0: lambda i, d: (401, {}, leaky)})
    out, _ = _run(tmp_path, monkeypatch, t)
    for p in out.rglob("*"):
        if p.is_file():
            assert FAKE_KEY not in p.read_text(encoding="utf-8")
    stop = [r for r in orr.load_log(out) if r["row"] == "EARLY_STOP"][0]
    assert "invalid_api_key" in stop["error_message"] and bm.REDACTED in stop["error_message"]


def test_auth_failure_budget_accounting(tmp_path, monkeypatch, plan):
    """Unknown usage on an auth failure is charged at the call's upper bound (worst case), as before."""
    t = FakeTransport(plan, {0: lambda i, d: (401, {}, EXPIRED)})
    out, e = _run(tmp_path, monkeypatch, t)
    _, _, _, cost = orr.preflight(ENV)
    upper0 = {x["request_sha256"]: x["upper_usd"] for x in cost["per_call"]}[plan[0]["request_sha256"]]
    row = _done(out)["S01"]
    assert row["cost_usd"] is None and row["cost_basis"].startswith("unknown")
    assert row["spent_usd_after"] == round(upper0, 6)
    assert e["calls_with_unknown_cost"] == 1 and e["cost_usd_total_known"] == 0


def test_other_errors_do_not_trigger_auth_stop(tmp_path, monkeypatch, plan):
    """429/500 keep the existing record-and-continue behaviour; only 401/403 (and first-call 400) stop."""
    t = FakeTransport(plan, {0: lambda i, d: (429, {}, json.dumps({"error": {"type": "rate_limit", "message": "x"}})),
                             1: lambda i, d: (500, {}, json.dumps({"error": {"type": "server_error"}}))})
    out, _ = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 12 and not [r for r in orr.load_log(out) if r["row"] == "EARLY_STOP"]


# ------------------------------------------------------------------------------------------- strict model identity
def _row(error_class=None, model="gpt-6.2-astra", ok=True, status=200):
    return {"error_class": error_class, "returned_model": model, "identity": {"ok": ok}, "http_status": status,
            "signal_id": "S01", "request_sha256": "x", "retries": 0, "repairs": 0, "re_prompts": 0,
            "settings": {}}


def _fi():
    return json.loads(orr.config_path().read_text(encoding="utf-8"))["frozen_identity"]


def test_identity_never_defaults_to_requested_model_without_response():
    fi = _fi()
    for done in ([], [_row("APIError", None, None, 401)] * 12, [_row("APIError", None, None, 403)]):
        oi = orr.observed_identity(done, fi)
        assert oi["model_id"] == "NO_RESPONSE" != fi["model_id"]
        assert am.identity_drift(oi, fi)                                 # -> VOID, never a pass


def test_missing_response_model_cannot_pass_identity():
    body = json.loads(api_body("{}"))
    del body["model"]
    p = orr.parse_response(200, json.dumps(body))
    assert p["returned_model"] is None and orr.identity_check(p, None)["ok"] is False
    fi = _fi()
    # even a forged row claiming no error but carrying no model (or a non-200) cannot pass
    for r in (_row(model=None, ok=True), _row(model="", ok=True), _row(ok=None), _row(status=401)):
        oi = orr.observed_identity([r], fi)
        assert oi["model_id"] != fi["model_id"]


@pytest.mark.parametrize("status,text", [(401, EXPIRED), (403, FORBIDDEN), (500, "{}"), (None, None),
                                         (200, "not json")])
def test_identity_check_rejects_unsuccessful_responses(status, text):
    assert orr.identity_check(orr.parse_response(status, text), None)["ok"] is False


def test_successful_valid_response_passes_identity(tmp_path, monkeypatch, plan):
    p = orr.parse_response(200, api_body("{}"))
    assert orr.identity_check(p, None)["ok"] is True
    oi = orr.observed_identity([_row()], _fi())
    assert oi["model_id"] == _fi()["model_id"]
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan))
    assert e["observed_identity"]["model_id"] == _fi()["model_id"] and e["decision"]["identity_drift"] == []


def test_mixed_answered_and_failed_keeps_strict_rule():
    fi = _fi()
    assert orr.observed_identity([_row(), _row("Timeout", None, None, None)], fi)["model_id"] == fi["model_id"]
    assert orr.observed_identity([_row(), _row(ok=False)], fi)["model_id"] != fi["model_id"]


# ------------------------------------------------------------------------------------------- finalized run
PREV_RUN = "openai-run_20261204T125438Z"
PREV_DIR = od.design_dir() / orr.RUNS_DIR / PREV_RUN


@pytest.mark.skipif(not PREV_DIR.is_dir(), reason="finalized run not present on this machine")
def test_previous_finalized_run_verifies_and_is_byte_identical(capsys):
    before = _real_runs_hashes()
    assert orr.do_verify(PREV_RUN) is True                          # reproduces under the rule it was finalized with
    out = capsys.readouterr().out
    assert "evaluation_reproduces=True" in out and "run_files_unchanged=True" in out
    assert "decision=INCONCLUSIVE" in out and "hardened_decision=VOID" in out   # stored result kept; never a PASS
    assert _real_runs_hashes() == before


# ------------------------------------------------------------------------------------------- second run authorization
RUN_B = "openai-run_20990101T000100Z"


def _tree(d: Path) -> dict:
    return {p.relative_to(d).as_posix(): orr._sha(p.read_bytes()) for p in sorted(d.rglob("*")) if p.is_file()}


def _no_response_run(tmp_path, monkeypatch, plan):
    """A finalized run like openai-run_20261204T125438Z: auth failure, zero model responses."""
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan, {0: lambda i, d: (401, {}, EXPIRED)}))
    assert e["decision"]["decision"] == "VOID"
    return out


def test_authorization_requires_every_binding(tmp_path, monkeypatch):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    rs, cs = orr.runner_sha256(), cfg_sha()
    for args, msg in [((False, cs, RUN_ID, rs), "authorized-by-owner"),
                      ((True, None, RUN_ID, rs), "config-sha256"), ((True, "0" * 64, RUN_ID, rs), "config-sha256"),
                      ((True, cs.upper(), RUN_ID, rs), "config-sha256"),
                      ((True, cs, RUN_ID, None), "runner-sha256"), ((True, cs, RUN_ID, "0" * 64), "runner-sha256"),
                      ((True, cs, None, rs), "must match"), ((True, cs, "openai-run_TEST", rs), "must match"),
                      ((True, cs, "../" + RUN_ID, rs), "must match"),
                      ((True, cs, RUN_ID + "/../x", rs), "must match")]:
        with pytest.raises(orr.NotAuthorized, match=msg):
            orr.authorize(*args)
    a = orr.authorize(True, cs, RUN_ID, rs)
    assert (a.run_id, a.config_sha256, a.runner_sha256) == (RUN_ID, cs, rs)
    assert not (tmp_path / "runs").exists()                              # authorizing writes nothing


def test_legacy_runner_version_cannot_be_authorized(tmp_path, monkeypatch):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    legacy = next(iter(orr.LEGACY_IDENTITY_RUNNER_SHA256))
    monkeypatch.setattr(orr, "runner_sha256", lambda: legacy)
    with pytest.raises(orr.NotAuthorized, match="predates"):
        orr.authorize(True, cfg_sha(), RUN_ID, legacy)
    assert orr.runner_sha256.__module__ and legacy != orr._sha((ROOT / orr.SCRIPT_REL).read_bytes())


def test_second_unique_run_after_no_response_run(tmp_path, monkeypatch, plan):
    a = _no_response_run(tmp_path, monkeypatch, plan)
    before = _tree(a)
    t = FakeTransport(plan)
    out, e = orr.do_run(_auth(RUN_B), t, env=ENV, lock_root=tmp_path)
    assert out.name == RUN_B and len(t.sent) == 12 and e["decision"]["decision"] == "PASS"
    assert e["observed_identity"]["model_id"] == "gpt-6.2-astra"
    m = json.loads((out / "openai_run_manifest.json").read_text(encoding="utf-8"))
    assert m["prior_runs"] == [RUN_ID] and m["authorization_run_id"] == RUN_B
    assert m["authorization_runner_sha256"] == m["scripts_sha256"][orr.SCRIPT_REL] == orr.runner_sha256()
    assert m["authorization_config_sha256"] == cfg_sha()
    assert _tree(a) == before and orr.do_verify(RUN_ID) and orr.do_verify(RUN_B)   # first run untouched


def test_duplicate_run_id_refused_even_after_authorization(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    auth = _auth()
    (tmp_path / "runs" / RUN_ID).mkdir(parents=True)                     # appears between authorize and run
    t = FakeTransport(plan)
    with pytest.raises(SystemExit, match="already exists"):
        orr.do_run(auth, t, env=ENV, lock_root=tmp_path)
    assert t.sent == [] and list((tmp_path / "runs" / RUN_ID).iterdir()) == []


def test_authorization_is_bound_to_one_run_id(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    t = FakeTransport(plan)
    with pytest.raises(orr.NotAuthorized, match="covers run id"):
        orr.do_run(_auth(), t, run_id=RUN_B, env=ENV, lock_root=tmp_path)
    with pytest.raises(orr.NotAuthorized, match="run-id-bound"):
        orr.do_run(orr.Authorization(orr._GATE, cfg_sha()), t, env=ENV, lock_root=tmp_path)
    assert t.sent == [] and not (tmp_path / "runs").exists()


def test_runner_changed_after_authorization_refused(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    auth = _auth()
    monkeypatch.setattr(orr, "runner_sha256", lambda: "f" * 64)
    t = FakeTransport(plan)
    with pytest.raises(SystemExit, match="runner changed"):
        orr.do_run(auth, t, env=ENV, lock_root=tmp_path)
    assert t.sent == []


def test_no_further_run_once_model_output_observed(tmp_path, monkeypatch, plan):
    _run(tmp_path, monkeypatch, FakeTransport(plan))                       # a run with data (12 responses)
    with pytest.raises(orr.NotAuthorized, match="model response"):
        _auth(RUN_B)
    with pytest.raises(orr.NotAuthorized, match="model response"):       # even one response is data
        tmp2 = tmp_path / "b"
        tmp2.mkdir()
        _run(tmp2, monkeypatch, FakeTransport(plan, {1: lambda i, d: (401, {}, EXPIRED)}))
        _auth(RUN_B)


def test_tampered_or_unexpected_prior_run_blocks_new_run(tmp_path, monkeypatch, plan):
    a = _no_response_run(tmp_path, monkeypatch, plan)
    _auth(RUN_B)                                                          # baseline: allowed
    (a / "openai_evaluation.md").write_text("edited", encoding="utf-8")
    with pytest.raises(orr.NotAuthorized, match="changed since finalization"):
        _auth(RUN_B)
    (tmp_path / "runs" / "stray.txt").write_text("x", encoding="utf-8")
    with pytest.raises(orr.NotAuthorized, match="unexpected file"):
        _auth(RUN_B)


def test_budget_guard_still_enforced_on_second_run(tmp_path, monkeypatch, plan):
    _no_response_run(tmp_path, monkeypatch, plan)
    real = orr.load_frozen

    def pricey():
        cfg, cost = real()
        return cfg, {**cost, "per_call": [{**x, "upper_usd": 4.0} for x in cost["per_call"]]}
    monkeypatch.setattr(orr, "load_frozen", pricey)
    t = FakeTransport(plan, {i: (lambda i, d: (200, {}, api_body(good_text(d), usage={}))) for i in range(12)})
    out, e = orr.do_run(_auth(RUN_B), t, env=ENV, lock_root=tmp_path)
    stop = [r for r in orr.load_log(out) if r["row"] == "BUDGET_STOP"]
    assert len(t.sent) == 2 and len(stop) == 1 and stop[0]["call_index"] == 2     # 8 + 4 > 10: stop before call 3
    assert stop[0]["budget_usd"] == od.HARD_BUDGET_USD == 10.0 and e["decision"]["decision"] == "VOID"


@pytest.mark.parametrize("status", [401, 403])
def test_auth_fail_fast_still_enforced_on_second_run(tmp_path, monkeypatch, plan, status):
    _no_response_run(tmp_path, monkeypatch, plan)
    t = FakeTransport(plan, {0: lambda i, d: (status, {}, EXPIRED)})
    out, e = orr.do_run(_auth(RUN_B), t, env=ENV, lock_root=tmp_path)
    assert len(t.sent) == 1 and e["observed_identity"]["model_id"] == "NO_RESPONSE"
    assert e["decision"]["decision"] == "VOID"


def test_prepare_is_offline_and_writes_nothing(tmp_path, monkeypatch, plan):
    a = _no_response_run(tmp_path, monkeypatch, plan)
    before = _tree(tmp_path)
    r = orr.do_prepare(RUN_B, env=ENV)
    assert r["ready"] is True and r["problems"] == [] and r["authorized"] is False and r["network_used"] is False
    assert r["existing_runs"] == [RUN_ID] and r["runner_hardened"] is True
    assert r["owner_command"] == (f"python {orr.SCRIPT_REL} run --run-id {RUN_B} --config-sha256 {cfg_sha()} "
                                  f"--runner-sha256 {orr.runner_sha256()} --authorized-by-owner")
    assert FAKE_KEY not in json.dumps(r)
    assert not orr.do_prepare(RUN_ID, env=ENV)["ready"]                   # duplicate id
    assert "api_key_present" in orr.do_prepare(RUN_B, env={})["problems"]
    assert _tree(tmp_path) == before and a.is_dir()


@pytest.mark.skipif(not PREV_DIR.is_dir(), reason="finalized run not present on this machine")
def test_second_run_can_be_prepared_against_real_state():
    """Read-only against the real runs/: the first run (12x401, zero responses) permits a new unique run id."""
    before = _real_runs_hashes()
    assert orr.prior_run_problems(od.design_dir() / orr.RUNS_DIR) == []
    r = orr.do_prepare(RUN_B, env=ENV)
    assert r["ready"] is True and r["existing_runs"] == [PREV_RUN]
    assert not orr.do_prepare(PREV_RUN, env=ENV)["ready"]                 # the first run's id is never reusable
    assert _real_runs_hashes() == before


def test_cli_refuses_incomplete_authorization(monkeypatch, tmp_path):
    monkeypatch.setattr(orr, "runs_root", lambda: tmp_path / "runs")
    cs, rs = cfg_sha(), orr.runner_sha256()
    for argv in (["x", "run", "--run-id", RUN_ID, "--config-sha256", cs, "--runner-sha256", rs],   # no owner flag
                 ["x", "run", "--run-id", RUN_ID, "--config-sha256", cs]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit, match="REFUSED"):
            orr.main()
    assert not (tmp_path / "runs").exists()
