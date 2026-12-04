"""Runner for the RC4 atomic-claims benchmark (`openai-rc4-atomic-claims-v1`), per rc4_runner_spec.md.

IMPLEMENTED OFFLINE — NOT AUTHORIZED TO RUN. Nothing here sends a request unless ALL of the following hold:
  * command `run` (the default command is the offline `preflight`),
  * `--authorized-by-owner` AND `--config-sha256 <sha256 of rc4_frozen_config.json>` AND
    `--runner-sha256 <sha256 of this file>` AND `--run-id rc4-run_<UTC yyyymmddThhmmssZ>` that does not exist yet
    (one authorization = one run id),
  * not running under pytest (the real HTTP transport refuses to be built there),
  * OPENAI_API_KEY present, both OS locks free, the full offline preflight passes (design rebuilds byte-equal, every
    frozen ref unchanged), and every earlier RC4 run is finalized, byte-unchanged, not interrupted and observed ZERO
    model responses (no re-sampling).

Reuse (read-only, pinned by rc4_frozen_config.json frozen_refs_sha256, checked by preflight): the hardened OpenAI v1
runner's response parser, identity check, completion classifier, HTTP transport (httpx, retries 0, no redirects) and
its evaluation (rc3.evaluate_response + rc3.metrics + amendment 01 decide(), strict identity). RC4-specific here:
paths, run ids, locks, request hashes, cost basis (input at the $10/MTok cache-write price), the call loop, the
RC4 report-only metrics and the reports.

    python scripts/ai_utility_openai_rc4_run.py preflight                 # offline, no key value read, no network
    python scripts/ai_utility_openai_rc4_run.py prepare [--run-id <id>]   # offline, writes nothing; prints command
    python scripts/ai_utility_openai_rc4_run.py verify --run-id <id>      # offline re-evaluation of a finished run
    python scripts/ai_utility_openai_rc4_run.py finalize --run-id <id>    # offline, for an aborted run (VOID)
    python scripts/ai_utility_openai_rc4_run.py run --run-id <id> --config-sha256 <sha> --runner-sha256 <sha> \
        --authorized-by-owner                                             # owner types it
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


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


d = _load("aurc4d_run", "scripts/ai_utility_openai_rc4_design.py")        # RC4 design (read-only)
v1 = _load("auor_rc4", "scripts/ai_utility_openai_run.py")                # hardened v1 runner helpers (read-only)
od, bm, am, rc3, ev, run3 = d.od, d.bm, d.am, d.rc3, d.ev, v1.run3

SCRIPT_REL = "scripts/ai_utility_openai_rc4_run.py"
V1_RUNNER_REL = "scripts/ai_utility_openai_run.py"
RUNS_DIR = "runs"
RAW_DIR = v1.RAW_DIR                     # "raw_responses": v1.response_text reads this name
CALL_LOG = "rc4_call_log.jsonl"
MANIFEST, EVAL_JSON, EVAL_MD, INTEGRITY, FINAL_MD = ("rc4_run_manifest.json", "rc4_evaluation.json",
                                                     "rc4_evaluation.md", "rc4_integrity_report.json",
                                                     "rc4_final_report.md")
RESULT_FILES = (MANIFEST, EVAL_JSON, EVAL_MD, INTEGRITY, FINAL_MD)
DESIGN_LOCK = f"{d.DIR_NAME}.run.lock"
KEY_ENV = od.KEY_ENV
RUN_ID_RE = r"^rc4-run_\d{8}T\d{6}Z$"
AUTH_FAIL_STATUSES = v1.AUTH_FAIL_STATUSES
Transport, HttpxTransport, NotAuthorized = v1.Transport, v1.HttpxTransport, v1.NotAuthorized


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def runs_root() -> Path:
    return d.design_dir() / RUNS_DIR


def config_path() -> Path:
    return d.design_dir() / "rc4_frozen_config.json"


def load_frozen() -> tuple[dict, dict]:
    dd = d.design_dir()
    return (json.loads((dd / "rc4_frozen_config.json").read_text(encoding="utf-8")),
            json.loads((dd / "rc4_cost_estimate.json").read_text(encoding="utf-8")))


def runner_sha256() -> str:
    return _sha((ROOT / SCRIPT_REL).read_bytes())


# ------------------------------------------------------------------------------------------- preflight (offline)
OFFLINE_KEYS = ("design_bytes_equal_rebuild", "design_dir_clean", "frozen_refs_unchanged", "status_design_ready",
                "request_hashes_ok", "order_ok", "template_valid", "settings_frozen", "budget_within",
                "upper_per_call_ok", "no_retry_policy", "thresholds_frozen", "v1_helpers_pinned")


def preflight(env: dict | None = None) -> tuple[dict, list[dict], dict, dict]:
    """Spec step 2. Offline; reads only the PRESENCE of the key. Returns (checks, plan, cfg, cost)."""
    env = os.environ if env is None else env
    c: dict = {}
    with bm.no_network():
        built = d.build()
        dd = d.design_dir()
        c["design_bytes_equal_rebuild"] = all((dd / n).is_file() and (dd / n).read_text(encoding="utf-8") == built[n]
                                              for n in d.OUTPUTS)
        c["design_dir_clean"] = d.unexpected_entries(dd) == []
        cfg, cost = load_frozen()
        c["frozen_refs_unchanged"] = d.frozen_refs() == cfg["frozen_refs_sha256"]
        plan, _ = d.rc4_plan()
    fi = cfg["frozen_identity"]
    c["status_design_ready"] = cfg["status"] == "DESIGN_READY" and not cfg["blockers"]
    hashes = [ev.sha256_text(p["request"]) for p in plan]
    c["request_hashes_ok"] = len(plan) == 12 and hashes == cfg["selection"]["rc4_request_sha256"] == \
        fi["rc3_request_sha256"] and all(p["request"].startswith(d.rc4_instruction() + d.INPUT_SEP) for p in plan)
    c["order_ok"] = [p["signal_id"] for p in plan] == cfg["calls"]["order"] == fi["call_order"] == \
        [f"S{i:02d}" for i in range(1, 13)]
    c["template_valid"] = od.validate_request_template(cfg["request_template"]) == []
    b = cfg["request_template"]["body"]
    c["settings_frozen"] = (b["model"], b["reasoning"], b["max_output_tokens"], b["store"]) == \
        ("gpt-6.2-astra", {"effort": "low"}, 16000, False) and fi["model_id"] == od.MODEL_ID and \
        fi["options"] == {"max_output_tokens": od.MAX_OUTPUT_TOKENS, "reasoning_effort": od.EFFORT, "store": False,
                          "api": "responses"} and cfg["client"]["timeout_s"] == od.TIMEOUT_S
    c["budget_within"] = cost["budget_status"] == "WITHIN_BUDGET" and \
        cost["upper_total_usd"] <= od.HARD_BUDGET_USD == cost["hard_budget_usd"] == cfg["budget"]["hard_budget_usd"]
    c["upper_per_call_ok"] = [x["request_sha256"] for x in cost["per_call"]] == hashes and \
        cost["prices_usd_per_mtok"]["upper_bound_input_price"] == cfg["budget"]["guard_input_price_usd_per_mtok"]
    cl, ca = cfg["client"], cfg["calls"]
    c["no_retry_policy"] = ca["retries"] == ca["repairs"] == ca["re_prompts"] == cl["max_retries"] == 0 and \
        ca["fallback_models"] == [] and cl["follow_redirects"] is False and cl["stream"] is False and \
        cl["background"] is False
    dl = cfg["evaluation"]["decision_layer"]
    c["thresholds_frozen"] = dl["primary"] == am.PRIMARY == {"metric": "t_pointer_consistency", "op": ">=",
                                                              "value": 0.9} and \
        dl["safety"] == am.SAFETY == {"metric": "invalid_pointer_rate", "op": "<=", "value": 0.05} and \
        dl["min_parsed"] == am.MIN_PARSED == 24 and rc3.INDEX_OFFSET == 59
    c["v1_helpers_pinned"] = cfg["frozen_refs_sha256"].get(f"script/{V1_RUNNER_REL}") == \
        _sha((ROOT / V1_RUNNER_REL).read_bytes()) and v1.od.RETURNED_MODEL_RE == od.RETURNED_MODEL_RE and \
        (v1.od.EFFORT, v1.od.MAX_OUTPUT_TOKENS) == (od.EFFORT, od.MAX_OUTPUT_TOKENS)
    c["api_key_present"] = bool(env.get(KEY_ENV))
    return c, plan, cfg, cost


def preflight_failures(c: dict, *, need_key: bool) -> list[str]:
    bad = [k for k in OFFLINE_KEYS if c.get(k) is not True]
    if need_key and not c.get("api_key_present"):
        bad.append("api_key_present")
    return bad


# ------------------------------------------------------------------------------------------- authorization
_GATE = object()


class Authorization:
    """Proof that the owner gate was passed for ONE run id. Only `authorize()` creates one."""
    __slots__ = ("config_sha256", "run_id", "runner_sha256")

    def __init__(self, token: object, config_sha256: str, run_id: str, runner_sha256: str):
        if token is not _GATE:
            raise NotAuthorized("Authorization is created only by authorize()")
        self.config_sha256, self.run_id, self.runner_sha256 = config_sha256, run_id, runner_sha256


def load_log(out_dir: Path) -> list[dict]:
    return [json.loads(x) for x in (out_dir / CALL_LOG).read_text(encoding="utf-8").splitlines()]


def prior_run_problems(root: Path) -> list[str]:
    """Spec step 6 (no re-sampling). Every existing RC4 run must be finalized, byte-unchanged since finalization,
    not interrupted, and contain zero successful model responses; otherwise no further RC4 run is allowed."""
    if not root.exists():
        return []
    bad = []
    for x in sorted(root.iterdir()):
        if not x.is_dir():
            bad.append(f"{x.name}: unexpected file in runs/")
            continue
        ip = x / INTEGRITY
        if not ip.is_file() or not (x / EVAL_JSON).is_file() or not (x / CALL_LOG).is_file():
            bad.append(f"{x.name}: not finalized (finalize it first); no further run")
            continue
        integ = json.loads(ip.read_text(encoding="utf-8"))
        if {k: v for k, v in run3.file_hashes(x).items() if k != INTEGRITY} != integ.get("run_files_sha256"):
            bad.append(f"{x.name}: run files changed since finalization")
            continue
        rows = load_log(x)
        answered = sum(r["row"] == "DONE" and r.get("error_class") is None for r in rows)
        if answered:
            bad.append(f"{x.name}: {answered} model response(s) observed; RC4 has data, no further run")
        if v1.log_state(rows)["interrupted_calls"]:
            bad.append(f"{x.name}: interrupted call(s), possibly answered and billed; no further run")
    return bad


def run_id_problems(run_id: str | None, root: Path) -> list[str]:
    if not isinstance(run_id, str) or re.match(RUN_ID_RE, run_id) is None:
        return [f"run id {run_id!r} must match {RUN_ID_RE}"]
    bad = [f"run id {run_id} already exists (one authorization = one run id; never re-executed)"] \
        if (root / run_id).exists() else []
    return bad + prior_run_problems(root)


def authorize(authorized_by_owner: bool, config_sha256: str | None, run_id: str | None,
              runner_sha256_: str | None) -> Authorization:
    """Spec step 1: owner flag + exact frozen-config sha + exact runner sha + one explicit, unused run id."""
    if not authorized_by_owner:
        raise NotAuthorized("run requires --authorized-by-owner (explicit owner authorization)")
    actual = _sha(config_path().read_bytes())
    if config_sha256 != actual:
        raise NotAuthorized("run requires --config-sha256 equal to the sha256 of rc4_frozen_config.json")
    rs = runner_sha256()
    if runner_sha256_ != rs:
        raise NotAuthorized(f"run requires --runner-sha256 equal to the sha256 of {SCRIPT_REL}")
    bad = run_id_problems(run_id, runs_root())
    if bad:
        raise NotAuthorized("; ".join(bad))
    return Authorization(_GATE, actual, run_id, rs)


# ------------------------------------------------------------------------------------------- cost
def call_cost_usd(usage: dict) -> float | None:
    """Spec step 3 cost basis: every input token at the cache-write price ($10/MTok, the highest input-side price;
    cached-token discounts ignored), output at the frozen output price. None if usage is unknown."""
    i, o = usage.get("input_tokens"), usage.get("output_tokens")
    if not isinstance(i, int) or not isinstance(o, int) or isinstance(i, bool) or isinstance(o, bool) or i < 0 or o < 0:
        return None
    pr = od.PRICE
    if i > pr["long_context_threshold_input_tokens"]:
        return (i * max(pr["long_input"], pr[d.UPPER_INPUT_PRICE_KEY]) + o * pr["long_output"]) / 1e6
    return (i * max(pr["input"], pr[d.UPPER_INPUT_PRICE_KEY]) + o * pr["output"]) / 1e6


# ------------------------------------------------------------------------------------------- execution
def execute(out_dir: Path, plan: list[dict], cfg: dict, cost: dict, transport: Transport, auth: Authorization,
            env: dict | None = None) -> list[dict]:
    """Spec steps 3-4. One attempt per signal, in order; never retries, resumes or re-sends."""
    if not isinstance(auth, Authorization):
        raise NotAuthorized("execute() needs an Authorization from authorize()")
    env = os.environ if env is None else env
    raw_dir = out_dir / RAW_DIR
    raw_dir.mkdir()
    log = run3.CallLog(out_dir / CALL_LOG)
    upper = {x["request_sha256"]: x["upper_usd"] for x in cost["per_call"]}
    frozen_hashes = cfg["selection"]["rc4_request_sha256"]
    spent, done, first_model = 0.0, [], None
    try:
        for i, p in enumerate(plan):
            if ev.sha256_text(p["request"]) != frozen_hashes[i] or p["request_sha256"] != frozen_hashes[i] or \
                    p["signal_id"] != cfg["calls"]["order"][i]:
                raise RuntimeError(f"call {i}: request differs from the frozen RC4 hash; aborting")
            log.verify(f"before call {i}")
            nxt = upper[p["request_sha256"]]
            if not od.guard_allows(spent, nxt):
                log.append({"row": "BUDGET_STOP", "call_index": i, "signal_id": p["signal_id"], "utc": _now(),
                            "spent_usd": round(spent, 6), "next_upper_usd": nxt, "budget_usd": od.HARD_BUDGET_USD})
                print(f"[rc4] BUDGET_STOP before {p['signal_id']}: spent {spent:.4f} + next upper {nxt} > "
                      f"{od.HARD_BUDGET_USD}", flush=True)
                break
            body = v1.build_body(cfg, p["request"])
            body_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            log.append({"row": "IN_FLIGHT", "call_index": i, "signal_id": p["signal_id"],
                        "request_sha256": p["request_sha256"], "body_sha256": _sha(body_bytes), "utc": _now()})
            log.verify(f"in-flight {i}")
            req_utc, t0 = _now(), time.perf_counter()
            status, rh, text, err, msg = None, {}, None, None, None
            try:
                status, rh, text = transport.send(cfg["request_template"]["url"], v1.real_headers(cfg, env),
                                                  body_bytes, cfg["client"]["timeout_s"])
            except Exception as e:  # noqa: BLE001 — recorded exactly, never retried
                err, msg = v1.error_class(e), bm.redact(str(e), env)[:500]
            latency = round(time.perf_counter() - t0, 3)
            raw_sha = raw_redacted = safe = None
            if text is not None:
                safe = bm.redact(text, env)
                raw_redacted = safe != text
                with (raw_dir / f"{p['signal_id']}.txt").open("x", encoding="utf-8", newline="") as f:
                    f.write(safe)
                raw_sha = _sha(safe.encode("utf-8"))
            parsed = v1.parse_response(status, safe) if err is None else {}
            if err is None and parsed.get("parse_error"):
                err = parsed["parse_error"]
            elif err is None and parsed.get("api_error_type"):
                err, msg = "APIError", bm.redact(f"{parsed['api_error_type']} ({parsed.get('api_error_code')}): "
                                                 f"{parsed.get('api_error_message')}", env)
            ident = v1.identity_check(parsed, first_model) if err is None else {"ok": None}
            if err is None and first_model is None:
                first_model = parsed["returned_model"]
            status_s, reason = v1.classify(parsed, err)
            c_usd = call_cost_usd(parsed.get("usage") or {})
            spent += c_usd if c_usd is not None else nxt          # unknown usage: worst case counted as billed
            row = {"row": "DONE", "call_index": i, "signal_id": p["signal_id"], "uid": p["uid"],
                   "request_sha256": p["request_sha256"], "c_input_sha256": p["c_input_sha256"],
                   "requested_model": cfg["request_template"]["body"]["model"],
                   "headers_sent": v1.logged_headers(cfg), "settings": {k: v for k, v in body.items() if k != "input"},
                   "request_utc": req_utc, "response_utc": _now(), "latency_s": latency,
                   "http_status": status, "request_id": rh.get("x-request-id"),
                   "response_id": parsed.get("response_id"), "raw_sha256": raw_sha, "raw_redacted": raw_redacted,
                   "text_sha256": ev.sha256_text(parsed["text"]) if parsed.get("text") is not None else None,
                   "returned_model": parsed.get("returned_model"), "response_status": parsed.get("status"),
                   "incomplete_reason": parsed.get("incomplete_reason"), "refusal": parsed.get("refusal"),
                   "output_types": parsed.get("output_types"), "service_tier": parsed.get("service_tier"),
                   "usage": parsed.get("usage") or {}, "identity": ident, "completion_status": status_s,
                   "invalid_reason": reason, "cost_usd": None if c_usd is None else round(c_usd, 6),
                   "cost_basis": "usage, input at $10/MTok, output at $40/MTok" if c_usd is not None
                   else "unknown (upper bound charged)",
                   "spent_usd_after": round(spent, 6), "error_class": err, "error_message": msg,
                   "retries": 0, "repairs": 0, "re_prompts": 0}
            log.verify(f"before DONE {i}")
            log.append(row)
            log.verify(f"after call {i}")
            done.append(row)
            print(f"[rc4] {i + 1}/{len(plan)} {p['signal_id']} {status_s} latency={latency}s cost={row['cost_usd']} "
                  f"spent={round(spent, 4)}", flush=True)
            stop = None
            if status in AUTH_FAIL_STATUSES:
                stop = f"AUTH_FAILED_HTTP_{status}"
            elif i == 0 and status == 400:
                stop = "FIRST_CALL_HTTP_400"
            elif ident.get("ok") is False:
                stop = "IDENTITY_FAILED"
            if stop:
                log.append({"row": "EARLY_STOP", "call_index": i, "signal_id": p["signal_id"], "reason": stop,
                            "utc": _now(), "identity": ident, "http_status": status, "error_class": err,
                            "error_message": msg})
                print(f"[rc4] EARLY_STOP {stop} at {p['signal_id']}; no further requests sent", flush=True)
                break
    finally:
        log.close()
    return done


# ------------------------------------------------------------------------------------------- evaluation (offline)
def evaluate(out_dir: Path, rows: list[dict], plan: list[dict], cfg: dict) -> dict:
    """Spec step 5: the hardened v1 evaluation (rc3.evaluate_response + rc3.metrics + am.decide, strict identity,
    log-state -> VOID), unmodified, plus the RC4 report-only metrics. Report-only values never change the decision."""
    e = v1.evaluate(out_dir, rows, plan, cfg, strict_identity=True)
    done = {r["signal_id"]: r for r in rows if r["row"] == "DONE"}
    per, claims = [], []
    for s in e["per_signal"]:
        text = v1.response_text(out_dir, done[s["signal_id"]])
        conf = d.atomic_conformance(text) if text is not None else {"schema_valid": False, "failure": "NO_TEXT",
                                                                    "claims": 0, "conforming": 0, "single_ref": 0}
        per.append({"signal_id": s["signal_id"], **conf})
        claims += s["claims"]
    tot = {k: sum(p[k] for p in per) for k in ("claims", "conforming", "single_ref")}
    e["rc4_report_only"] = {"atomic_conformance": {**tot, "rate": rc3._rate(tot["conforming"], tot["claims"]),
                                                   "per_signal": per},
                            **d.report_only_metrics(claims),
                            "cost_basis": "input $10/MTok (cache-write), output $40/MTok"}
    e["design_id"] = d.DESIGN_ID
    return e


def _r(x: dict) -> str:
    return v1.run3._r(x)


def evaluation_md(e: dict, run_id: str) -> str:
    a, dd, x, ro = e["aggregate"], e["decision"], e["additional"], e["rc4_report_only"]
    L = [f"# RC4 evaluation — run `{run_id}` (`{od.MODEL_ID}`, `{d.DESIGN_ID}`)", "",
         f"**Decision: {dd['decision']}** (amendment 01 decide(), unmodified). Primary {dd['primary']}, safety "
         f"{dd['safety']}, identity drift {dd['identity_drift'] or 'none'}.", "",
         "## Decides", "",
         f"- t_pointer_consistency {_r(a['t_pointer_consistency'])} (>= 90%)",
         f"- invalid_pointer_rate {_r(a['invalid_pointer_rate'])} (<= 5%)",
         f"- parsed numeric claims {a['parsed_numeric_claims']} of {a['total_numeric_claims']} (min {am.MIN_PARSED})",
         "", "## Report only", "",
         f"- t_value_accuracy {_r(a['t_value_accuracy'])}; pointer_value_accuracy {_r(a['pointer_value_accuracy'])}",
         f"- parse_failure_rate {_r(a['parse_failure_rate'])}; reasons {a['parse_failure_reasons']}; offsets "
         f"{a['offset_class']}; pointer status {a['pointer_status']}",
         f"- strict consistency {_r(a['strict_t_pointer_consistency'])}",
         f"- RC4 atomic conformance {_r(ro['atomic_conformance']['rate'])}; single-ref consistency "
         f"{_r(ro['single_ref_t_pointer_consistency'])}; distinct t {ro['distinct_t']}; parsed at t = 0 "
         f"{ro['parsed_at_t0']}; by series {ro['parsed_by_series']}",
         f"- valid responses {x['responses_valid']}/{x['responses']}; tokens {e['usage_totals']}; latency "
         f"{e['latency_s_total']} s; cost ${e['cost_usd_total_known']:.4f} ({ro['cost_basis']}; "
         f"+{e['calls_with_unknown_cost']} calls with unknown cost)", "",
         "| Signal | status | reason | parsed | consistency | invalid | t-value | conforming | latency s | cost $ |",
         "|---|---|---|---:|---|---|---|---:|---:|---:|"]
    conf = {p["signal_id"]: p for p in ro["atomic_conformance"]["per_signal"]}
    for s in e["per_signal"]:
        c = conf[s["signal_id"]]
        L.append(f"| {s['signal_id']} | {s['completion_status']} | {s['invalid_reason'] or ''} | "
                 f"{s['parsed_numeric_claims']} | {_r(s['t_pointer_consistency'])} | {_r(s['invalid_pointer_rate'])} | "
                 f"{_r(s['t_value_accuracy'])} | {c['conforming']}/{c['claims']} | {s['latency_s']} | "
                 f"{s['cost_usd']} |")
    L += ["", "Addressing on atomic single-bar claims only; not trading utility. Not pooled with any other run.", ""]
    return "\n".join(L)


def snapshot() -> dict:
    dd = d.design_dir()
    return {"frozen_refs": d.frozen_refs(),
            "rc4_design": {n: _sha((dd / n).read_bytes()) for n in d.OUTPUTS if (dd / n).is_file()}}


def integrity(before: dict) -> dict:
    after = snapshot()
    return {"frozen_refs_unchanged": before["frozen_refs"] == after["frozen_refs"],
            "rc4_design_unchanged": before["rc4_design"] == after["rc4_design"],
            "frozen_refs": len(after["frozen_refs"])}


def final_report_md(run_id: str, e: dict, integ: dict) -> str:
    dd, st = e["decision"], e["log_state"]
    stops = [s["reason"] for s in st["early_stop"]] + (["BUDGET_STOP"] if st["budget_stop"] else [])
    return "\n".join([
        f"# RC4 atomic-claims benchmark — final report (`{run_id}`)", "",
        f"- **Decision: {dd['decision']}** (primary {dd['primary']}, safety {dd['safety']}; identity drift "
        f"{dd['identity_drift'] or 'none'}).",
        f"- Calls completed {len(e['per_signal'])}/12; interrupted {st['interrupted_calls'] or 'none'}; stops "
        f"{stops or 'none'}; retries/repairs/re-prompts 0.",
        f"- Cost ${e['cost_usd_total_known']:.4f} (input priced at $10/MTok; +{e['calls_with_unknown_cost']} unknown); "
        f"tokens {e['usage_totals']}.",
        f"- Integrity: frozen refs {integ['frozen_refs_unchanged']} ({integ['frozen_refs']}), RC4 design "
        f"{integ['rc4_design_unchanged']}.", "",
        evaluation_md(e, run_id).split("\n", 2)[2], "",
        "## Limitations", "",
        "- One nondeterministic sample per signal; 12 signals; automated evaluation only. Value accuracy, t "
        "distribution and conformance are report-only. Says nothing about trading usefulness; owner review "
        "required.", ""])


def finalize(out_dir: Path, run_id: str, plan: list[dict], cfg: dict, before: dict, manifest: dict | None) -> dict:
    """Write the result files once. Works for complete and aborted runs (the latter decide VOID)."""
    existing = [n for n in RESULT_FILES if (out_dir / n).exists()]
    if existing:
        raise SystemExit(f"STOP: {existing} already exist; results are write-once")
    rows = load_log(out_dir)
    e = evaluate(out_dir, rows, plan, cfg)

    def w(name: str, text: str) -> None:
        with (out_dir / name).open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    if manifest is not None:
        w(MANIFEST, bm._json(manifest))
    w(EVAL_JSON, bm._json(e))
    w(EVAL_MD, evaluation_md(e, run_id))
    integ = integrity(before)
    integ.update({"run_id": run_id, "log_state": e["log_state"], "model_calls_by_finalize": 0})
    w(FINAL_MD, final_report_md(run_id, e, integ))
    integ["run_files_sha256"] = run3.file_hashes(out_dir)
    w(INTEGRITY, bm._json(integ))
    return e


# ------------------------------------------------------------------------------------------- commands
_AUPF = None


def lock_module():
    """The existing OS-level OwnershipLock / RunLocked implementation, loaded once (stable exception class)."""
    global _AUPF
    if _AUPF is None:
        _AUPF = _load("aupf_rc4", "scripts/ai_utility_pilot_full.py")
    return _AUPF


def _locks(lock_root: Path, run_id: str, mode: str = "rc4-run") -> contextlib.ExitStack:
    """Exclusive OS locks (design + run). Never the Ollama lock."""
    aupf = lock_module()
    stack = contextlib.ExitStack()
    try:
        for p in (lock_root / DESIGN_LOCK, lock_root / f"{run_id}.run.lock"):
            stack.enter_context(aupf.OwnershipLock(p, run_id=run_id, mode=mode))
    except BaseException:
        stack.close()
        raise
    return stack


def do_run(auth: Authorization, transport: Transport, *, env: dict | None = None,
           lock_root: Path | None = None) -> tuple[Path, dict]:
    if not isinstance(auth, Authorization) or not auth.run_id or not auth.runner_sha256:
        raise NotAuthorized("do_run() needs a run-id-bound Authorization from authorize()")
    env = os.environ if env is None else env
    run_id, root = auth.run_id, runs_root()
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
            raise SystemExit("STOP: frozen config changed after authorization; nothing sent or written")
        out_dir = root / run_id
        root.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir()                                         # exist_ok=False: never reuses a run directory
        manifest = {"run_id": run_id, "design_id": d.DESIGN_ID, "authorization_config_sha256": auth.config_sha256,
                    "authorization_run_id": auth.run_id, "authorization_runner_sha256": auth.runner_sha256,
                    "prior_runs": prior_runs, "started_utc": _now(), "preflight": checks,
                    "transport": type(transport).__name__,
                    "scripts_sha256": {p: _sha((ROOT / p).read_bytes()) for p in
                                       (SCRIPT_REL, d.SCRIPT_REL, V1_RUNNER_REL, od.SCRIPT_REL, rc3.SCRIPT_REL,
                                        am.SCRIPT_REL, "backtest/ai_utility_eval.py")}}
        try:
            rows = execute(out_dir, plan, cfg, cost, transport, auth, env)
        except BaseException as exc:
            # Aborted (Ctrl-C, log tampering, ...): record it and finalize read-only as VOID; never resumed.
            manifest.update(ended_utc=_now(), aborted=f"{type(exc).__name__}: {bm.redact(str(exc), env)[:300]}",
                            calls_done=sum(r["row"] == "DONE" for r in load_log(out_dir))
                            if (out_dir / CALL_LOG).is_file() else 0)
            with contextlib.suppress(Exception):
                if (out_dir / CALL_LOG).is_file():
                    finalize(out_dir, run_id, plan, cfg, before, manifest)
            raise
        manifest.update(ended_utc=_now(), calls_done=len(rows))
        e = finalize(out_dir, run_id, plan, cfg, before, manifest)
    return out_dir, e


def do_finalize(run_id: str, *, lock_root: Path | None = None) -> dict:
    """Offline, under the same locks as `run` (so a live run can never be finalized under it)."""
    if re.match(RUN_ID_RE, run_id or "") is None:
        raise SystemExit(f"run id must match {RUN_ID_RE}")
    out_dir = runs_root() / run_id
    if not (out_dir / CALL_LOG).is_file():
        raise SystemExit(f"STOP: {out_dir} has no call log; nothing to finalize")
    with _locks(lock_root or rc3.OUT_ROOT, run_id, mode="rc4-finalize"):
        before = snapshot()
        _, plan, cfg, _ = preflight({})
        return finalize(out_dir, run_id, plan, cfg, before, None)


def do_verify(run_id: str) -> bool:
    """Offline. Re-evaluates a finalized run and compares bytes; checks run files against the integrity report.
    Writes nothing."""
    out_dir = runs_root() / run_id
    _, plan, cfg, _ = preflight({})
    rows = load_log(out_dir)
    e = evaluate(out_dir, rows, plan, cfg)
    same = (out_dir / EVAL_JSON).read_text(encoding="utf-8") == bm._json(e)
    integ = json.loads((out_dir / INTEGRITY).read_text(encoding="utf-8"))
    files_ok = {k: v for k, v in run3.file_hashes(out_dir).items() if k != INTEGRITY} == integ["run_files_sha256"]
    print(f"evaluation_reproduces={same} run_files_unchanged={files_ok} decision={e['decision']['decision']} "
          f"observed_model={e['observed_identity']['model_id']} network_used=False")
    return same and files_ok


def do_prepare(run_id: str | None = None, env: dict | None = None) -> dict:
    """Offline, writes nothing, reads only key PRESENCE. Returns the exact command the owner would type."""
    run_id = run_id or "rc4-run_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    c, _, _, cost = preflight(env)
    cfg_sha, rs = _sha(config_path().read_bytes()), runner_sha256()
    problems = preflight_failures(c, need_key=True) + run_id_problems(run_id, runs_root())
    return {"run_id": run_id, "ready": not problems, "problems": problems, "config_sha256": cfg_sha,
            "runner_sha256": rs, "api_key_present": c["api_key_present"], "upper_total_usd": cost["upper_total_usd"],
            "budget_usd": od.HARD_BUDGET_USD,
            "existing_runs": sorted(p.name for p in runs_root().iterdir()) if runs_root().exists() else [],
            "network_used": False, "authorized": False,
            "owner_command": f"python {SCRIPT_REL} run --run-id {run_id} --config-sha256 {cfg_sha} "
                             f"--runner-sha256 {rs} --authorized-by-owner"}


def main() -> None:
    ap = argparse.ArgumentParser(description="RC4 atomic-claims OpenAI runner (owner authorization required)")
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
        out_dir, e = do_run(auth, HttpxTransport())
    except NotAuthorized as e:
        sys.exit(f"REFUSED: {e}. No request was sent.")
    print(f"[rc4] decision={e['decision']['decision']} run_dir={out_dir}")


if __name__ == "__main__":
    main()
