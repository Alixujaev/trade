"""Runner for the Anthropic-only benchmark (`anthropic-only-benchmark-v1`), per anthropic_runner_spec.md.

IMPLEMENTED OFFLINE — NOT AUTHORIZED TO RUN. Nothing here sends a request unless ALL of the following hold:
  * command `run` (the default command is the offline `preflight`),
  * `--authorized-by-owner` AND `--config-sha256 <sha256 of anthropic_frozen_config.json>` (exact match),
  * not running under pytest (the real HTTP transport refuses to be built there),
  * ANTHROPIC_API_KEY present, runs/ empty, both OS locks free, and the full offline preflight passes.

Deviation from the spec: the spec says "SDK max_retries=0". The `anthropic` SDK is not installed and installing it
needs network access, so the transport is raw HTTPS via the installed `httpx` (HTTPTransport(retries=0), redirects not
followed). This is PROPOSED amendment 01 (anthropic_only_benchmark_v1/amendment_01/), NOT approved: `run` refuses the
httpx transport unless the owner also passes --approve-transport-amendment <sha256 of the amendment JSON>.

    python scripts/ai_utility_anthropic_run.py preflight                 # offline, no key value read, no network
    python scripts/ai_utility_anthropic_run.py verify --run-id <id>      # offline re-evaluation of a finished run
    python scripts/ai_utility_anthropic_run.py finalize --run-id <id>    # offline, for an interrupted run (VOID)
    python scripts/ai_utility_anthropic_run.py run --authorized-by-owner --config-sha256 <sha>         --approve-transport-amendment <sha>                                                       # FUTURE ONLY
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ab = _load("auab_run", "scripts/ai_utility_anthropic_benchmark_design.py")
bm, run3, am, rc3 = ab.bm, ab.run, ab.am, ab.rc3

SCRIPT_REL = "scripts/ai_utility_anthropic_run.py"
RUNS_DIR = "runs"
RAW_DIR = "raw_responses"
CALL_LOG = "anthropic_call_log.jsonl"
RESULT_FILES = ("anthropic_run_manifest.json", "anthropic_evaluation.json", "anthropic_evaluation.md",
                "anthropic_integrity_report.json", "anthropic_final_report.md")
DESIGN_LOCK = f"{ab.DIR_NAME}.run.lock"
KEY_ENV = ab.KEY_ENV


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def runs_root() -> Path:
    return ab.design_dir() / RUNS_DIR


def config_path() -> Path:
    return ab.design_dir() / "anthropic_frozen_config.json"


def load_frozen() -> tuple[dict, dict]:
    cfg = json.loads(config_path().read_text(encoding="utf-8"))
    cost = json.loads((ab.design_dir() / "anthropic_cost_estimate.json").read_text(encoding="utf-8"))
    return cfg, cost


# ------------------------------------------------------------------------------------------- preflight (offline)
def preflight(env: dict | None = None) -> tuple[dict, list[dict], dict, dict]:
    """Spec 'Start' step 3. Offline; reads only the PRESENCE of the key. Returns (checks, plan, cfg, cost)."""
    env = os.environ if env is None else env
    c: dict = {}
    with bm.no_network():
        built = ab.build()                     # re-derives requests, frozen refs, protected hashes, prior designs
        d = ab.design_dir()
        c["design_bytes_equal_rebuild"] = all((d / n).is_file() and (d / n).read_text(encoding="utf-8") == built[n]
                                              for n in ab.OUTPUTS)
        cfg, cost = load_frozen()
        plan, _, _ = bm.frozen_plan()
    c["status_design_ready"] = cfg["status"] == "DESIGN_READY" and not cfg["blockers"]
    c["request_hashes_ok"] = [ev.sha256_text(p["request"]) for p in plan] == cfg["selection"]["rc3_request_sha256"] \
        and len(plan) == 12
    c["order_ok"] = [p["signal_id"] for p in plan] == cfg["calls"]["order"] == cfg["frozen_identity"]["call_order"]
    c["template_valid"] = ab.validate_request_template(cfg["request_template"]) == [] and \
        cfg["request_template"] == json.loads(json.dumps(ab.REQUEST_TEMPLATE))
    c["protected_ok"] = rc3.protected_hashes() == cfg["protected_sha256"]
    c["budget_within"] = cost["budget_status"] == "WITHIN_BUDGET" and cost["upper_total_usd"] <= ab.HARD_BUDGET_USD \
        and cost["hard_budget_usd"] == ab.HARD_BUDGET_USD == cfg["budget"]["hard_budget_usd"]
    c["upper_per_call_ok"] = [x["request_sha256"] for x in cost["per_call"]] == cfg["selection"]["rc3_request_sha256"]
    c["no_retry_policy"] = cfg["calls"]["retries"] == cfg["calls"]["repairs"] == cfg["calls"]["re_prompts"] == 0 \
        and cfg["client"]["sdk_max_retries"] == 0
    c["api_key_present"] = bool(env.get(KEY_ENV))
    return c, plan, cfg, cost


OFFLINE_KEYS = ("design_bytes_equal_rebuild", "status_design_ready", "request_hashes_ok", "order_ok",
                "template_valid", "protected_ok", "budget_within", "upper_per_call_ok", "no_retry_policy")


def preflight_failures(c: dict, *, need_key: bool) -> list[str]:
    bad = [k for k in OFFLINE_KEYS if c.get(k) is not True]
    if need_key and not c.get("api_key_present"):
        bad.append("api_key_present")
    return bad


# ------------------------------------------------------------------------------------------- authorization
class NotAuthorized(RuntimeError):
    pass


class Authorization:
    """Proof that the owner-supplied gate was passed. Only `authorize()` creates one."""
    __slots__ = ("config_sha256", "transport_amendment_sha256")

    def __init__(self, token: object, config_sha256: str, transport_amendment_sha256: str | None = None):
        if token is not _GATE:
            raise NotAuthorized("Authorization is created only by authorize()")
        self.config_sha256 = config_sha256
        self.transport_amendment_sha256 = transport_amendment_sha256


_GATE = object()

# Proposed amendment 01 (transport deviation: httpx instead of the SDK named in anthropic_runner_spec.md).
AMENDMENT_DIR = "amendment_01"
AMENDMENT_JSON = "anthropic_amendment_01_transport.json"


def amendment_path() -> Path:
    return ab.design_dir() / AMENDMENT_DIR / AMENDMENT_JSON


def pin_path(rel: str) -> Path:
    """Pinned files: `design/<name>` is a file of the design dir, anything else is relative to the repo root."""
    return ab.design_dir() / rel[len("design/"):] if rel.startswith("design/") else ROOT / rel


def amendment_pins_ok() -> tuple[bool, list[str]]:
    """The amendment applies only to the exact files it was written against."""
    p = amendment_path()
    if not p.is_file():
        return False, ["amendment file missing"]
    a = json.loads(p.read_text(encoding="utf-8"))
    bad = [rel for rel, h in a["applies_to_sha256"].items()
           if not pin_path(rel).is_file() or _sha(pin_path(rel).read_bytes()) != h]
    return not bad, bad


def authorize(authorized_by_owner: bool, config_sha256: str | None,
              transport_amendment_sha256: str | None = None) -> Authorization:
    if not authorized_by_owner:
        raise NotAuthorized("run requires --authorized-by-owner (explicit owner authorization)")
    actual = _sha(config_path().read_bytes())
    if config_sha256 != actual:
        raise NotAuthorized("run requires --config-sha256 equal to the sha256 of anthropic_frozen_config.json")
    if transport_amendment_sha256 is not None:
        if not amendment_path().is_file() or transport_amendment_sha256 != _sha(amendment_path().read_bytes()):
            raise NotAuthorized("--approve-transport-amendment must equal the sha256 of "
                                f"{AMENDMENT_DIR}/{AMENDMENT_JSON}")
        ok, bad = amendment_pins_ok()
        if not ok:
            raise NotAuthorized(f"amendment 01 was written against other file versions: {bad}")
    return Authorization(_GATE, actual, transport_amendment_sha256)


def require_transport_approval(auth: Authorization) -> None:
    """The httpx transport deviates from the frozen spec (SDK). It may be used only with the owner's approval of
    the proposed amendment 01, given explicitly at run time; it is never approved by default."""
    if auth.transport_amendment_sha256 is None:
        raise NotAuthorized("the httpx transport deviates from anthropic_runner_spec.md (SDK required); amendment 01 "
                            "is PROPOSED, not approved. Pass --approve-transport-amendment <sha256> only after the "
                            "owner approves it")


# ------------------------------------------------------------------------------------------- transport
class Transport:
    """send(url, headers, body_bytes, timeout_s) -> (status:int, headers:dict, text:str). Must not retry."""

    def send(self, url: str, headers: dict, body: bytes, timeout_s: float) -> tuple[int, dict, str]:
        raise NotImplementedError


class HttpxTransport(Transport):
    """Real HTTPS. Refuses to exist under pytest. No retries, no redirects."""

    def __init__(self):
        if "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules:
            raise NotAuthorized("the real transport cannot be created under pytest")
        self._client = self.make_client()

    @staticmethod
    def make_client():
        """Constructing a client opens no connection (tests inspect it offline)."""
        import httpx
        return httpx.Client(transport=httpx.HTTPTransport(retries=0), follow_redirects=False)

    @staticmethod
    def build_request(client, url, headers, body, timeout_s):
        return client.build_request("POST", url, headers=headers, content=body, timeout=timeout_s)

    def send(self, url, headers, body, timeout_s):
        r = self._client.send(self.build_request(self._client, url, headers, body, timeout_s))
        return r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.text


def error_class(e: BaseException) -> str:
    """Stable classes for logging; never retried."""
    n = type(e).__name__
    if "Timeout" in n or isinstance(e, TimeoutError):
        return "Timeout"
    if "Connect" in n or isinstance(e, ConnectionError):
        return "ConnectionError"
    return n


# ------------------------------------------------------------------------------------------- request / response
def build_body(cfg: dict, request_text: str) -> dict:
    body = json.loads(json.dumps(cfg["request_template"]["body"]))
    body["messages"] = [{"role": "user", "content": request_text}]
    return body


def real_headers(cfg: dict, env: dict) -> dict:
    """Only here is the key value read; the returned dict is never logged."""
    h = dict(cfg["request_template"]["headers"])
    h["x-api-key"] = env[KEY_ENV]
    return h


def logged_headers(cfg: dict) -> dict:
    return dict(cfg["request_template"]["headers"])          # placeholder `<$ANTHROPIC_API_KEY>`, never the value


def parse_response(status: int, text: str | None) -> dict:
    """Parse an HTTP response from /v1/messages. Never repairs; malformed input is classified, not fixed."""
    out = {"http_status": status, "json_ok": False, "api_error_type": None, "returned_model": None,
           "stop_reason": None, "text": None, "has_fallback_block": False, "usage": {}, "content_types": []}
    try:
        obj = json.loads(text) if text is not None else None
    except ValueError:
        obj = None
    if not isinstance(obj, dict):
        out["parse_error"] = "MALFORMED_RESPONSE"
        return out
    out["json_ok"] = True
    if status != 200 or obj.get("type") == "error":
        err = obj.get("error") if isinstance(obj.get("error"), dict) else {}
        out["api_error_type"] = err.get("type") or f"HTTP_{status}"
        out["api_error_message"] = str(err.get("message", ""))[:500]
        return out
    content = obj.get("content")
    if not isinstance(content, list) or not isinstance(obj.get("model"), str):
        out["parse_error"] = "MALFORMED_RESPONSE"
        return out
    out["returned_model"] = obj["model"]
    out["stop_reason"] = obj.get("stop_reason")
    out["content_types"] = [b.get("type") if isinstance(b, dict) else None for b in content]
    out["has_fallback_block"] = "fallback" in out["content_types"]
    texts = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    if any(not isinstance(t, str) for t in texts):
        out["parse_error"] = "MALFORMED_RESPONSE"
        return out
    out["text"] = "".join(texts) if texts else None
    u = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
    details = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) else {}
    out["usage"] = {"input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens"),
                    "cache_creation_input_tokens": u.get("cache_creation_input_tokens"),
                    "cache_read_input_tokens": u.get("cache_read_input_tokens"),
                    "service_tier": u.get("service_tier"), "speed": u.get("speed"),
                    "inference_geo": u.get("inference_geo"),
                    "thinking_tokens": details.get("thinking_tokens"),
                    "iterations_types": [i.get("type") for i in u.get("iterations", []) if isinstance(i, dict)]
                    if isinstance(u.get("iterations"), list) else None}
    return out


def identity_check(p: dict) -> dict:
    """Frozen identity_validation from anthropic_frozen_config.json."""
    u = p.get("usage") or {}
    checks = {"model_exact": p.get("returned_model") == ab.MODEL_ID,
              "no_fallback_block": not p.get("has_fallback_block"),
              "speed_standard": u.get("speed") in (None, "standard"),
              "service_tier_standard": u.get("service_tier") in (None, "standard"),
              "no_fallback_iteration": "fallback_message" not in (u.get("iterations_types") or [])}
    return {**checks, "ok": all(checks.values())}


def call_cost_usd(usage: dict) -> float | None:
    """Billed cost at the frozen prices; None when usage is unknown."""
    pr = bm.PROVIDERS["anthropic"]["pricing_usd_per_mtok"]
    i, o = usage.get("input_tokens"), usage.get("output_tokens")
    if not isinstance(i, int) or not isinstance(o, int):
        return None
    cw = usage.get("cache_creation_input_tokens") or 0
    cr = usage.get("cache_read_input_tokens") or 0
    return (i * pr["input"] + o * pr["output"] + cw * pr["cache_write_5m"] + cr * pr["cache_read"]) / 1_000_000


# ------------------------------------------------------------------------------------------- execution
def execute(out_dir: Path, plan: list[dict], cfg: dict, cost: dict, transport: Transport, auth: Authorization,
            env: dict | None = None) -> list[dict]:
    """Spec 'Each call'. One attempt per signal, in order; never retries, resumes or re-sends."""
    if not isinstance(auth, Authorization):
        raise NotAuthorized("execute() needs an Authorization from authorize()")
    env = os.environ if env is None else env
    raw_dir = out_dir / RAW_DIR
    raw_dir.mkdir()
    log = run3.CallLog(out_dir / CALL_LOG)          # write-once, fsync'd, self-verifying (RC3 runner)
    upper = {x["request_sha256"]: x["upper_usd"] for x in cost["per_call"]}
    spent, done = 0.0, []
    try:
        for i, p in enumerate(plan):
            if ev.sha256_text(p["request"]) != cfg["selection"]["rc3_request_sha256"][i] or \
                    p["signal_id"] != cfg["calls"]["order"][i]:
                raise RuntimeError(f"call {i}: request differs from the frozen hash; aborting")
            log.verify(f"before call {i}")
            nxt = upper[p["request_sha256"]]
            if not ab.guard_allows(spent, nxt):
                log.append({"row": "BUDGET_STOP", "call_index": i, "signal_id": p["signal_id"], "utc": _now(),
                            "spent_usd": round(spent, 6), "next_upper_usd": nxt, "budget_usd": ab.HARD_BUDGET_USD})
                break
            body = build_body(cfg, p["request"])
            body_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            log.append({"row": "IN_FLIGHT", "call_index": i, "signal_id": p["signal_id"],
                        "request_sha256": p["request_sha256"], "body_sha256": _sha(body_bytes), "utc": _now()})
            log.verify(f"in-flight {i}")
            req_utc, t0 = _now(), time.perf_counter()
            status, rh, text, err, msg = None, {}, None, None, None
            try:
                status, rh, text = transport.send(cfg["request_template"]["url"], real_headers(cfg, env),
                                                  body_bytes, cfg["client"]["timeout_s"])
            except Exception as e:  # noqa: BLE001 — recorded exactly, never retried
                err, msg = error_class(e), bm.redact(str(e), env)[:500]
            latency = round(time.perf_counter() - t0, 3)
            raw_sha = raw_redacted = None
            if text is not None:
                safe = bm.redact(text, env)
                raw_redacted = safe != text
                with (raw_dir / f"{p['signal_id']}.txt").open("x", encoding="utf-8", newline="") as f:
                    f.write(safe)
                raw_sha = _sha(safe.encode("utf-8"))
            parsed = parse_response(status, text) if err is None else {}
            if err is None and parsed.get("parse_error"):
                err, msg = parsed["parse_error"], None
            elif err is None and parsed.get("api_error_type"):
                err, msg = "APIError", bm.redact(f"{parsed['api_error_type']}: {parsed.get('api_error_message')}",
                                                 env)
            ident = identity_check(parsed) if err is None else {"ok": None}
            v = ev.validate_output(parsed.get("text")) if err is None else None
            status_s = "ERROR" if err else ("VALID" if parsed.get("stop_reason") == "end_turn" and v.ok
                                            else "INVALID")
            c_usd = call_cost_usd(parsed.get("usage") or {})
            spent += c_usd if c_usd is not None else nxt          # unknown usage: assume worst case was billed
            row = {"row": "DONE", "call_index": i, "signal_id": p["signal_id"], "uid": p["uid"],
                   "request_sha256": p["request_sha256"], "c_input_sha256": p["c_input_sha256"],
                   "requested_model": cfg["request_template"]["body"]["model"],
                   "headers_sent": logged_headers(cfg), "settings": {k: v2 for k, v2 in body.items()
                                                                       if k != "messages"},
                   "request_utc": req_utc, "response_utc": _now(), "latency_s": latency,
                   "http_status": status, "request_id": rh.get("request-id"), "raw_sha256": raw_sha,
                   "raw_redacted": raw_redacted,
                   "text_sha256": ev.sha256_text(parsed["text"]) if parsed.get("text") is not None else None,
                   "returned_model": parsed.get("returned_model"), "stop_reason": parsed.get("stop_reason"),
                   "content_types": parsed.get("content_types"), "usage": parsed.get("usage") or {},
                   "identity": ident, "completion_status": status_s,
                   "schema_failure": None if v is None else v.failure,
                   "cost_usd": None if c_usd is None else round(c_usd, 6),
                   "cost_basis": "usage x frozen prices" if c_usd is not None else "unknown (upper bound charged)",
                   "spent_usd_after": round(spent, 6), "error_class": err, "error_message": msg,
                   "retries": 0, "repairs": 0, "re_prompts": 0}
            # The log handle writes at its own offset, so a foreign append made while the request was in flight
            # would be overwritten by this row instead of detected: verify first.
            log.verify(f"before DONE {i}")
            log.append(row)
            log.verify(f"after call {i}")
            done.append(row)
            print(f"[anthropic] {i + 1}/{len(plan)} {p['signal_id']} {status_s} latency={latency}s "
                  f"cost={row['cost_usd']} spent={round(spent, 4)}", flush=True)
    finally:
        log.close()
    return done


# ------------------------------------------------------------------------------------------- evaluation (offline)
def load_log(out_dir: Path) -> list[dict]:
    return [json.loads(x) for x in (out_dir / CALL_LOG).read_text(encoding="utf-8").splitlines()]


def log_state(rows: list[dict]) -> dict:
    inflight = {r["call_index"] for r in rows if r["row"] == "IN_FLIGHT"}
    doneidx = {r["call_index"] for r in rows if r["row"] == "DONE"}
    return {"interrupted_calls": sorted(inflight - doneidx), "done_without_in_flight": sorted(doneidx - inflight),
            "budget_stop": [r for r in rows if r["row"] == "BUDGET_STOP"],
            "duplicate_done": len(doneidx) != sum(r["row"] == "DONE" for r in rows)}


def response_text(out_dir: Path, row: dict) -> str | None:
    """Re-derive the evaluated text from the raw HTTP body written once on disk (and check it against the log)."""
    f = out_dir / RAW_DIR / f"{row['signal_id']}.txt"
    if row.get("raw_sha256") is None:
        return None
    body = f.read_text(encoding="utf-8")
    if _sha(body.encode("utf-8")) != row["raw_sha256"]:
        raise RuntimeError(f"raw response for {row['signal_id']} changed on disk")
    p = parse_response(row["http_status"], body)
    t = p.get("text")
    if (t is None) != (row.get("text_sha256") is None) or (t is not None and ev.sha256_text(t) != row["text_sha256"]):
        raise RuntimeError(f"evaluated text for {row['signal_id']} does not match the log")
    return t if row["error_class"] is None else None


def observed_identity(done: list[dict], fi: dict) -> dict:
    models = {r.get("returned_model") for r in done if r["error_class"] is None}
    ident_ok = all(r["identity"].get("ok") for r in done if r["error_class"] is None)
    settings = [r["settings"] for r in done]
    s0 = settings[0] if settings else None
    frozen_settings = {"max_tokens": fi["options"]["max_tokens"], "model": fi["model_id"],
                       "output_config": {"effort": fi["options"]["effort"]}}
    hdr_ok = all(r["headers_sent"].get("anthropic-version") == fi["options"]["anthropic_version"] for r in done)
    return {"model_id": fi["model_id"] if ident_ok and models <= {fi["model_id"]} else sorted(map(str, models)),
            "model_digest": None,
            "options": fi["options"] if s0 == frozen_settings and all(s == s0 for s in settings) and hdr_ok
            else "DRIFT",
            "think": fi["think"], "output_json_schema_sha256": None,
            "n_calls": len(done), "call_order": [r["signal_id"] for r in done],
            "rc3_request_sha256": [r["request_sha256"] for r in done],
            "retries": sum(r["retries"] for r in done), "repairs": sum(r["repairs"] for r in done),
            "re_prompts": sum(r["re_prompts"] for r in done)}


def evaluate(out_dir: Path, rows: list[dict], plan: list[dict], cfg: dict) -> dict:
    done = [r for r in rows if r["row"] == "DONE"]
    docs = {p["signal_id"]: p["doc"] for p in plan}
    per, all_claims, invalid = [], [], 0
    for r in done:
        text = response_text(out_dir, r)
        res = rc3.evaluate_response(text, docs[r["signal_id"]]) if text is not None else \
            {"schema_valid": False, "failure": r["error_class"] or "NO_TEXT", "claims": []}
        if r["completion_status"] != "VALID" and res["schema_valid"]:
            res = {"schema_valid": False, "failure": f"STOP_REASON_{r['stop_reason']}", "claims": []}
        invalid += not res["schema_valid"]
        all_claims += res["claims"]
        m = rc3.metrics(res["claims"], 1, int(not res["schema_valid"]))
        x = ab.extra_metrics(text if res["schema_valid"] else None, docs[r["signal_id"]])
        per.append({"signal_id": r["signal_id"], "uid": r["uid"], "completion_status": r["completion_status"],
                    "schema_failure": res["failure"], **rc3._compact(m),
                    "strict_t_pointer_consistency": am.strict_consistency(m), "additional": x,
                    "latency_s": r["latency_s"], "usage": r["usage"], "cost_usd": r["cost_usd"],
                    "identity_ok": r["identity"].get("ok"), "claims": res["claims"]})
    agg = rc3.metrics(all_claims, len(done), invalid)
    fi = cfg["frozen_identity"]
    oi = observed_identity(done, fi)
    st = log_state(rows)
    if st["interrupted_calls"] or st["budget_stop"] or st["duplicate_done"] or st["done_without_in_flight"]:
        oi = {**oi, "n_calls": f"INCOMPLETE {oi['n_calls']}"}                # forces identity drift -> VOID
    d = am.decide(agg, ran=True, observed_identity=oi, frozen=fi)
    add = [p["additional"] for p in per]
    tot = lambda k: sum((a.get(k) or 0) for a in add)  # noqa: E731
    costs = [r["cost_usd"] for r in done]
    return {"aggregate": {**rc3._compact(agg), "strict_t_pointer_consistency": am.strict_consistency(agg)},
            "additional": {"responses_valid": sum(a["response_valid"] for a in add), "responses": len(add),
                           "evidence_refs": tot("refs"), "evidence_refs_resolving": tot("refs_resolving"),
                           "claims": tot("claims"), "claims_fully_grounded": tot("claims_fully_grounded"),
                           "numeric_claims": tot("numeric_claims"),
                           "unsupported_numeric_claims": tot("unsupported_numeric_claims"),
                           "contradicting_claims": tot("contradicting_claims")},
            "usage_totals": {k: sum((r["usage"].get(k) or 0) for r in done)
                             for k in ("input_tokens", "output_tokens", "thinking_tokens")},
            "latency_s_total": round(sum(r["latency_s"] for r in done), 3),
            "cost_usd_total_known": round(sum(c for c in costs if c is not None), 6),
            "calls_with_unknown_cost": sum(c is None for c in costs),
            "per_signal": per, "decision": d, "observed_identity": oi, "frozen_identity": fi, "log_state": st,
            "thresholds": {"primary": am.PRIMARY, "safety": am.SAFETY, "min_parsed": am.MIN_PARSED}}


def _r(x: dict) -> str:
    return run3._r(x)


def evaluation_md(e: dict, run_id: str) -> str:
    a, d, x = e["aggregate"], e["decision"], e["additional"]
    L = [f"# Anthropic evaluation — run `{run_id}` (`{ab.MODEL_ID}`)", "",
         f"**Decision: {d['decision']}** (amendment 01 decide(), unmodified). Primary {d['primary']}, safety "
         f"{d['safety']}, identity drift {d['identity_drift'] or 'none'}.", "",
         "## Addressing (decides)", "",
         f"- t_pointer_consistency {_r(a['t_pointer_consistency'])} (>= 90%)",
         f"- invalid_pointer_rate {_r(a['invalid_pointer_rate'])} (<= 5%)",
         f"- parsed numeric claims {a['parsed_numeric_claims']} of {a['total_numeric_claims']} (min {am.MIN_PARSED})",
         "", "## Numeric extraction (report only)", "",
         f"- t_value_accuracy {_r(a['t_value_accuracy'])}; pointer_value_accuracy {_r(a['pointer_value_accuracy'])}",
         f"- claims contradicting their cited evidence {x['contradicting_claims']}; unsupported numeric claims "
         f"{x['unsupported_numeric_claims']} of {x['numeric_claims']}", "",
         "## Diagnostics and grounding (report only)", "",
         f"- parse_failure_rate {_r(a['parse_failure_rate'])}; strict consistency "
         f"{_r(a['strict_t_pointer_consistency'])}; offsets {a['offset_class']}",
         f"- evidence refs resolving {x['evidence_refs_resolving']}/{x['evidence_refs']}; fully grounded claims "
         f"{x['claims_fully_grounded']}/{x['claims']}; valid responses {x['responses_valid']}/{x['responses']}",
         f"- tokens {e['usage_totals']}; latency {e['latency_s_total']} s; cost ${e['cost_usd_total_known']:.4f} "
         f"(+{e['calls_with_unknown_cost']} calls with unknown cost)", "",
         "| Signal | status | parsed | consistency | invalid | t-value | pointer-value | contradictions | latency s | "
         "cost $ |", "|---|---|---:|---|---|---|---|---:|---:|---:|"]
    for s in e["per_signal"]:
        L.append(f"| {s['signal_id']} | {s['completion_status']} | {s['parsed_numeric_claims']} | "
                 f"{_r(s['t_pointer_consistency'])} | {_r(s['invalid_pointer_rate'])} | {_r(s['t_value_accuracy'])} | "
                 f"{_r(s['pointer_value_accuracy'])} | {s['additional']['contradicting_claims']} | {s['latency_s']} | "
                 f"{s['cost_usd']} |")
    L += ["", "Addressing success is not evidence of trading utility. Not pooled with Qwen3 or RC3 runs.", ""]
    return "\n".join(L)


def integrity(before: dict) -> dict:
    after = snapshot()
    return {"protected_unchanged": before["protected"] == after["protected"],
            "design_unchanged": before["design"] == after["design"],
            "prior_designs_unchanged": before["prior"] == after["prior"],
            "rc3_design_and_void_run_unchanged": before["rc3"] == after["rc3"],
            "protected_files": len(after["protected"])}


def snapshot() -> dict:
    return {"protected": rc3.protected_hashes(),
            "design": {n: _sha((ab.design_dir() / n).read_bytes()) for n in ab.OUTPUTS},
            "prior": ab.prior_design_hashes(), "rc3": run3.file_hashes(rc3.design_dir())}


def finalize(out_dir: Path, run_id: str, plan: list[dict], cfg: dict, before: dict, manifest: dict | None) -> dict:
    """Write the result files once. Works for complete and interrupted runs (the latter decide VOID)."""
    existing = [n for n in RESULT_FILES if (out_dir / n).exists()]
    if existing:
        raise SystemExit(f"STOP: {existing} already exist; results are write-once")
    rows = load_log(out_dir)
    e = evaluate(out_dir, rows, plan, cfg)

    def w(name: str, text: str) -> None:
        with (out_dir / name).open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    if manifest is not None:
        w("anthropic_run_manifest.json", bm._json(manifest))
    w("anthropic_evaluation.json", bm._json(e))
    w("anthropic_evaluation.md", evaluation_md(e, run_id))
    integ = integrity(before)
    integ.update({"run_id": run_id, "log_state": e["log_state"], "model_calls_by_finalize": 0})
    w("anthropic_final_report.md", final_report_md(run_id, e, integ))
    integ["run_files_sha256"] = run3.file_hashes(out_dir)          # all but this report itself
    w("anthropic_integrity_report.json", bm._json(integ))
    return e


def final_report_md(run_id: str, e: dict, integ: dict) -> str:
    d, st = e["decision"], e["log_state"]
    done = e["per_signal"]
    return "\n".join([
        f"# Anthropic-only benchmark — final report (`{run_id}`)", "",
        f"- **Decision: {d['decision']}** (primary {d['primary']}, safety {d['safety']}; identity drift "
        f"{d['identity_drift'] or 'none'}).",
        f"- Calls completed {len(done)}/12; interrupted {st['interrupted_calls'] or 'none'}; budget stop "
        f"{'yes' if st['budget_stop'] else 'no'}; retries/repairs/re-prompts 0.",
        f"- Cost ${e['cost_usd_total_known']:.4f} at frozen prices (+{e['calls_with_unknown_cost']} unknown); "
        f"tokens {e['usage_totals']}.",
        f"- Integrity: protected {integ['protected_unchanged']}, design {integ['design_unchanged']}, earlier designs "
        f"{integ['prior_designs_unchanged']}, RC3 design + VOID run {integ['rc3_design_and_void_run_unchanged']}.", "",
        evaluation_md(e, run_id).split("\n", 2)[2], "",
        "## Limitations", "",
        "- One nondeterministic sample per signal; 12 signals; automated evaluation only; effort 'low' is not "
        "equivalent to Qwen3 or other providers' settings.",
        "- Says nothing about trading usefulness; human grading and utility evaluation are separate later stages.",
        "- No further run is started automatically; owner review is required.", ""])


# ------------------------------------------------------------------------------------------- commands
def _locks(out_root: Path, run_id: str):
    aupf = _load("aupf_anth", "scripts/ai_utility_pilot_full.py")
    import contextlib
    stack = contextlib.ExitStack()
    try:
        for p in (out_root / DESIGN_LOCK, out_root / f"{run_id}.run.lock"):
            stack.enter_context(aupf.OwnershipLock(p, run_id=run_id, mode="anthropic-run"))
    except BaseException:
        stack.close()
        raise
    return stack


def do_run(auth: Authorization, transport: Transport, *, run_id: str | None = None, env: dict | None = None,
           lock_root: Path | None = None) -> tuple[Path, dict]:
    env = os.environ if env is None else env
    run_id = run_id or "anthropic-run_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    root = runs_root()
    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"STOP: a run already exists under {root} (authorization covers ONE run)")
    if isinstance(transport, HttpxTransport):
        require_transport_approval(auth)            # the deviation is never approved by default
    with _locks(lock_root or rc3.OUT_ROOT, run_id):
        before = snapshot()
        checks, plan, cfg, cost = preflight(env)
        bad = preflight_failures(checks, need_key=True)
        if bad:
            raise SystemExit(f"STOP: preflight failed {bad}; nothing sent or written")
        if _sha(config_path().read_bytes()) != auth.config_sha256:
            raise SystemExit("STOP: frozen config changed after authorization")
        out_dir = root / run_id
        out_dir.mkdir(parents=True)
        t0 = _now()
        rows = execute(out_dir, plan, cfg, cost, transport, auth, env)
        manifest = {"run_id": run_id, "design_id": ab.DESIGN_ID, "authorization_config_sha256": auth.config_sha256,
                    "started_utc": t0, "ended_utc": _now(), "preflight": checks,
                    "transport": type(transport).__name__, "calls_done": len(rows),
                    "transport_amendment_sha256": auth.transport_amendment_sha256,
                    "scripts_sha256": {p: _sha((ROOT / p).read_bytes()) for p in
                                       (SCRIPT_REL, ab.SCRIPT_REL, bm.SCRIPT_REL, rc3.SCRIPT_REL, am.SCRIPT_REL)}}
        e = finalize(out_dir, run_id, plan, cfg, before, manifest)
    return out_dir, e


def do_finalize(run_id: str) -> dict:
    """Offline finalization of an interrupted run (no manifest written by the runner)."""
    out_dir = runs_root() / run_id
    before = snapshot()
    _, plan, cfg, _ = preflight({})
    return finalize(out_dir, run_id, plan, cfg, before, None)


def do_verify(run_id: str) -> bool:
    out_dir = runs_root() / run_id
    _, plan, cfg, _ = preflight({})
    e = evaluate(out_dir, load_log(out_dir), plan, cfg)
    same = (out_dir / "anthropic_evaluation.json").read_text(encoding="utf-8") == bm._json(e)
    integ = json.loads((out_dir / "anthropic_integrity_report.json").read_text(encoding="utf-8"))
    files_ok = {k: v for k, v in run3.file_hashes(out_dir).items() if k != "anthropic_integrity_report.json"} == \
        integ["run_files_sha256"]
    print(f"evaluation_reproduces={same} run_files_unchanged={files_ok} decision={e['decision']['decision']}")
    return same and files_ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Anthropic-only benchmark runner (NOT authorized to run)")
    ap.add_argument("command", nargs="?", default="preflight", choices=("preflight", "verify", "finalize", "run"))
    ap.add_argument("--run-id")
    ap.add_argument("--authorized-by-owner", action="store_true")
    ap.add_argument("--config-sha256")
    ap.add_argument("--approve-transport-amendment", metavar="SHA256",
                    help="owner approval of the PROPOSED amendment 01 (httpx instead of the SDK); never a default")
    a = ap.parse_args()
    if a.command == "preflight":
        c, _, _, cost = preflight()
        bad = preflight_failures(c, need_key=False)
        print(json.dumps({k: c[k] for k in OFFLINE_KEYS}, sort_keys=True))
        print(f"offline_preflight_ok={not bad} api_key_present={c['api_key_present']} "
              f"upper_total_usd={cost['upper_total_usd']} budget_usd={ab.HARD_BUDGET_USD} network_used=False")
        sys.exit(1 if bad else 0)
    if a.command in ("verify", "finalize"):
        if not a.run_id:
            sys.exit("--run-id required")
        if a.command == "verify":
            sys.exit(0 if do_verify(a.run_id) else 1)
        print(f"decision={do_finalize(a.run_id)['decision']['decision']}")
        return
    try:
        auth = authorize(a.authorized_by_owner, a.config_sha256, a.approve_transport_amendment)
        require_transport_approval(auth)
    except NotAuthorized as e:
        sys.exit(f"REFUSED: {e}. No request was sent.")
    out_dir, e = do_run(auth, HttpxTransport())
    print(f"[anthropic] decision={e['decision']['decision']} run_dir={out_dir}")


if __name__ == "__main__":
    main()
