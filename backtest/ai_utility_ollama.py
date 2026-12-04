"""backtest/ai_utility_ollama.py: local Ollama runner for the offline AI utility pilot (`ai-utility-pilot-v1`).

Experiment-only. This is NOT a production AI provider and nothing in the trading path imports it.

- Talks only to a loopback Ollama endpoint (127.0.0.1 / localhost / ::1). Any other host is refused at construction.
- Implements `backtest.ai_utility_eval.LocalModelRunner`: `generate(request) -> str` returns the model's raw message
  content unchanged. The pilot's validator decides validity; nothing here repairs, re-prompts or retries.
- Structured output uses Ollama's native `format` JSON Schema. OUTPUT_JSON_SCHEMA encodes exactly the limits the
  pilot validator already enforces (ai_utility_eval.CLAIM_TYPES / UNCERTAINTY / MAX_*); the validator stays the
  authority and is applied unchanged.
- Context: Ollama silently truncates a prompt longer than `num_ctx`. The runner therefore fails closed
  (ContextOverflow) when the reported prompt token count leaves no room for the generation limit.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any
from urllib.parse import urlparse
import urllib.request

import backtest.ai_utility_eval as ev

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
MODEL_ID = "qwen3:8b"

OUTPUT_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "maxItems": ev.MAX_CLAIMS,
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string", "minLength": 1, "maxLength": ev.MAX_CLAIM_CHARS},
                    "evidence_refs": {"type": "array", "minItems": 1, "maxItems": ev.MAX_REFS,
                                      "items": {"type": "string", "minLength": 1, "maxLength": ev.MAX_REF_CHARS}},
                    "claim_type": {"type": "string", "enum": list(ev.CLAIM_TYPES)},
                    "uncertainty": {"type": "string", "enum": list(ev.UNCERTAINTY)},
                },
                "required": ["claim", "evidence_refs", "claim_type", "uncertainty"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["claims"],
    "additionalProperties": False,
}
OUTPUT_JSON_SCHEMA_SHA256 = hashlib.sha256(
    json.dumps(OUTPUT_JSON_SCHEMA, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


class NonLocalEndpoint(ValueError):
    """The endpoint is not a loopback address; the runner never contacts anything else."""


class ContextOverflow(RuntimeError):
    """The prompt does not fit num_ctx with room for the generation limit; output would be unreliable."""


def require_loopback(endpoint: str) -> str:
    u = urlparse(endpoint)
    if u.scheme != "http" or u.hostname not in LOOPBACK_HOSTS:
        raise NonLocalEndpoint(f"refusing non-loopback endpoint {u.hostname!r}")
    return endpoint.rstrip("/")


class OllamaRunner:
    """LocalModelRunner over Ollama /api/chat. `last_meta` holds the latest call's runtime metadata."""

    def __init__(self, *, endpoint: str = DEFAULT_ENDPOINT, model_id: str = MODEL_ID, seed: int = 20261129,
                 num_ctx: int = 16384, num_predict: int = 2048, timeout_s: float = 900.0) -> None:
        self.endpoint = require_loopback(endpoint)
        self.model_id = model_id
        self.timeout_s = timeout_s
        self.options = {"temperature": 0, "seed": seed, "num_ctx": num_ctx, "num_predict": num_predict}
        self.settings = {"endpoint": self.endpoint, "api": "/api/chat", "stream": False, "think": False,
                         "options": dict(self.options), "format": "json_schema",
                         "output_json_schema_sha256": OUTPUT_JSON_SCHEMA_SHA256}
        self.last_meta: dict[str, Any] = {}

    def _post(self, path: str, body: dict | None) -> dict:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.endpoint + path, data=data, method="GET" if body is None else "POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:   # loopback only (require_loopback)
            return json.loads(r.read().decode("utf-8"))

    def runtime_identity(self) -> dict:
        version = self._post("/api/version", None).get("version")
        shown = self._post("/api/show", {"model": self.model_id})
        tags = self._post("/api/tags", None).get("models", [])
        digest = next((m.get("digest") for m in tags if m.get("name") == self.model_id), None)
        details = shown.get("details", {})
        ctx_keys = {k: v for k, v in shown.get("model_info", {}).items() if k.endswith("context_length")}
        return {"ollama_version": version, "model_id": self.model_id, "model_digest": digest,
                "family": details.get("family"), "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"), "native_context_length": ctx_keys,
                "capabilities": shown.get("capabilities")}

    def generate(self, request: str) -> str:
        body = {"model": self.model_id, "messages": [{"role": "user", "content": request}], "stream": False,
                "think": False, "format": OUTPUT_JSON_SCHEMA, "options": self.options}
        t0 = time.perf_counter()
        resp = self._post("/api/chat", body)
        elapsed = time.perf_counter() - t0
        prompt_tokens = resp.get("prompt_eval_count")
        self.last_meta = {"elapsed_s": round(elapsed, 2), "prompt_eval_count": prompt_tokens,
                          "eval_count": resp.get("eval_count"), "done_reason": resp.get("done_reason"),
                          "model": resp.get("model"), "thinking_present": bool(resp.get("message", {}).get("thinking"))}
        if resp.get("model") != self.model_id:
            raise RuntimeError("response model differs from the requested model")
        if prompt_tokens is None or prompt_tokens + self.options["num_predict"] > self.options["num_ctx"]:
            raise ContextOverflow("prompt does not fit num_ctx with the generation limit")
        return resp.get("message", {}).get("content", "")
