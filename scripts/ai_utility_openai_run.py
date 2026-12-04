"""Runner for the OpenAI-only benchmark (`openai-only-benchmark-v1`), per openai_runner_spec.md.

IMPLEMENTED OFFLINE — NOT AUTHORIZED TO RUN. Nothing here sends a request unless ALL of the following hold:
  * command `run` (the default command is the offline `preflight`),
  * `--authorized-by-owner` AND `--config-sha256 <sha256 of openai_frozen_config.json>` (exact match)
    AND `--runner-sha256 <sha256 of this file>` (exact match, never a pre-hardening version)
    AND `--run-id openai-run_<UTC yyyymmddThhmmssZ>` that does not exist yet (one authorization = one run id),
  * not running under pytest (the real HTTP transport refuses to be built there),
  * OPENAI_API_KEY present, both OS locks free, the full offline preflight passes, and every earlier run under
    runs/ is finalized, byte-unchanged, not interrupted and observed ZERO model responses (prior_run_problems).

Transport: raw HTTPS via the installed `httpx` with retries 0, redirects not followed, timeout 900 s, non-streaming —
exactly the frozen `client` block of openai_frozen_config.json (the spec names no SDK).

    python scripts/ai_utility_openai_run.py preflight                 # offline, no key value read, no network
    python scripts/ai_utility_openai_run.py prepare [--run-id <id>]   # offline, writes nothing; prints the command
    python scripts/ai_utility_openai_run.py verify --run-id <id>      # offline re-evaluation of a finished run
    python scripts/ai_utility_openai_run.py finalize --run-id <id>    # offline, for an interrupted run (VOID)
    python scripts/ai_utility_openai_run.py run --run-id <id> --config-sha256 <sha> --runner-sha256 <sha> \
        --authorized-by-owner                                         # FUTURE ONLY, owner types it
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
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


od = _load("auod_run", "scripts/ai_utility_openai_benchmark_design.py")
ab, bm, run3, am, rc3 = od.ab, od.bm, od.run, od.am, od.rc3

SCRIPT_REL = "scripts/ai_utility_openai_run.py"
RUNS_DIR = "runs"
RAW_DIR = "raw_responses"
CALL_LOG = "openai_call_log.jsonl"
RESULT_FILES = ("openai_run_manifest.json", "openai_evaluation.json", "openai_evaluation.md",
                "openai_integrity_report.json", "openai_final_report.md")
DESIGN_LOCK = f"{od.DIR_NAME}.run.lock"
KEY_ENV = od.KEY_ENV
FORBIDDEN_TIERS = ("fast", "priority", "ultrafast", "flex")
AUTH_FAIL_STATUSES = (401, 403)          # stop after the first such response, at any call index; never retried
# Runner versions whose evaluation defaulted the observed model id to the frozen one when no call answered
# (e.g. openai-run_20261204T125438Z: 12x HTTP 401). Used ONLY so `verify` can reproduce such an already-finalized run
# byte-for-byte; every new evaluation uses the strict rule. Matched against the run manifest's recorded runner hash.
LEGACY_IDENTITY_RUNNER_SHA256 = frozenset({"97cc2f8dc892a39daf458ee5069e71e4fe91c2c313c33f88c81a98181509c39c"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def runs_root() -> Path:
    return od.design_dir() / RUNS_DIR


def config_path() -> Path:
    return od.design_dir() / "openai_frozen_config.json"


def load_frozen() -> tuple[dict, dict]:
    cfg = json.loads(config_path().read_text(encoding="utf-8"))
    cost = json.loads((od.design_dir() / "openai_cost_estimate.json").read_text(encoding="utf-8"))
    return cfg, cost


# ------------------------------------------------------------------------------------------- preflight (offline)
def preflight(env: dict | None = None) -> tuple[dict, list[dict], dict, dict]:
    """Spec step 2. Offline; reads only the PRESENCE of the key. Returns (checks, plan, cfg, cost)."""
    env = os.environ if env is None else env
    c: dict = {}
    with bm.no_network():
        built = od.build()                     # re-derives requests, frozen refs, protected and prior-design hashes
        d = od.design_dir()
        c["design_bytes_equal_rebuild"] = all((d / n).is_file() and (d / n).read_text(encoding="utf-8") == built[n]
                                              for n in od.OUTPUTS)
        cfg, cost = load_frozen()
        plan, _, _ = bm.frozen_plan()
        c["frozen_refs_and_prior_designs_ok"] = (bm.frozen_refs() | od.prior_design_hashes()) == \
            cfg["frozen_refs_sha256"]
    c["status_design_ready"] = cfg["status"] == "OPENAI_DESIGN_READY" and not cfg["blockers"]
    c["request_hashes_ok"] = len(plan) == 12 and \
        [ev.sha256_text(p["request"]) for p in plan] == cfg["selection"]["rc3_request_sha256"]
    c["order_ok"] = [p["signal_id"] for p in plan] == cfg["calls"]["order"] == cfg["frozen_identity"]["call_order"]
    c["template_valid"] = od.validate_request_template(cfg["request_template"]) == [] and \
        cfg["request_template"] == json.loads(json.dumps(od.REQUEST_TEMPLATE))
    c["protected_ok"] = rc3.protected_hashes() == cfg["protected_sha256"]
    c["budget_within"] = cost["budget_status"] == "WITHIN_BUDGET" and cost["upper_total_usd"] <= od.HARD_BUDGET_USD \
        and cost["hard_budget_usd"] == od.HARD_BUDGET_USD == cfg["budget"]["hard_budget_usd"]
    c["upper_per_call_ok"] = [x["request_sha256"] for x in cost["per_call"]] == cfg["selection"]["rc3_request_sha256"]
    cl = cfg["client"]
    c["no_retry_policy"] = cfg["calls"]["retries"] == cfg["calls"]["repairs"] == cfg["calls"]["re_prompts"] == 0 \
        and cl["max_retries"] == 0 and cl["follow_redirects"] is False and cl["stream"] is False \
        and cl["background"] is False
    c["api_key_present"] = bool(env.get(KEY_ENV))
    return c, plan, cfg, cost


OFFLINE_KEYS = ("design_bytes_equal_rebuild", "frozen_refs_and_prior_designs_ok", "status_design_ready",
                "request_hashes_ok", "order_ok", "template_valid", "protected_ok", "budget_within",
                "upper_per_call_ok", "no_retry_policy")


def preflight_failures(c: dict, *, need_key: bool) -> list[str]:
    bad = [k for k in OFFLINE_KEYS if c.get(k) is not True]
    if need_key and not c.get("api_key_present"):
        bad.append("api_key_present")
    return bad


# ------------------------------------------------------------------------------------------- authorization
class NotAuthorized(RuntimeError):
    pass


_GATE = object()


class Authorization:
    """Proof that the owner-supplied gate was passed for ONE run id. Only `authorize()` creates one."""
    __slots__ = ("config_sha256", "run_id", "runner_sha256")

    def __init__(self, token: object, config_sha256: str, run_id: str | None = None,
                 runner_sha256: str | None = None):
        if token is not _GATE:
            raise NotAuthorized("Authorization is created only by authorize()")
        self.config_sha256, self.run_id, self.runner_sha256 = config_sha256, run_id, runner_sha256


RUN_ID_RE = r"^openai-run_\d{8}T\d{6}Z$"                  # runner spec step 1: openai-run_<UTC yyyymmddThhmmssZ>


def runner_sha256() -> str:
    return _sha((ROOT / SCRIPT_REL).read_bytes())


def prior_run_problems(root: Path) -> list[str]:
    """Spec step 1 'refuse if a run exists', narrowed so a run that observed NO model output can be followed by a
    separately authorized one. Every existing run must be finalized, byte-unchanged since finalization, not
    interrupted, and contain zero successful model responses. Once any run has observed model output the benchmark
    has data and no further run is allowed (no re-sampling)."""
    if not root.exists():
        return []
    bad = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            bad.append(f"{d.name}: unexpected file in runs/")
            continue
        ip = d / "openai_integrity_report.json"
        if not ip.is_file() or not (d / "openai_evaluation.json").is_file() or not (d / CALL_LOG).is_file():
            bad.append(f"{d.name}: not finalized (finalize it first)")
            continue
        integ = json.loads(ip.read_text(encoding="utf-8"))
        if {k: v for k, v in run3.file_hashes(d).items() if k != ip.name} != integ.get("run_files_sha256"):
            bad.append(f"{d.name}: run files changed since finalization")
            continue
        rows = load_log(d)
        answered = sum(r["row"] == "DONE" and r.get("error_class") is None for r in rows)
        if answered:
            bad.append(f"{d.name}: {answered} model response(s) observed; the benchmark has data, no further run")
        if log_state(rows)["interrupted_calls"]:
            bad.append(f"{d.name}: interrupted call(s), possibly answered and billed; no further run")
    return bad


def run_id_problems(run_id: str | None, root: Path) -> list[str]:
    if not isinstance(run_id, str) or re.match(RUN_ID_RE, run_id) is None:
        return [f"run id {run_id!r} must match {RUN_ID_RE}"]
    bad = []
    if (root / run_id).exists():
        bad.append(f"run id {run_id} already exists (each authorization covers ONE run id; never re-executed)")
    return bad + prior_run_problems(root)


def authorize(authorized_by_owner: bool, config_sha256: str | None, run_id: str | None = None,
              runner_sha256_: str | None = None) -> Authorization:
    """Owner flag + exact frozen-config sha + exact hardened-runner sha + one explicit, unused run id."""
    if not authorized_by_owner:
        raise NotAuthorized("run requires --authorized-by-owner (explicit owner authorization)")
    actual = _sha(config_path().read_bytes())
    if config_sha256 != actual:
        raise NotAuthorized("run requires --config-sha256 equal to the sha256 of openai_frozen_config.json")
    rs = runner_sha256()
    if rs in LEGACY_IDENTITY_RUNNER_SHA256:
        raise NotAuthorized("this runner version predates the 401/403 fail-fast and strict identity hardening")
    if runner_sha256_ != rs:
        raise NotAuthorized(f"run requires --runner-sha256 equal to the sha256 of {SCRIPT_REL}")
    bad = run_id_problems(run_id, runs_root())
    if bad:
        raise NotAuthorized("; ".join(bad))
    return Authorization(_GATE, actual, run_id, rs)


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
    n = type(e).__name__
    if "Timeout" in n or isinstance(e, TimeoutError):
        return "Timeout"
    if "Connect" in n or isinstance(e, ConnectionError):
        return "ConnectionError"
    return n


# ------------------------------------------------------------------------------------------- request / response
def build_body(cfg: dict, request_text: str) -> dict:
    body = json.loads(json.dumps(cfg["request_template"]["body"]))
    body["input"] = [{"role": "user", "content": request_text}]
    return body


def real_headers(cfg: dict, env: dict) -> dict:
    """Only here is the key value read; the returned dict is never logged."""
    h = dict(cfg["request_template"]["headers"])
    h["authorization"] = f"Bearer {env[KEY_ENV]}"
    return h


def logged_headers(cfg: dict) -> dict:
    return dict(cfg["request_template"]["headers"])        # placeholder `Bearer <$OPENAI_API_KEY>` only


def parse_response(status: int | None, text: str | None) -> dict:
    """Parse a Responses API reply. Never repairs; malformed input is classified, not fixed."""
    out = {"http_status": status, "json_ok": False, "api_error_type": None, "api_error_code": None,
           "response_id": None, "returned_model": None, "status": None, "incomplete_reason": None, "text": None,
           "refusal": None, "output_types": [], "service_tier": None, "echo_effort": None,
           "echo_max_output_tokens": None, "usage": {}}
    try:
        obj = json.loads(text) if text is not None else None
    except ValueError:
        obj = None
    if not isinstance(obj, dict):
        out["parse_error"] = "MALFORMED_RESPONSE"
        return out
    out["json_ok"] = True
    if status != 200 or isinstance(obj.get("error"), dict):
        err = obj.get("error") if isinstance(obj.get("error"), dict) else {}
        out["api_error_type"] = err.get("type") or f"HTTP_{status}"
        out["api_error_code"] = err.get("code")
        out["api_error_message"] = str(err.get("message", ""))[:500]
        return out
    output = obj.get("output")
    if not isinstance(output, list) or not isinstance(obj.get("model"), str) or not isinstance(obj.get("status"), str):
        out["parse_error"] = "MALFORMED_RESPONSE"
        return out
    out.update(response_id=obj.get("id"), returned_model=obj["model"], status=obj["status"],
               service_tier=obj.get("service_tier"), echo_max_output_tokens=obj.get("max_output_tokens"))
    if isinstance(obj.get("reasoning"), dict):
        out["echo_effort"] = obj["reasoning"].get("effort")
    inc = obj.get("incomplete_details")
    out["incomplete_reason"] = inc.get("reason") if isinstance(inc, dict) else None
    texts, refusals = [], []
    for item in output:
        if not isinstance(item, dict):
            out["parse_error"] = "MALFORMED_RESPONSE"
            return out
        out["output_types"].append(item.get("type"))
        if item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            out["parse_error"] = "MALFORMED_RESPONSE"
            return out
        for part in content:
            if not isinstance(part, dict):
                out["parse_error"] = "MALFORMED_RESPONSE"
                return out
            if part.get("type") == "output_text":
                if not isinstance(part.get("text"), str):
                    out["parse_error"] = "MALFORMED_RESPONSE"
                    return out
                texts.append(part["text"])
            elif part.get("type") == "refusal":
                refusals.append(str(part.get("refusal", "")))
    out["text"] = "".join(texts) if texts else None
    out["refusal"] = "".join(refusals)[:500] if refusals else None
    u = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
    ind = u.get("input_tokens_details") if isinstance(u.get("input_tokens_details"), dict) else {}
    outd = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) else {}
    out["usage"] = {"input_tokens": u.get("input_tokens"), "cached_tokens": ind.get("cached_tokens"),
                    "output_tokens": u.get("output_tokens"), "reasoning_tokens": outd.get("reasoning_tokens"),
                    "total_tokens": u.get("total_tokens")}
    return out


def identity_check(p: dict, first_model: str | None) -> dict:
    """Frozen identity_validation of openai_frozen_config.json, for one parsed 200 response.
    Fails (never passes) unless the response was a successful, well-formed 200 carrying a returned model id."""
    m = p.get("returned_model")
    checks = {"successful_response": p.get("http_status") == 200 and p.get("json_ok") is True
              and not p.get("parse_error") and p.get("api_error_type") is None,
              "model_rule": isinstance(m, str) and re.match(od.RETURNED_MODEL_RE, m) is not None,
              "model_same_as_first": first_model is None or m == first_model,
              "service_tier_allowed": p.get("service_tier") not in FORBIDDEN_TIERS,
              "effort_echo_ok": p.get("echo_effort") in (None, od.EFFORT),
              "max_output_tokens_echo_ok": p.get("echo_max_output_tokens") in (None, od.MAX_OUTPUT_TOKENS)}
    return {**checks, "ok": all(checks.values())}


def call_cost_usd(usage: dict) -> float | None:
    """Billed cost at the frozen Standard prices (reasoning tokens are inside output_tokens); None if unknown."""
    i, o = usage.get("input_tokens"), usage.get("output_tokens")
    if not isinstance(i, int) or not isinstance(o, int) or isinstance(i, bool) or isinstance(o, bool):
        return None
    pr = od.PRICE
    cached = usage.get("cached_tokens") if isinstance(usage.get("cached_tokens"), int) else 0
    cached = min(max(cached, 0), i)
    if i > pr["long_context_threshold_input_tokens"]:
        return ((i - cached) * pr["long_input"] + cached * pr["cached_input"] * 2 + o * pr["long_output"]) / 1e6
    return ((i - cached) * pr["input"] + cached * pr["cached_input"] + o * pr["output"]) / 1e6


def classify(parsed: dict, err: str | None) -> tuple[str, str | None]:
    """(completion_status, reason). Only 'completed' + text + no refusal reaches the strict validator."""
    if err:
        return "ERROR", err
    if parsed.get("status") != "completed":
        return "INVALID", f"STATUS_{parsed.get('status')}:{parsed.get('incomplete_reason')}"
    if parsed.get("refusal") is not None:
        return "INVALID", "REFUSAL"
    if parsed.get("text") is None:
        return "INVALID", "NO_TEXT"
    v = ev.validate_output(parsed["text"])
    return ("VALID", None) if v.ok else ("INVALID", v.failure)


# ------------------------------------------------------------------------------------------- execution
def execute(out_dir: Path, plan: list[dict], cfg: dict, cost: dict, transport: Transport, auth: Authorization,
            env: dict | None = None) -> list[dict]:
    """Spec step 3-4. One attempt per signal, in order; never retries, resumes or re-sends."""
    if not isinstance(auth, Authorization):
        raise NotAuthorized("execute() needs an Authorization from authorize()")
    env = os.environ if env is None else env
    raw_dir = out_dir / RAW_DIR
    raw_dir.mkdir()
    log = run3.CallLog(out_dir / CALL_LOG)
    upper = {x["request_sha256"]: x["upper_usd"] for x in cost["per_call"]}
    spent, done, first_model = 0.0, [], None
    try:
        for i, p in enumerate(plan):
            if ev.sha256_text(p["request"]) != cfg["selection"]["rc3_request_sha256"][i] or \
                    p["signal_id"] != cfg["calls"]["order"][i]:
                raise RuntimeError(f"call {i}: request differs from the frozen hash; aborting")
            log.verify(f"before call {i}")
            nxt = upper[p["request_sha256"]]
            if not od.guard_allows(spent, nxt):
                log.append({"row": "BUDGET_STOP", "call_index": i, "signal_id": p["signal_id"], "utc": _now(),
                            "spent_usd": round(spent, 6), "next_upper_usd": nxt, "budget_usd": od.HARD_BUDGET_USD})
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
            raw_sha = raw_redacted = safe = None
            if text is not None:
                safe = bm.redact(text, env)
                raw_redacted = safe != text
                with (raw_dir / f"{p['signal_id']}.txt").open("x", encoding="utf-8", newline="") as f:
                    f.write(safe)
                raw_sha = _sha(safe.encode("utf-8"))
            parsed = parse_response(status, safe) if err is None else {}   # parse what is persisted (redacted)
            if err is None and parsed.get("parse_error"):
                err = parsed["parse_error"]
            elif err is None and parsed.get("api_error_type"):
                err, msg = "APIError", bm.redact(f"{parsed['api_error_type']} ({parsed.get('api_error_code')}): "
                                                 f"{parsed.get('api_error_message')}", env)
            ident = identity_check(parsed, first_model) if err is None else {"ok": None}
            if err is None and first_model is None:
                first_model = parsed["returned_model"]
            status_s, reason = classify(parsed, err)
            c_usd = call_cost_usd(parsed.get("usage") or {})
            spent += c_usd if c_usd is not None else nxt          # unknown usage: worst case counted as billed
            row = {"row": "DONE", "call_index": i, "signal_id": p["signal_id"], "uid": p["uid"],
                   "request_sha256": p["request_sha256"], "c_input_sha256": p["c_input_sha256"],
                   "requested_model": cfg["request_template"]["body"]["model"], "headers_sent": logged_headers(cfg),
                   "settings": {k: v for k, v in body.items() if k != "input"},
                   "request_utc": req_utc, "response_utc": _now(), "latency_s": latency,
                   "http_status": status, "request_id": rh.get("x-request-id"),
                   "response_id": parsed.get("response_id"), "raw_sha256": raw_sha, "raw_redacted": raw_redacted,
                   "text_sha256": ev.sha256_text(parsed["text"]) if parsed.get("text") is not None else None,
                   "returned_model": parsed.get("returned_model"), "response_status": parsed.get("status"),
                   "incomplete_reason": parsed.get("incomplete_reason"), "refusal": parsed.get("refusal"),
                   "output_types": parsed.get("output_types"), "service_tier": parsed.get("service_tier"),
                   "usage": parsed.get("usage") or {}, "identity": ident, "completion_status": status_s,
                   "invalid_reason": reason, "cost_usd": None if c_usd is None else round(c_usd, 6),
                   "cost_basis": "usage x frozen prices" if c_usd is not None else "unknown (upper bound charged)",
                   "spent_usd_after": round(spent, 6), "error_class": err, "error_message": msg,
                   "retries": 0, "repairs": 0, "re_prompts": 0}
            log.verify(f"before DONE {i}")            # a foreign append during the request is detected, not overwritten
            log.append(row)
            log.verify(f"after call {i}")
            done.append(row)
            print(f"[openai] {i + 1}/{len(plan)} {p['signal_id']} {status_s} latency={latency}s "
                  f"cost={row['cost_usd']} spent={round(spent, 4)}", flush=True)
            stop = None
            if status in AUTH_FAIL_STATUSES:
                stop = f"AUTH_FAILED_HTTP_{status}"     # credentials/permission: every later call would fail too
            elif i == 0 and status == 400:
                stop = "FIRST_CALL_HTTP_400"            # e.g. reasoning.effort 'low' rejected: never substituted
            elif ident.get("ok") is False:
                stop = "IDENTITY_FAILED"                # frozen: call 1 -> stop; later -> VOID anyway, so stop too
            if stop:
                log.append({"row": "EARLY_STOP", "call_index": i, "signal_id": p["signal_id"], "reason": stop,
                            "utc": _now(), "identity": ident, "http_status": status, "error_class": err,
                            "error_message": msg})                  # msg is already key-redacted
                print(f"[openai] EARLY_STOP {stop} at {p['signal_id']}; no further requests sent", flush=True)
                break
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
            "early_stop": [r for r in rows if r["row"] == "EARLY_STOP"],
            "duplicate_done": len(doneidx) != sum(r["row"] == "DONE" for r in rows)}


def response_text(out_dir: Path, row: dict) -> str | None:
    """Re-derive the evaluated text from the raw body written once on disk, checked against the log."""
    if row.get("raw_sha256") is None:
        return None
    body = (out_dir / RAW_DIR / f"{row['signal_id']}.txt").read_text(encoding="utf-8")
    if _sha(body.encode("utf-8")) != row["raw_sha256"]:
        raise RuntimeError(f"raw response for {row['signal_id']} changed on disk")
    t = parse_response(row["http_status"], body).get("text")
    if (t is None) != (row.get("text_sha256") is None) or (t is not None and ev.sha256_text(t) != row["text_sha256"]):
        raise RuntimeError(f"evaluated text for {row['signal_id']} does not match the log")
    return t if row["completion_status"] == "VALID" else None


def observed_identity(done: list[dict], fi: dict, *, strict: bool = True) -> dict:
    """The observed model id is the returned one, never the requested one. With strict=True (every new evaluation)
    it equals the frozen id only if at least one call returned a successful 200 with a valid model id and every
    answered call passed identity_check; otherwise it is the set of returned ids or 'NO_RESPONSE' (-> VOID).
    strict=False reproduces the legacy rule only for re-verifying runs finalized by LEGACY_IDENTITY_RUNNER_SHA256."""
    answered = [r for r in done if r["error_class"] is None]
    models = [r["returned_model"] for r in answered]
    if strict:
        ok = bool(answered) and all(r["identity"].get("ok") is True and r.get("http_status") == 200
                                    and isinstance(r["returned_model"], str) for r in answered) \
            and od.returned_model_ok(models)
    else:
        ok = all(r["identity"].get("ok") for r in answered) and (not models or od.returned_model_ok(models))
    frozen_settings = {"model": fi["model_id"], "max_output_tokens": fi["options"]["max_output_tokens"],
                       "reasoning": {"effort": fi["options"]["reasoning_effort"]}, "store": fi["options"]["store"]}
    settings_ok = all(r["settings"] == frozen_settings for r in done)
    return {"model_id": fi["model_id"] if ok else sorted(map(str, set(models))) or "NO_RESPONSE",
            "model_digest": None, "options": fi["options"] if settings_ok else "DRIFT",
            "think": fi["think"], "output_json_schema_sha256": None,
            "n_calls": len(done), "call_order": [r["signal_id"] for r in done],
            "rc3_request_sha256": [r["request_sha256"] for r in done],
            "retries": sum(r["retries"] for r in done), "repairs": sum(r["repairs"] for r in done),
            "re_prompts": sum(r["re_prompts"] for r in done)}


def evaluate(out_dir: Path, rows: list[dict], plan: list[dict], cfg: dict, *, strict_identity: bool = True) -> dict:
    done = [r for r in rows if r["row"] == "DONE"]
    docs = {p["signal_id"]: p["doc"] for p in plan}
    per, all_claims, invalid = [], [], 0
    for r in done:
        text = response_text(out_dir, r)
        res = rc3.evaluate_response(text, docs[r["signal_id"]]) if text is not None else \
            {"schema_valid": False, "failure": r["invalid_reason"] or "NO_TEXT", "claims": []}
        invalid += not res["schema_valid"]
        all_claims += res["claims"]
        m = rc3.metrics(res["claims"], 1, int(not res["schema_valid"]))
        x = od.extra_metrics(text, docs[r["signal_id"]])
        per.append({"signal_id": r["signal_id"], "uid": r["uid"], "completion_status": r["completion_status"],
                    "invalid_reason": r["invalid_reason"], "schema_failure": res["failure"], **rc3._compact(m),
                    "strict_t_pointer_consistency": am.strict_consistency(m), "additional": x,
                    "latency_s": r["latency_s"], "usage": r["usage"], "cost_usd": r["cost_usd"],
                    "identity_ok": r["identity"].get("ok"), "claims": res["claims"]})
    agg = rc3.metrics(all_claims, len(done), invalid)
    fi = cfg["frozen_identity"]
    oi = observed_identity(done, fi, strict=strict_identity)
    st = log_state(rows)
    if st["interrupted_calls"] or st["budget_stop"] or st["early_stop"] or st["duplicate_done"] or \
            st["done_without_in_flight"]:
        oi = {**oi, "n_calls": f"INCOMPLETE {oi['n_calls']}"}            # forces identity drift -> VOID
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
                             for k in ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens")},
            "latency_s_total": round(sum(r["latency_s"] for r in done), 3),
            "cost_usd_total_known": round(sum(c for c in costs if c is not None), 6),
            "calls_with_unknown_cost": sum(c is None for c in costs),
            "per_signal": per, "decision": d, "observed_identity": oi, "frozen_identity": fi, "log_state": st,
            "thresholds": {"primary": am.PRIMARY, "safety": am.SAFETY, "min_parsed": am.MIN_PARSED}}


def evaluation_md(e: dict, run_id: str) -> str:
    a, d, x, r = e["aggregate"], e["decision"], e["additional"], run3._r
    L = [f"# OpenAI evaluation — run `{run_id}` (`{od.MODEL_ID}`)", "",
         f"**Decision: {d['decision']}** (amendment 01 decide(), unmodified). Primary {d['primary']}, safety "
         f"{d['safety']}, identity drift {d['identity_drift'] or 'none'}.", "",
         "## Addressing (decides)", "",
         f"- t_pointer_consistency {r(a['t_pointer_consistency'])} (>= 90%)",
         f"- invalid_pointer_rate {r(a['invalid_pointer_rate'])} (<= 5%)",
         f"- parsed numeric claims {a['parsed_numeric_claims']} of {a['total_numeric_claims']} (min {am.MIN_PARSED})",
         "", "## Numeric extraction (report only)", "",
         f"- t_value_accuracy {r(a['t_value_accuracy'])}; pointer_value_accuracy {r(a['pointer_value_accuracy'])}",
         f"- contradicting claims {x['contradicting_claims']}; unsupported numeric claims "
         f"{x['unsupported_numeric_claims']} of {x['numeric_claims']}", "",
         "## Diagnostics (report only)", "",
         f"- parse_failure_rate {r(a['parse_failure_rate'])}; strict consistency "
         f"{r(a['strict_t_pointer_consistency'])}; offsets {a['offset_class']}",
         f"- evidence refs resolving {x['evidence_refs_resolving']}/{x['evidence_refs']}; fully grounded claims "
         f"{x['claims_fully_grounded']}/{x['claims']}; valid responses {x['responses_valid']}/{x['responses']}",
         f"- tokens {e['usage_totals']}; latency {e['latency_s_total']} s; cost ${e['cost_usd_total_known']:.4f} "
         f"(+{e['calls_with_unknown_cost']} calls with unknown cost)", "",
         "| Signal | status | reason | parsed | consistency | invalid | t-value | latency s | cost $ |",
         "|---|---|---|---:|---|---|---|---:|---:|"]
    for s in e["per_signal"]:
        L.append(f"| {s['signal_id']} | {s['completion_status']} | {s['invalid_reason'] or ''} | "
                 f"{s['parsed_numeric_claims']} | {r(s['t_pointer_consistency'])} | {r(s['invalid_pointer_rate'])} | "
                 f"{r(s['t_value_accuracy'])} | {s['latency_s']} | {s['cost_usd']} |")
    L += ["", "Addressing success is not evidence of trading utility. Not pooled with any other run.", ""]
    return "\n".join(L)


def snapshot() -> dict:
    return {"protected": rc3.protected_hashes(),
            "design": {n: _sha((od.design_dir() / n).read_bytes()) for n in od.OUTPUTS},
            "prior": od.prior_design_hashes(), "rc3": run3.file_hashes(rc3.design_dir())}


def integrity(before: dict) -> dict:
    after = snapshot()
    return {"protected_unchanged": before["protected"] == after["protected"],
            "design_unchanged": before["design"] == after["design"],
            "prior_designs_unchanged": before["prior"] == after["prior"],
            "rc3_design_and_void_run_unchanged": before["rc3"] == after["rc3"],
            "protected_files": len(after["protected"])}


def final_report_md(run_id: str, e: dict, integ: dict) -> str:
    d, st = e["decision"], e["log_state"]
    stops = [s["reason"] for s in st["early_stop"]] + (["BUDGET_STOP"] if st["budget_stop"] else [])
    return "\n".join([
        f"# OpenAI-only benchmark — final report (`{run_id}`)", "",
        f"- **Decision: {d['decision']}** (primary {d['primary']}, safety {d['safety']}; identity drift "
        f"{d['identity_drift'] or 'none'}).",
        f"- Calls completed {len(e['per_signal'])}/12; interrupted {st['interrupted_calls'] or 'none'}; stops "
        f"{stops or 'none'}; retries/repairs/re-prompts 0.",
        f"- Cost ${e['cost_usd_total_known']:.4f} at frozen prices (+{e['calls_with_unknown_cost']} unknown); "
        f"tokens {e['usage_totals']}.",
        f"- Integrity: protected {integ['protected_unchanged']}, design {integ['design_unchanged']}, earlier designs "
        f"{integ['prior_designs_unchanged']}, RC3 design + VOID run {integ['rc3_design_and_void_run_unchanged']}.", "",
        evaluation_md(e, run_id).split("\n", 2)[2], "",
        "## Limitations", "",
        "- One nondeterministic sample per signal; 12 signals; automated evaluation only; effort 'low' is not "
        "equivalent to other models' settings. Says nothing about trading usefulness; owner review required.", ""])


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
        w("openai_run_manifest.json", bm._json(manifest))
    w("openai_evaluation.json", bm._json(e))
    w("openai_evaluation.md", evaluation_md(e, run_id))
    integ = integrity(before)
    integ.update({"run_id": run_id, "log_state": e["log_state"], "model_calls_by_finalize": 0})
    w("openai_final_report.md", final_report_md(run_id, e, integ))
    integ["run_files_sha256"] = run3.file_hashes(out_dir)
    w("openai_integrity_report.json", bm._json(integ))
    return e


# ------------------------------------------------------------------------------------------- commands
def _locks(out_root: Path, run_id: str) -> contextlib.ExitStack:
    """Exclusive OS locks (design + run). Not the Ollama lock: this runner never touches Ollama."""
    aupf = _load("aupf_oai", "scripts/ai_utility_pilot_full.py")
    stack = contextlib.ExitStack()
    try:
        for p in (out_root / DESIGN_LOCK, out_root / f"{run_id}.run.lock"):
            stack.enter_context(aupf.OwnershipLock(p, run_id=run_id, mode="openai-run"))
    except BaseException:
        stack.close()
        raise
    return stack


def do_run(auth: Authorization, transport: Transport, *, run_id: str | None = None, env: dict | None = None,
           lock_root: Path | None = None) -> tuple[Path, dict]:
    if not isinstance(auth, Authorization) or not auth.run_id or not auth.runner_sha256:
        raise NotAuthorized("do_run() needs a run-id-bound Authorization from authorize()")
    if run_id is not None and run_id != auth.run_id:
        raise NotAuthorized(f"authorization covers run id {auth.run_id}, not {run_id}")
    env = os.environ if env is None else env
    run_id = auth.run_id
    root = runs_root()
    with _locks(lock_root or rc3.OUT_ROOT, run_id):
        bad = run_id_problems(run_id, root)                     # re-checked under the exclusive locks
        if bad:
            raise SystemExit(f"STOP: {'; '.join(bad)}; nothing sent or written")
        if runner_sha256() != auth.runner_sha256:
            raise SystemExit("STOP: runner changed after authorization; nothing sent or written")
        prior_runs = sorted(p.name for p in root.iterdir()) if root.exists() else []
        before = snapshot()
        checks, plan, cfg, cost = preflight(env)
        bad = preflight_failures(checks, need_key=True)
        if bad:
            raise SystemExit(f"STOP: preflight failed {bad}; nothing sent or written")
        if _sha(config_path().read_bytes()) != auth.config_sha256:
            raise SystemExit("STOP: frozen config changed after authorization")
        out_dir = root / run_id
        root.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir()                                         # exist_ok=False: never reuses a run directory
        t0 = _now()
        rows = execute(out_dir, plan, cfg, cost, transport, auth, env)
        manifest = {"run_id": run_id, "design_id": od.DESIGN_ID, "authorization_config_sha256": auth.config_sha256,
                    "authorization_run_id": auth.run_id, "authorization_runner_sha256": auth.runner_sha256,
                    "prior_runs": prior_runs,
                    "started_utc": t0, "ended_utc": _now(), "preflight": checks,
                    "transport": type(transport).__name__, "calls_done": len(rows),
                    "scripts_sha256": {p: _sha((ROOT / p).read_bytes()) for p in
                                       (SCRIPT_REL, od.SCRIPT_REL, ab.SCRIPT_REL, bm.SCRIPT_REL, rc3.SCRIPT_REL,
                                        am.SCRIPT_REL)}}
        e = finalize(out_dir, run_id, plan, cfg, before, manifest)
    return out_dir, e


def do_finalize(run_id: str) -> dict:
    out_dir = runs_root() / run_id
    before = snapshot()
    _, plan, cfg, _ = preflight({})
    return finalize(out_dir, run_id, plan, cfg, before, None)


def do_verify(run_id: str) -> bool:
    """Offline. Re-evaluates under the identity rule the run was finalized with (from its manifest's recorded runner
    hash) to prove the stored files reproduce, and also reports the strict (hardened) decision. Writes nothing."""
    out_dir = runs_root() / run_id
    _, plan, cfg, _ = preflight({})
    rows = load_log(out_dir)
    mpath = out_dir / "openai_run_manifest.json"
    runner_sha = json.loads(mpath.read_text(encoding="utf-8"))["scripts_sha256"].get(SCRIPT_REL) \
        if mpath.is_file() else None
    legacy = runner_sha in LEGACY_IDENTITY_RUNNER_SHA256
    e = evaluate(out_dir, rows, plan, cfg, strict_identity=not legacy)
    same = (out_dir / "openai_evaluation.json").read_text(encoding="utf-8") == bm._json(e)
    hardened = evaluate(out_dir, rows, plan, cfg, strict_identity=True) if legacy else e
    integ = json.loads((out_dir / "openai_integrity_report.json").read_text(encoding="utf-8"))
    files_ok = {k: v for k, v in run3.file_hashes(out_dir).items() if k != "openai_integrity_report.json"} == \
        integ["run_files_sha256"]
    print(f"evaluation_reproduces={same} run_files_unchanged={files_ok} decision={e['decision']['decision']} "
          f"identity_rule={'legacy' if legacy else 'strict'} hardened_decision={hardened['decision']['decision']} "
          f"hardened_observed_model={hardened['observed_identity']['model_id']}")
    return same and files_ok


def do_prepare(run_id: str | None = None, env: dict | None = None) -> dict:
    """Offline, writes nothing, reads only key PRESENCE. Checks everything authorize()/do_run() will check for a new
    run id and returns the exact command the owner would type. Does not authorize anything."""
    run_id = run_id or "openai-run_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    c, _, _, cost = preflight(env)
    cfg_sha, rs = _sha(config_path().read_bytes()), runner_sha256()
    problems = preflight_failures(c, need_key=True) + run_id_problems(run_id, runs_root())
    if rs in LEGACY_IDENTITY_RUNNER_SHA256:
        problems.append("runner is a legacy (pre-hardening) version")
    return {"run_id": run_id, "ready": not problems, "problems": problems, "config_sha256": cfg_sha,
            "runner_sha256": rs, "runner_hardened": rs not in LEGACY_IDENTITY_RUNNER_SHA256,
            "api_key_present": c["api_key_present"], "upper_total_usd": cost["upper_total_usd"],
            "budget_usd": od.HARD_BUDGET_USD, "existing_runs": sorted(p.name for p in runs_root().iterdir())
            if runs_root().exists() else [], "network_used": False, "authorized": False,
            "owner_command": f"python {SCRIPT_REL} run --run-id {run_id} --config-sha256 {cfg_sha} "
                             f"--runner-sha256 {rs} --authorized-by-owner"}


def main() -> None:
    ap = argparse.ArgumentParser(description="OpenAI-only benchmark runner (NOT authorized to run)")
    ap.add_argument("command", nargs="?", default="preflight",
                    choices=("preflight", "prepare", "verify", "finalize", "run"))
    ap.add_argument("--run-id")
    ap.add_argument("--authorized-by-owner", action="store_true")
    ap.add_argument("--config-sha256")
    ap.add_argument("--runner-sha256")
    a = ap.parse_args()
    if a.command == "prepare":
        r = do_prepare(a.run_id)
        print(json.dumps(r, indent=1))
        sys.exit(0 if r["ready"] else 1)
    if a.command == "preflight":
        c, _, _, cost = preflight()
        bad = preflight_failures(c, need_key=False)
        print(json.dumps({k: c[k] for k in OFFLINE_KEYS}, sort_keys=True))
        print(f"offline_preflight_ok={not bad} api_key_present={c['api_key_present']} "
              f"upper_total_usd={cost['upper_total_usd']} budget_usd={od.HARD_BUDGET_USD} network_used=False")
        sys.exit(1 if bad else 0)
    if a.command in ("verify", "finalize"):
        if not a.run_id:
            sys.exit("--run-id required")
        if a.command == "verify":
            sys.exit(0 if do_verify(a.run_id) else 1)
        print(f"decision={do_finalize(a.run_id)['decision']['decision']}")
        return
    try:
        auth = authorize(a.authorized_by_owner, a.config_sha256, a.run_id, a.runner_sha256)
    except NotAuthorized as e:
        sys.exit(f"REFUSED: {e}. No request was sent.")
    try:
        out_dir, e = do_run(auth, HttpxTransport())
    except NotAuthorized as e:
        sys.exit(f"REFUSED: {e}. No request was sent.")
    print(f"[openai] decision={e['decision']['decision']} run_dir={out_dir}")


if __name__ == "__main__":
    main()
