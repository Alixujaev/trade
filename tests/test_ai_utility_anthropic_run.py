"""Offline tests for scripts/ai_utility_anthropic_run.py.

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
_spec = importlib.util.spec_from_file_location("auar_t", ROOT / "scripts" / "ai_utility_anthropic_run.py")
ar = importlib.util.module_from_spec(_spec)
sys.modules["auar_t"] = ar
_spec.loader.exec_module(ar)
ab, bm, am, rc3 = ar.ab, ar.bm, ar.am, ar.rc3

HAVE = (ab.design_dir() / "anthropic_frozen_config.json").is_file()
pytestmark = pytest.mark.skipif(not HAVE, reason="Anthropic design not present")

FAKE_KEY = "sk-ant-api03-FAKEKEYFORTESTS-0123456789"
ENV = {"ANTHROPIC_API_KEY": FAKE_KEY}
RUN_ID = "anthropic-run_TEST"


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


def api_body(text: str | None, *, model=ab.MODEL_ID, stop="end_turn", usage=None, extra_blocks=()):
    content = [{"type": "thinking", "thinking": "", "signature": "x"}, *extra_blocks]
    if text is not None:
        content.append({"type": "text", "text": text})
    return json.dumps({"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": content,
                       "stop_reason": stop, "usage": usage if usage is not None else
                       {"input_tokens": 9000, "output_tokens": 3000, "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 0, "service_tier": "standard", "speed": "standard"}})


class FakeTransport(ar.Transport):
    def __init__(self, plan, script=None):
        self.docs = [p["doc"] for p in plan]
        self.sent, self.script = [], script or {}

    def send(self, url, headers, body, timeout_s):
        i = len(self.sent)
        self.sent.append({"url": url, "headers": dict(headers), "body": json.loads(body), "timeout": timeout_s})
        s = self.script.get(i)
        if isinstance(s, BaseException):
            raise s
        if callable(s):
            return s(i, self.docs[i])
        return 200, {"request-id": f"req_{i}"}, api_body(good_text(self.docs[i]))


def _run(tmp_path, monkeypatch, transport, env=ENV):
    monkeypatch.setattr(ar, "runs_root", lambda: tmp_path / "runs")
    auth = ar.authorize(True, ar._sha(ar.config_path().read_bytes()))
    return ar.do_run(auth, transport, run_id=RUN_ID, env=env, lock_root=tmp_path)


def _rows(out):
    return ar.load_log(out)


# ------------------------------------------------------------------------------------------- authorization gate
def test_cannot_run_without_explicit_authorization(monkeypatch, tmp_path):
    with pytest.raises(ar.NotAuthorized):
        ar.authorize(False, ar._sha(ar.config_path().read_bytes()))
    with pytest.raises(ar.NotAuthorized):
        ar.authorize(True, "0" * 64)
    with pytest.raises(ar.NotAuthorized):
        ar.Authorization(object(), "x")
    with pytest.raises(ar.NotAuthorized):
        ar.execute(tmp_path, [], {}, {}, ar.Transport(), auth="yes")
    with pytest.raises(ar.NotAuthorized):
        ar.HttpxTransport()                                   # real transport refuses under pytest
    monkeypatch.setattr(sys, "argv", ["x", "run"])
    with pytest.raises(SystemExit, match="REFUSED"):
        ar.main()


def test_default_command_is_offline_preflight(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["x"])
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit) as ex:
        ar.main()
    assert ex.value.code == 0
    out = capsys.readouterr().out
    assert "offline_preflight_ok=True" in out and "api_key_present=False" in out and "network_used=False" in out


def test_preflight_offline_and_key_presence_only():
    c, plan, cfg, cost = ar.preflight({})
    assert ar.preflight_failures(c, need_key=False) == []
    assert ar.preflight_failures(c, need_key=True) == ["api_key_present"]
    c2, *_ = ar.preflight(ENV)
    assert c2["api_key_present"] is True and FAKE_KEY not in json.dumps(c2)


# ------------------------------------------------------------------------------------------- request construction
def test_request_construction_and_hashes(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan)
    out, e = _run(tmp_path, monkeypatch, t)
    cfg, _ = ar.load_frozen()
    assert len(t.sent) == 12
    for i, (s, p) in enumerate(zip(t.sent, plan)):
        assert s["url"] == "https://api.anthropic.com/v1/messages" and s["timeout"] == 900
        assert s["headers"] == {"x-api-key": FAKE_KEY, "anthropic-version": "2026-10-21",
                                "content-type": "application/json"}
        b = s["body"]
        assert set(b) == {"model", "max_tokens", "output_config", "messages"}
        assert b["model"] == "claude-fable-5-2" and b["max_tokens"] == 16000 and b["output_config"] == {"effort": "low"}
        assert b["messages"] == [{"role": "user", "content": p["request"]}]
        assert ar.ev.sha256_text(b["messages"][0]["content"]) == cfg["selection"]["rc3_request_sha256"][i]
        for k in ("temperature", "top_p", "top_k", "seed", "thinking", "tools", "fallbacks", "system"):
            assert k not in b
    done = [r for r in _rows(out) if r["row"] == "DONE"]
    assert [r["request_sha256"] for r in done] == cfg["selection"]["rc3_request_sha256"]


def test_tampered_request_aborts_before_sending(tmp_path, plan):
    cfg, cost = ar.load_frozen()
    bad = [dict(p) for p in plan]
    bad[0]["request"] = bad[0]["request"] + " "
    auth = ar.authorize(True, ar._sha(ar.config_path().read_bytes()))
    t = FakeTransport(plan)
    out = tmp_path / "r"
    out.mkdir()
    with pytest.raises(RuntimeError, match="frozen hash"):
        ar.execute(out, bad, cfg, cost, t, auth, ENV)
    assert t.sent == []


# ------------------------------------------------------------------------------------------- finalize + evaluator
def test_clean_run_passes_and_is_write_once(tmp_path, monkeypatch, plan):
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan))
    assert e["decision"]["decision"] == "PASS" and e["aggregate"]["parsed_numeric_claims"] == 36
    assert e["aggregate"]["t_pointer_consistency"]["correct"] == 36
    assert e["additional"]["contradicting_claims"] == 0 and e["additional"]["claims_fully_grounded"] == 36
    for n in ar.RESULT_FILES:
        assert (out / n).is_file()
    assert sorted(p.name for p in (out / ar.RAW_DIR).iterdir()) == [f"S{i:02d}.txt" for i in range(1, 13)]
    assert ar.do_verify(RUN_ID)
    with pytest.raises(SystemExit, match="write-once"):
        ar.finalize(out, RUN_ID, plan, ar.load_frozen()[0], ar.snapshot(), None)
    with pytest.raises(SystemExit, match="ONE run"):
        _run(tmp_path, monkeypatch, FakeTransport(plan))
    integ = json.loads((out / "anthropic_integrity_report.json").read_text(encoding="utf-8"))
    assert integ["protected_unchanged"] and integ["design_unchanged"] and integ["prior_designs_unchanged"] and \
        integ["rc3_design_and_void_run_unchanged"]


def test_raw_file_tamper_detected(tmp_path, monkeypatch, plan):
    out, _ = _run(tmp_path, monkeypatch, FakeTransport(plan))
    f = out / ar.RAW_DIR / "S04.txt"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed on disk"):
        ar.do_verify(RUN_ID)


# ------------------------------------------------------------------------------------------- identity
@pytest.mark.parametrize("kind", ["model", "fallback_block", "fast", "fallback_iteration"])
def test_identity_mismatch_voids_run(tmp_path, monkeypatch, plan, kind):
    def resp(i, doc):
        if i != 5:
            return 200, {}, api_body(good_text(doc))
        if kind == "model":
            return 200, {}, api_body(good_text(doc), model="claude-opus-4-8")
        if kind == "fallback_block":
            return 200, {}, api_body(good_text(doc), extra_blocks=({"type": "fallback"},))
        u = {"input_tokens": 1, "output_tokens": 1, "speed": "fast" if kind == "fast" else "standard",
             "iterations": [{"type": "message"}, {"type": "fallback_message"}] if kind == "fallback_iteration" else []}
        return 200, {}, api_body(good_text(doc), usage=u)
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan, {i: resp for i in range(12)}))
    assert e["decision"]["decision"] == "VOID" and "model_id" in e["decision"]["identity_drift"]
    assert [r["identity"]["ok"] for r in _rows(out) if r["row"] == "DONE"][5] is False


# ------------------------------------------------------------------------------------------- parsing / validation
def test_parsing_strict_and_error_classes(tmp_path, monkeypatch, plan):
    script = {
        0: lambda i, d: (200, {}, "not json at all"),                                         # malformed
        1: lambda i, d: (200, {}, json.dumps({"model": ab.MODEL_ID})),                         # missing content
        2: lambda i, d: (529, {"request-id": "r2"}, json.dumps({"type": "error", "error": {
            "type": "overloaded_error", "message": "Overloaded"}})),                           # API error
        3: lambda i, d: (200, {}, api_body(good_text(d), stop="max_tokens")),                 # truncated
        4: lambda i, d: (200, {}, api_body(None, stop="refusal")),                            # refusal
        5: lambda i, d: (200, {}, api_body("```json\n" + good_text(d) + "\n```")),            # fenced: no repair
        6: lambda i, d: (200, {}, api_body(None, usage={})),                                  # no text, no usage
    }
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan, script))
    done = {r["signal_id"]: r for r in _rows(out) if r["row"] == "DONE"}
    assert done["S01"]["error_class"] == "MALFORMED_RESPONSE" and done["S01"]["completion_status"] == "ERROR"
    assert done["S02"]["error_class"] == "MALFORMED_RESPONSE"
    assert done["S03"]["error_class"] == "APIError" and "overloaded_error" in done["S03"]["error_message"]
    assert done["S03"]["http_status"] == 529 and done["S03"]["request_id"] == "r2"
    assert done["S04"]["completion_status"] == "INVALID" and done["S04"]["stop_reason"] == "max_tokens"
    assert done["S05"]["completion_status"] == "INVALID" and done["S05"]["stop_reason"] == "refusal"
    assert done["S06"]["completion_status"] == "INVALID" and done["S06"]["schema_failure"] == "NOT_JSON"
    assert done["S07"]["completion_status"] == "INVALID" and done["S07"]["cost_usd"] is None
    per = {s["signal_id"]: s for s in e["per_signal"]}
    assert per["S04"]["claims"] == [] and per["S06"]["claims"] == []      # invalid responses contribute nothing
    assert e["aggregate"]["schema_invalid_responses"] == 7
    assert all(r["retries"] == 0 for r in done.values()) and len(done) == 12


def test_parse_response_unit():
    p = ar.parse_response(200, api_body("{}", usage={"input_tokens": 5, "output_tokens": 7,
                                                     "output_tokens_details": {"thinking_tokens": 4}}))
    assert p["text"] == "{}" and p["usage"]["thinking_tokens"] == 4 and p["content_types"] == ["thinking", "text"]
    assert ar.parse_response(200, None)["parse_error"] == "MALFORMED_RESPONSE"
    assert ar.parse_response(200, json.dumps({"model": ab.MODEL_ID, "content": [{"type": "text", "text": 3}]}))[
        "parse_error"] == "MALFORMED_RESPONSE"


# ------------------------------------------------------------------------------------------- errors, no retry
def test_timeout_and_connection_errors_recorded_not_retried(tmp_path, monkeypatch, plan):
    import httpx
    script = {2: httpx.ReadTimeout("read timed out"), 3: httpx.ConnectError("connection refused"),
              4: TimeoutError("t"), 5: ConnectionResetError("reset")}
    t = FakeTransport(plan, script)
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 12                                         # exactly one attempt per signal
    done = {r["signal_id"]: r for r in _rows(out) if r["row"] == "DONE"}
    assert [done[s]["error_class"] for s in ("S03", "S04", "S05", "S06")] == \
        ["Timeout", "ConnectionError", "Timeout", "ConnectionError"]
    for s in ("S03", "S04", "S05", "S06"):
        assert done[s]["raw_sha256"] is None and not (out / ar.RAW_DIR / f"{s}.txt").exists()
        assert done[s]["cost_basis"].startswith("unknown")
    assert e["decision"]["decision"] in ("PASS", "FAIL", "INCONCLUSIVE")   # errors count as calls, not drift
    assert e["observed_identity"]["n_calls"] == 12


def test_no_fallback_or_retry_code_paths():
    src = (ROOT / ar.SCRIPT_REL).read_text(encoding="utf-8")
    tree = ast.parse(src)
    loops_calling_send = [n for n in ast.walk(tree) if isinstance(n, (ast.While,))]
    assert loops_calling_send == []                                   # no retry loops
    assert "retries=0" in src and "follow_redirects=False" in src
    cfg, _ = ar.load_frozen()
    assert "fallbacks" not in cfg["request_template"]["body"] and cfg["client"]["sdk_max_retries"] == 0


# ------------------------------------------------------------------------------------------- cost + budget
def test_cost_accounting():
    assert ar.call_cost_usd({"input_tokens": 1_000_000, "output_tokens": 0}) == pytest.approx(8.0)
    assert ar.call_cost_usd({"input_tokens": 10_000, "output_tokens": 16_000}) == pytest.approx(0.72)
    assert ar.call_cost_usd({"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 1_000_000}) == \
        pytest.approx(0.20)
    assert ar.call_cost_usd({"input_tokens": None, "output_tokens": 5}) is None


def test_spent_accumulates_from_usage(tmp_path, monkeypatch, plan):
    out, e = _run(tmp_path, monkeypatch, FakeTransport(plan))
    done = [r for r in _rows(out) if r["row"] == "DONE"]
    per = (9000 * 8 + 3000 * 40) / 1e6
    assert all(r["cost_usd"] == pytest.approx(per) for r in done)
    assert done[-1]["spent_usd_after"] == pytest.approx(12 * per)
    assert e["cost_usd_total_known"] == pytest.approx(12 * per)


def test_budget_guard_stops_before_overspend(tmp_path, monkeypatch, plan):
    real = ar.load_frozen

    def pricey():
        cfg, cost = real()
        cost = {**cost, "per_call": [{**x, "upper_usd": 4.0} for x in cost["per_call"]]}
        return cfg, cost
    monkeypatch.setattr(ar, "load_frozen", pricey)
    script = {i: (lambda i, d: (200, {}, api_body(good_text(d), usage={}))) for i in range(12)}  # usage unknown
    t = FakeTransport(plan, script)
    out, e = _run(tmp_path, monkeypatch, t)
    assert len(t.sent) == 2                                            # 0+4, 4+4 ok; 8+4 > 10 -> stop
    rows = _rows(out)
    stop = [r for r in rows if r["row"] == "BUDGET_STOP"]
    assert len(stop) == 1 and stop[0]["call_index"] == 2 and stop[0]["spent_usd"] == pytest.approx(8.0)
    assert e["decision"]["decision"] == "VOID"


# ------------------------------------------------------------------------------------------- secrets
def test_api_key_never_logged_or_persisted(tmp_path, monkeypatch, plan):
    script = {0: lambda i, d: (200, {}, api_body(good_text(d)).replace("msg_1", f"msg_{FAKE_KEY}")),
              1: RuntimeError(f"auth failed for key {FAKE_KEY}"),
              2: lambda i, d: (401, {}, json.dumps({"type": "error", "error": {"type": "authentication_error",
                                                                               "message": f"bad key {FAKE_KEY}"}}))}
    out, _ = _run(tmp_path, monkeypatch, FakeTransport(plan, script))
    for f in out.rglob("*"):
        if f.is_file():
            assert FAKE_KEY not in f.read_text(encoding="utf-8"), f
    done = [r for r in _rows(out) if r["row"] == "DONE"]
    assert all(r["headers_sent"]["x-api-key"] == "<$ANTHROPIC_API_KEY>" for r in done)
    assert done[0]["raw_redacted"] is True and bm.REDACTED in done[1]["error_message"]


# ------------------------------------------------------------------------------------------- interruption
def test_interrupted_call_detected_never_resumed(tmp_path, monkeypatch, plan):
    t = FakeTransport(plan, {3: KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, monkeypatch, t)
    out = tmp_path / "runs" / RUN_ID
    rows = _rows(out)
    assert [r["row"] for r in rows] == ["IN_FLIGHT", "DONE"] * 3 + ["IN_FLIGHT"]
    st = ar.log_state(rows)
    assert st["interrupted_calls"] == [3]
    assert not any((out / n).exists() for n in ar.RESULT_FILES)
    with pytest.raises(SystemExit, match="ONE run"):                    # no resume / re-send
        _run(tmp_path, monkeypatch, FakeTransport(plan))
    e = ar.do_finalize(RUN_ID)
    assert e["decision"]["decision"] == "VOID" and len(t.sent) == 4
    assert not (out / "anthropic_run_manifest.json").exists()
    assert ar.do_verify(RUN_ID)


def test_call_log_tamper_aborts(tmp_path, plan):
    cfg, cost = ar.load_frozen()
    auth = ar.authorize(True, ar._sha(ar.config_path().read_bytes()))
    out = tmp_path / "r"
    out.mkdir()

    def tamper(i, d):
        with (out / ar.CALL_LOG).open("a", encoding="utf-8") as f:
            f.write("{}\n")
        return 200, {}, api_body(good_text(d))
    with pytest.raises(RuntimeError, match="outside this runner"):
        ar.execute(out, plan, cfg, cost, FakeTransport(plan, {0: tamper}), auth, ENV)


# ------------------------------------------------------------------------------------------- isolation
def test_runner_has_no_ollama_or_model_runner_code():
    tree = ast.parse((ROOT / ar.SCRIPT_REL).read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"OllamaRunner", "loopback_probe", "keep_awake", "runner_locks"}
    assert "11434" not in (ROOT / ar.SCRIPT_REL).read_text(encoding="utf-8")


def test_frozen_artifacts_untouched_by_tests(tmp_path, monkeypatch, plan):
    before = ar.snapshot()
    _run(tmp_path, monkeypatch, FakeTransport(plan))
    assert ar.snapshot() == before
    assert not (ab.design_dir() / ar.RUNS_DIR).exists()
