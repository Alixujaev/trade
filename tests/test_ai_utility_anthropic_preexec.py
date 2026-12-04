"""Offline tests for the pre-execution fixes: design verification vs runtime runs/, and the PROPOSED transport
amendment gate. All sockets blocked; nothing is sent; runs and amendments are written to tmp dirs only."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("auam01_t", ROOT / "scripts" / "ai_utility_anthropic_amendment_01.py")
am01 = importlib.util.module_from_spec(_spec)
sys.modules["auam01_t"] = am01
_spec.loader.exec_module(am01)
ar, ab, bm = am01.ar, am01.ab, am01.bm

HAVE = (ab.design_dir() / "anthropic_frozen_config.json").is_file()
pytestmark = pytest.mark.skipif(not HAVE, reason="Anthropic design not present")


@pytest.fixture(autouse=True)
def offline():
    with bm.no_network():
        yield


def cfg_sha() -> str:
    return ar._sha(ar.config_path().read_bytes())


@pytest.fixture
def design_copy(tmp_path, monkeypatch):
    d = tmp_path / ab.DIR_NAME
    d.mkdir()
    for n in ab.OUTPUTS:
        shutil.copy2(ab.design_dir() / n, d / n)
    monkeypatch.setattr(ab, "design_dir", lambda: d)
    return d


# ------------------------------------------------------------------------------------------- design verification
def test_runs_dir_with_run_output_is_not_a_design_failure(design_copy):
    run = design_copy / "runs" / "anthropic-run_X"
    (run / ar.RAW_DIR).mkdir(parents=True)
    (run / ar.CALL_LOG).write_text("{}\n", encoding="utf-8")
    (run / ar.RAW_DIR / "S01.txt").write_text("x", encoding="utf-8")
    (design_copy / "amendment_01").mkdir()
    assert ab.unexpected_entries(design_copy) == []
    ab.verify()                                                   # no SystemExit


@pytest.mark.parametrize("make,flag", [
    (lambda d: (d / "runs").write_text("x", encoding="utf-8"), "runs"),            # a FILE named runs
    (lambda d: (d / "notes.txt").write_text("x", encoding="utf-8"), "notes.txt"),
    (lambda d: (d / "runs2").mkdir(), "runs2/"),
    (lambda d: (d / "Runs").mkdir(), "Runs/"),
])
def test_other_entries_still_flagged(design_copy, make, flag):
    make(design_copy)
    assert ab.unexpected_entries(design_copy) == [flag]
    with pytest.raises(SystemExit):
        ab.verify()


def test_design_file_change_still_fails_with_runs_present(design_copy):
    (design_copy / "runs").mkdir()
    f = design_copy / "anthropic_cost_estimate.json"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(SystemExit):
        ab.verify()


def test_missing_design_file_or_dir_fails(design_copy, tmp_path, monkeypatch):
    (design_copy / "anthropic_privacy_review.md").unlink()
    (design_copy / "runs").mkdir()
    with pytest.raises(SystemExit):
        ab.verify()
    assert ab.unexpected_entries(tmp_path / "nope") == ["<missing dir>"]


def test_runner_preflight_and_snapshot_unaffected_by_runs(design_copy):
    before = ar.snapshot()
    (design_copy / "runs" / "anthropic-run_X").mkdir(parents=True)
    c, *_ = ar.preflight({})
    assert ar.preflight_failures(c, need_key=False) == [] and ar.snapshot() == before


def test_real_design_dir_has_no_unexpected_entries():
    assert ab.unexpected_entries(ab.design_dir()) == []


# ------------------------------------------------------------------------------------------- amendment content
def test_amendment_is_proposed_and_changes_no_frozen_value():
    files = am01.build()
    a = json.loads(files[ar.AMENDMENT_JSON])
    cfg = json.loads(ar.config_path().read_text(encoding="utf-8"))
    assert a["status"] == "PROPOSED_REQUIRES_OWNER_APPROVAL" and a["owner_approval"] is None
    u = a["unchanged"]
    assert u["model"] == "claude-fable-5-2" and u["max_tokens"] == 16000 and u["output_config"] == {"effort": "low"}
    assert u["anthropic_version"] == "2026-10-21" and u["hard_budget_usd"] == 10.0 and u["timeout_s"] == 900
    assert u["rc3_request_sha256"] == cfg["selection"]["rc3_request_sha256"]
    assert u["frozen_identity"] == cfg["frozen_identity"] and u["frozen_config_sha256"] == cfg_sha()
    assert a["reason"]["anthropic_sdk_importable_in_venv"] is False
    assert set(a["applies_to_sha256"]) == set(am01.PINNED) and len(am01.PINNED) == 9
    assert "PROPOSED" in files[am01.MD_NAME] and "approves nothing" in files[am01.MD_NAME]
    assert am01.build() == files


def test_amendment_write_once_and_verify(design_copy):
    am01.write()
    d = design_copy / ar.AMENDMENT_DIR
    assert sorted(p.name for p in d.iterdir()) == sorted(am01.OUTPUTS)
    assert am01.verify()
    with pytest.raises(SystemExit, match="write-once"):
        am01.write()
    (d / am01.MD_NAME).write_text("edited", encoding="utf-8")
    assert not am01.verify()
    assert ab.unexpected_entries(design_copy) == []


# ------------------------------------------------------------------------------------------- approval gate
class _Httpx(ar.HttpxTransport):
    def __init__(self):                       # never builds a client; must be refused before any send anyway
        self.sent = []

    def send(self, *a):
        self.sent.append(a)
        raise AssertionError("must never be called")


def test_httpx_transport_refused_without_amendment_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(ar, "runs_root", lambda: tmp_path / "runs")
    auth = ar.authorize(True, cfg_sha())
    t = _Httpx()
    with pytest.raises(ar.NotAuthorized, match="PROPOSED, not approved"):
        ar.do_run(auth, t, run_id="anthropic-run_T", env={"ANTHROPIC_API_KEY": "sk-ant-fake"}, lock_root=tmp_path)
    assert t.sent == [] and not (tmp_path / "runs").exists() and list(tmp_path.iterdir()) == []


def test_amendment_sha_must_match_and_pins_must_hold(design_copy, tmp_path):
    am01.write()
    good = ar._sha(ar.amendment_path().read_bytes())
    with pytest.raises(ar.NotAuthorized, match="approve-transport-amendment"):
        ar.authorize(True, cfg_sha(), "0" * 64)
    auth = ar.authorize(True, cfg_sha(), good)
    assert auth.transport_amendment_sha256 == good
    ar.require_transport_approval(auth)                          # approved token passes the gate
    with pytest.raises(ar.NotAuthorized, match="approve-transport-amendment"):
        ar.authorize(True, cfg_sha(), good[:-1] + ("0" if good[-1] != "0" else "1"))
    # a pinned design file changing voids the amendment
    f = design_copy / "anthropic_privacy_review.md"
    f.write_text(f.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    ok, bad = ar.amendment_pins_ok()
    assert not ok and bad == ["design/anthropic_privacy_review.md"]
    with pytest.raises(ar.NotAuthorized, match="other file versions"):
        ar.authorize(True, cfg_sha(), good)


def test_missing_amendment_refused(design_copy):
    with pytest.raises(ar.NotAuthorized):
        ar.authorize(True, cfg_sha(), "a" * 64)
    assert ar.amendment_pins_ok() == (False, ["amendment file missing"])


def test_cli_run_refused_without_owner_flags(monkeypatch):
    for argv in (["x", "run"], ["x", "run", "--config-sha256", "abc"],
                 ["x", "run", "--approve-transport-amendment", "abc"]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit, match="REFUSED"):
            ar.main()


def test_fake_transport_runs_need_no_amendment():
    auth = ar.authorize(True, cfg_sha())
    assert auth.transport_amendment_sha256 is None
    with pytest.raises(ar.NotAuthorized):
        ar.require_transport_approval(auth)


# ------------------------------------------------------------------------------------------- httpx request (offline)
def test_httpx_request_is_exactly_the_frozen_request_without_retries():
    import httpx
    cfg, _ = ar.load_frozen()
    plan = bm.frozen_plan()[0]
    body = json.dumps(ar.build_body(cfg, plan[0]["request"]), ensure_ascii=False).encode("utf-8")
    hdr = {**ar.logged_headers(cfg), "x-api-key": "sk-ant-fake"}
    client = ar.HttpxTransport.make_client()
    try:
        req = ar.HttpxTransport.build_request(client, cfg["request_template"]["url"], hdr, body,
                                              cfg["client"]["timeout_s"])
        assert req.method == "POST" and str(req.url) == "https://api.anthropic.com/v1/messages"
        assert req.read() == body
        assert ar.ev.sha256_text(json.loads(body)["messages"][0]["content"]) == plan[0]["request_sha256"]
        h = {k.lower() for k in req.headers}
        assert {"x-api-key", "anthropic-version", "content-type"} <= h
        assert h - {"x-api-key", "anthropic-version", "content-type"} <= \
            {"host", "accept", "accept-encoding", "connection", "user-agent", "content-length"}
        assert req.headers["anthropic-version"] == "2026-10-21"
        assert req.extensions["timeout"] == {"connect": 900, "read": 900, "write": 900, "pool": 900}
        assert client.follow_redirects is False
        assert client._transport._pool._retries == 0
        assert isinstance(client._transport, httpx.HTTPTransport)
    finally:
        client.close()
