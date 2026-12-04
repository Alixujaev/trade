"""tests/test_ai_utility_ollama.py: the experiment-only local Ollama runner (`ai-utility-pilot-v1`).

No Ollama server is needed: HTTP is replaced by a canned local responder. Checks loopback-only endpoints, that the
native JSON Schema matches the pilot validator's limits, fail-closed context handling and no retries.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import backtest.ai_utility_eval as ev
import backtest.ai_utility_ollama as ol

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"])
def test_loopback_endpoints_accepted(url):
    assert ol.OllamaRunner(endpoint=url).endpoint == url


@pytest.mark.parametrize("url", ["http://10.0.0.5:11434", "http://example.com:11434", "https://127.0.0.1:11434",
                                 "http://api.openai.com", "http://127.0.0.1.evil.com:11434"])
def test_non_loopback_endpoints_refused(url):
    with pytest.raises(ol.NonLocalEndpoint):
        ol.OllamaRunner(endpoint=url)


def test_schema_encodes_exactly_the_validator_limits():
    item = ol.OUTPUT_JSON_SCHEMA["properties"]["claims"]["items"]
    assert set(item["required"]) == ev.CLAIM_KEYS == set(item["properties"])
    assert item["properties"]["claim_type"]["enum"] == list(ev.CLAIM_TYPES)
    assert item["properties"]["uncertainty"]["enum"] == list(ev.UNCERTAINTY)
    assert ol.OUTPUT_JSON_SCHEMA["properties"]["claims"]["maxItems"] == ev.MAX_CLAIMS
    assert item["properties"]["claim"]["maxLength"] == ev.MAX_CLAIM_CHARS
    assert item["properties"]["evidence_refs"]["maxItems"] == ev.MAX_REFS
    assert ol.OUTPUT_JSON_SCHEMA["additionalProperties"] is False and item["additionalProperties"] is False


class _Canned(ol.OllamaRunner):
    def __init__(self, resp: dict, **kw):
        super().__init__(**kw)
        self.resp, self.calls, self.bodies = resp, 0, []

    def _post(self, path, body):
        self.calls += 1
        self.bodies.append(body)
        return self.resp


_OK = {"model": "qwen3:8b", "done_reason": "stop", "prompt_eval_count": 3000, "eval_count": 80,
       "message": {"content": json.dumps({"claims": []})}}


def test_generate_sends_fixed_settings_and_returns_raw_content():
    r = _Canned(_OK)
    out = r.generate("REQ")
    body = r.bodies[0]
    assert out == '{"claims": []}' and ev.validate_output(out).ok
    assert body["options"] == {"temperature": 0, "seed": 20261129, "num_ctx": 16384, "num_predict": 2048}
    assert body["think"] is False and body["stream"] is False and body["format"] == ol.OUTPUT_JSON_SCHEMA
    assert body["messages"] == [{"role": "user", "content": "REQ"}] and r.calls == 1


def test_context_overflow_fails_closed_without_retry():
    r = _Canned({**_OK, "prompt_eval_count": 15000})
    with pytest.raises(ol.ContextOverflow):
        r.generate("REQ")
    assert r.calls == 1


def test_model_mismatch_fails_closed():
    with pytest.raises(RuntimeError):
        _Canned({**_OK, "model": "other:latest"}).generate("REQ")


def test_invalid_content_is_returned_unrepaired():
    r = _Canned({**_OK, "message": {"content": "Sure, here you go: {"}})
    assert r.generate("REQ") == "Sure, here you go: {"
    assert ev.validate_output("Sure, here you go: {").failure == "NOT_JSON"


def test_trading_path_does_not_import_the_runner():
    for pkg in ("strategy", "execution", "risk", "screening", "ai_agent", "signals"):
        for f in (ROOT / pkg).rglob("*.py"):
            assert "ai_utility_ollama" not in f.read_text(encoding="utf-8", errors="ignore"), f
