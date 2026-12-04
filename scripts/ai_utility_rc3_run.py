"""scripts/ai_utility_rc3_run.py: the ONE authorized RC3 confirmation run (original design + amendment 01).

Owner authorization (2026-12-04): one controlled 12-signal run. Exactly 12 calls, one per frozen signal, in the frozen
order, with the frozen C inputs, the RC3 instruction, the frozen model/digest/options/schema. No retry, no repair, no
re-prompt, no extra call. A failed call is recorded as a failure.

Reused project mechanisms (unchanged):
  - backtest/ai_utility_ollama.OllamaRunner: loopback-only /api/chat, think=false, frozen JSON schema, fails closed on
    context overflow;
  - scripts/ai_utility_pilot_full.OwnershipLock: OS-enforced run lock + machine-wide ollama_runner.lock (no other
    runner can call Ollama meanwhile), loopback_probe;
  - scripts/ai_utility_rc3.py (frozen evaluator, SHA-pinned) and scripts/ai_utility_rc3_amendment.py (decision layer).
No Ollama restart: preflight instead requires that no model is loaded (/api/ps empty), i.e. call 0 is a cold load,
the state the original run's restart produced.

Output (write-once): rc3_confirmation_design/runs/<run_id>/ with rc3_run_manifest.json, rc3_call_log.jsonl,
rc3_raw_responses/, rc3_evaluation.json, rc3_evaluation.md, rc3_integrity_report.json, rc3_final_report.md.

Usage:
    python scripts/ai_utility_rc3_run.py run                 # preflight, then the 12 calls, then evaluation
    python scripts/ai_utility_rc3_run.py verify --run-id ID  # read-only: re-evaluate from the log, compare bytes
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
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


am = _load("aurc3_amend_run", "scripts/ai_utility_rc3_amendment.py")
rc3 = am.rc3

RUNS_DIR = "runs"
SCRIPT_REL = "scripts/ai_utility_rc3_run.py"
OUTPUT_FILES = ("rc3_run_manifest.json", "rc3_call_log.jsonl", "rc3_evaluation.json", "rc3_evaluation.md",
                "rc3_integrity_report.json", "rc3_final_report.md")
RAW_DIR = "rc3_raw_responses"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _json(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def runs_root() -> Path:
    return rc3.design_dir() / RUNS_DIR


# ------------------------------------------------------------------------------------------- static preflight
def file_hashes(d: Path) -> dict[str, str]:
    return {p.relative_to(d).as_posix(): _sha(p.read_bytes()) for p in sorted(d.rglob("*")) if p.is_file()}


def static_preflight() -> tuple[dict, list[dict], dict, dict]:
    """Checks 1-4, 7, 10 (no Ollama). Returns (checks, plan, original cfg, amendment cfg). Never writes."""
    c: dict = {}
    design = rc3.design_dir()
    # 1. original RC3 design: rebuild every artifact from the frozen sources and compare bytes
    rebuilt = rc3.build_design()
    c["original_design_bytes_equal_rebuild"] = all(
        (design / n).is_file() and (design / n).read_text(encoding="utf-8") == t for n, t in rebuilt.items())
    cfg = json.loads((design / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    c["original_status"] = cfg["status"]
    c["evaluator_sha256_pinned"] = cfg["evaluator"]["sha256"]
    c["evaluator_sha256_ok"] = _sha((ROOT / rc3.SCRIPT_REL).read_bytes()) == cfg["evaluator"]["sha256"]
    # 2. amendment 01: rebuild and compare; its referenced hashes must match the original files
    a_dir = am.amendment_dir()
    a_built = am.build()
    c["amendment_bytes_equal_rebuild"] = all(
        (a_dir / n).is_file() and (a_dir / n).read_text(encoding="utf-8") == t for n, t in a_built.items())
    acfg = json.loads((a_dir / am.OUTPUTS[0]).read_text(encoding="utf-8"))
    c["amendment_referenced_hashes_ok"] = acfg["amends"]["files_sha256"] == {
        n: _sha((design / n).read_bytes()) for n in am.ORIGINAL_FILES}
    c["amendment_evaluator_hash_ok"] = acfg["amends"]["evaluator"]["sha256"] == cfg["evaluator"]["sha256"]
    c["amendment_script_hash_ok"] = acfg["amendment_script"]["sha256"] == _sha((ROOT / am.SCRIPT_REL).read_bytes())
    # 3-4. requests and C payloads from the frozen inputs (never regenerated)
    frozen = rc3.OUT_ROOT / rc3.FROZEN_RUN
    inputs = {(d["uid"], d["arm"]): d for d in
              (json.loads(x) for x in (frozen / "inputs.jsonl").read_text(encoding="utf-8").splitlines())}
    input_hashes = json.loads((frozen / "input_hashes.json").read_text(encoding="utf-8"))
    sel = json.loads((design / "rc3_selection.json").read_text(encoding="utf-8"))
    plan, req_ok, inp_ok = [], [], []
    for s, pc in zip(sel["signals"], cfg["calls"]["per_call"]):
        d = inputs[(s["uid"], "C")]
        text = d["input"]
        inp_ok.append(s["signal_id"] == pc["signal_id"] and _sha(text.encode("utf-8")) == d["input_sha256"]
                      == s["c_input_sha256"] == pc["c_input_sha256"] == input_hashes[f"{s['uid']}#C"])
        doc = json.loads(text)
        rc3.check_window(doc)
        req = rc3.compose_rc3_request(text)
        req_ok.append(ev.sha256_text(req) == pc["rc3_request_sha256"]
                      and req.replace(rc3.ADDRESSING_BLOCK + "\n\n", "", 1) == ev.compose_request(text)
                      and ev.sha256_text(ev.compose_request(text)) == pc["original_request_sha256"])
        plan.append({"signal_id": s["signal_id"], "uid": s["uid"], "request": req,
                     "request_sha256": pc["rc3_request_sha256"], "c_input_sha256": s["c_input_sha256"], "doc": doc})
    c["request_hashes_ok"] = all(req_ok) and len(req_ok) == 12
    c["c_payloads_ok"] = all(inp_ok) and len(inp_ok) == 12
    c["rc3_instruction_file_ok"] = (design / "rc3_instruction.txt").read_text(encoding="utf-8") == \
        rc3.rc3_instruction() and ev.sha256_text(rc3.rc3_instruction()) == cfg["instruction"]["rc3_sha256"]
    c["frozen_instruction_ok"] = ev.INSTRUCTION_SHA256 == cfg["instruction"]["original_sha256"]
    # 7. call plan
    fi = am.frozen_identity(cfg)
    c["call_order_ok"] = [p["signal_id"] for p in plan] == fi["call_order"] and len(plan) == fi["n_calls"] == 12
    c["no_retry_repair_reprompt"] = fi["retries"] == fi["repairs"] == fi["re_prompts"] == 0
    # protected originals
    c["protected_drift"] = sorted(k for k, v in cfg["protected_sha256"].items()
                                  if rc3.protected_hashes().get(k) != v)
    c["status_ok"] = cfg["status"] == acfg["status"] == "DESIGN_FROZEN_NOT_RUN"
    return c, plan, cfg, acfg


STATIC_KEYS = ("original_design_bytes_equal_rebuild", "evaluator_sha256_ok", "amendment_bytes_equal_rebuild",
               "amendment_referenced_hashes_ok", "amendment_evaluator_hash_ok", "amendment_script_hash_ok",
               "request_hashes_ok", "c_payloads_ok", "rc3_instruction_file_ok", "frozen_instruction_ok",
               "call_order_ok", "no_retry_repair_reprompt", "status_ok")


def static_ok(c: dict) -> list[str]:
    bad = [k for k in STATIC_KEYS if c.get(k) is not True]
    if c.get("protected_drift"):
        bad.append("protected_drift")
    return bad


# ------------------------------------------------------------------------------------------- execution
class CallLog:
    """Append-only, fsync'd JSONL owned by this process. The expected bytes/SHA-256 follow only this writer's own
    appends and are checked before every call and after every append, so any other writer aborts the run."""

    def __init__(self, path: Path):
        self.path = path
        self.f = path.open("x", encoding="utf-8", newline="\n")     # write-once: refuses an existing file
        self.size, self.h = 0, hashlib.sha256()

    def verify(self, when: str) -> None:
        data = self.path.read_bytes()
        if len(data) != self.size or _sha(data) != self.h.hexdigest():
            raise RuntimeError(f"rc3_call_log.jsonl changed outside this runner {when}")

    def append(self, row: dict) -> None:
        line = json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n"
        self.f.write(line)
        self.f.flush()
        os.fsync(self.f.fileno())
        b = line.encode("utf-8")
        self.size += len(b)
        self.h.update(b)

    def close(self) -> None:
        self.f.close()


def execute(out_dir: Path, plan: list[dict], runner, frozen_identity: dict, tags_fn, ps_fn) -> list[dict]:
    """Exactly len(plan) calls, in order, once each. No retry/repair/re-prompt. Returns the logged rows."""
    raw_dir = out_dir / RAW_DIR
    raw_dir.mkdir()
    log = CallLog(out_dir / "rc3_call_log.jsonl")
    rows = []
    try:
        for i, p in enumerate(plan):
            if ev.sha256_text(p["request"]) != p["request_sha256"]:
                raise RuntimeError(f"call {i}: request differs from the frozen hash")      # never reached if frozen
            log.verify(f"before call {i}")
            tags = tags_fn()
            digest = next((m.get("digest") for m in tags if m.get("name") == frozen_identity["model_id"]), None)
            loaded = [m.get("name") for m in ps_fn()]
            req_ts = _now()
            t0 = time.perf_counter()
            raw, err, err_msg = None, None, None
            runner.last_meta = {}
            if digest == frozen_identity["model_digest"]:
                try:
                    raw = runner.generate(p["request"])
                except Exception as e:  # noqa: BLE001 - recorded exactly, never retried
                    err, err_msg = type(e).__name__, str(e)[:500]
            else:
                err, err_msg = "DigestMismatch", f"digest before call {digest!r}"
            resp_ts = _now()
            v = ev.Validation(False, "RUNNER_ERROR") if err else ev.validate_output(raw)
            raw_sha = ev.sha256_text(raw) if raw is not None else None
            if raw is not None:
                (raw_dir / f"{p['signal_id']}.txt").write_text(raw, encoding="utf-8", newline="")
            row = {"call_index": i, "signal_id": p["signal_id"], "uid": p["uid"],
                   "request_sha256": p["request_sha256"], "c_input_sha256": p["c_input_sha256"],
                   "model": frozen_identity["model_id"], "model_digest_before_call": digest,
                   "settings": {"options": dict(runner.options), "think": runner.settings["think"],
                                "stream": runner.settings["stream"], "format": runner.settings["format"],
                                "output_json_schema_sha256": runner.settings["output_json_schema_sha256"]},
                   "loaded_models_before_call": loaded,
                   "request_utc": req_ts, "response_utc": resp_ts, "wall_s": round(time.perf_counter() - t0, 2),
                   "raw_sha256": raw_sha, "raw": raw,
                   "completion_status": "ERROR" if err else ("VALID" if v.ok else "INVALID"),
                   "error_class": err, "error_message": err_msg, "schema_failure": v.failure,
                   "n_claims": len(v.claims), "meta": dict(getattr(runner, "last_meta", {}) or {}),
                   "retries": 0, "repairs": 0, "re_prompts": 0}
            log.append(row)
            log.verify(f"after call {i}")
            rows.append(row)
            print(f"[rc3] call {i + 1}/{len(plan)} {p['signal_id']} {row['completion_status']} "
                  f"claims={row['n_claims']} wall={row['wall_s']}s", flush=True)
    finally:
        log.close()
    return rows


# ------------------------------------------------------------------------------------------- evaluation (pure)
def observed_identity(rows: list[dict], runner_model_id: str) -> dict:
    digests = {r["model_digest_before_call"] for r in rows}
    settings = [r["settings"] for r in rows]
    s0 = settings[0] if settings else {}
    same = all(s == s0 for s in settings)
    metas_model = {r["meta"].get("model") for r in rows if r["meta"].get("model") is not None}
    return {"model_id": runner_model_id if metas_model <= {runner_model_id} else sorted(metas_model),
            "model_digest": digests.pop() if len(digests) == 1 else sorted(map(str, digests)),
            "options": s0.get("options") if same else "VARIES", "think": s0.get("think") if same else "VARIES",
            "output_json_schema_sha256": s0.get("output_json_schema_sha256") if same else "VARIES",
            "n_calls": len(rows), "call_order": [r["signal_id"] for r in rows],
            "rc3_request_sha256": [r["request_sha256"] for r in rows],
            "retries": sum(r["retries"] for r in rows), "repairs": sum(r["repairs"] for r in rows),
            "re_prompts": sum(r["re_prompts"] for r in rows)}


def evaluate_run(rows: list[dict], plan_docs: dict[str, dict], cfg: dict, runner_model_id: str) -> dict:
    per, all_claims, invalid = [], [], 0
    for r in rows:
        res = rc3.evaluate_response(r["raw"], plan_docs[r["signal_id"]]) if r["error_class"] is None else \
            {"schema_valid": False, "failure": "RUNNER_ERROR", "claims": []}
        invalid += not res["schema_valid"]
        all_claims += res["claims"]
        m = rc3.metrics(res["claims"], 1, int(not res["schema_valid"]))
        per.append({"signal_id": r["signal_id"], "uid": r["uid"], "completion_status": r["completion_status"],
                    "schema_failure": res["failure"], **rc3._compact(m),
                    "strict_t_pointer_consistency": am.strict_consistency(m),
                    "claims": res["claims"]})
    agg = rc3.metrics(all_claims, len(rows), invalid)
    fi = am.frozen_identity(cfg)
    oi = observed_identity(rows, runner_model_id)
    d = am.decide(agg, ran=True, observed_identity=oi, frozen=fi)
    return {"aggregate": {**rc3._compact(agg), "strict_t_pointer_consistency": am.strict_consistency(agg)},
            "per_signal": per, "decision": d, "observed_identity": oi, "frozen_identity": fi,
            "thresholds": {"primary": am.PRIMARY, "safety": am.SAFETY, "min_parsed": am.MIN_PARSED},
            "baseline_under_amended_rules": json.loads(
                (am.amendment_dir() / am.OUTPUTS[0]).read_text(encoding="utf-8"))["baseline_under_amended_rules"]}


def _r(x: dict) -> str:
    return f"{x['correct']}/{x['total']} = {'n/a' if x['rate'] is None else f'{100 * x['rate']:.2f}%'}"


def evaluation_md(e: dict, run_id: str) -> str:
    a, d, b = e["aggregate"], e["decision"], e["baseline_under_amended_rules"]
    L = [f"# RC3 evaluation — run `{run_id}`", "",
         f"**Decision: {d['decision']}** (amendment 01; precedence NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS). "
         f"Primary gate: {d['primary']}. Safety gate: {d['safety']}. Identity drift: {d['identity_drift'] or 'none'}.",
         "", "## Addressing (decides)", "",
         "| Metric | Run | Threshold | Baseline (same 12 signals, pre-change) |", "|---|---|---|---|",
         f"| t_pointer_consistency (primary) | {_r(a['t_pointer_consistency'])} | >= 90% | "
         f"{_r(b['t_pointer_consistency'])} |",
         f"| invalid_pointer_rate (safety) | {_r(a['invalid_pointer_rate'])} | <= 5% | "
         f"{_r(b['invalid_pointer_rate'])} |",
         f"| parsed claims (min 24) | {a['parsed_numeric_claims']} of {a['total_numeric_claims']} numeric | >= 24 | — |",
         "", "## Value extraction (report only, does not decide)", "",
         "| Metric | Run | Baseline |", "|---|---|---|",
         f"| t_value_accuracy | {_r(a['t_value_accuracy'])} | {_r(b['report_only']['t_value_accuracy'])} |",
         f"| pointer_value_accuracy | {_r(a['pointer_value_accuracy'])} | "
         f"{_r(b['report_only']['pointer_value_accuracy'])} |",
         "", "## Diagnostics (report only)", "",
         f"- parse_failure_rate {_r(a['parse_failure_rate'])}; reasons {a['parse_failure_reasons']}",
         f"- strict t_pointer_consistency (parse failures = not consistent) {_r(a['strict_t_pointer_consistency'])} "
         f"(baseline {_r(b['strict_t_pointer_consistency'])})",
         f"- offset classes {a['offset_class']}; pointer status {a['pointer_status']}; t out of range "
         f"{a['t_out_of_range']}; schema-invalid responses {a['schema_invalid_responses']}/{a['responses']}; "
         f"non-numeric claims {a['non_numeric_claims']}/{a['total_claims']}",
         "", "## Per signal", "",
         "| Signal | status | numeric | parsed | consistency | invalid | t-value | pointer-value | parse fail | offsets |",
         "|---|---|---:|---:|---|---|---|---|---|---|"]
    for s in e["per_signal"]:
        L.append(f"| {s['signal_id']} | {s['completion_status']} | {s['total_numeric_claims']} | "
                 f"{s['parsed_numeric_claims']} | {_r(s['t_pointer_consistency'])} | {_r(s['invalid_pointer_rate'])} | "
                 f"{_r(s['t_value_accuracy'])} | {_r(s['pointer_value_accuracy'])} | {_r(s['parse_failure_rate'])} | "
                 f"{s['offset_class']} |")
    L += ["", "Frozen evaluator `scripts/ai_utility_rc3.py` + amendment 01 decision layer; thresholds unchanged.", ""]
    return "\n".join(L)


def recommendation(e: dict) -> list[str]:
    """Pre-registered interpretation (amendment 01), applied mechanically."""
    d, a = e["decision"]["decision"], e["aggregate"]
    out = []
    if d == "PASS":
        out.append("Evidence addressing failure mode corrected (RC3) on these 12 signals. This is NOT evidence that "
                   "AI trading utility is proven.")
        if (a["t_value_accuracy"]["rate"] or 0) < 0.9 or (a["pointer_value_accuracy"]["rate"] or 0) < 0.9:
            out.append("Value extraction remains below 90% (RC4 pattern): addressing is fixed, numbers are still "
                       "misread. Candidate next decisions for the owner: RC4 investigation, or RC1/RC5 design.")
        else:
            out.append("Candidate next decision for the owner: design the RC1/RC5 confirmation.")
    elif d == "FAIL":
        out.append("Explicit mapping did not correct addressing to the pre-registered level. Report the failure "
                   "pattern; do not change the model, run a new prompt experiment, create a strategy or cancel the AI "
                   "branch.")
    else:
        out.append(f"{d}: no RC3 conclusion; see the reason above.")
    out.append("No further experiment is started automatically; owner review is required.")
    return out


def final_report_md(run_id: str, manifest: dict, e: dict, integ: dict) -> str:
    rows = manifest["calls_summary"]
    d = e["decision"]
    L = [f"# RC3 confirmation run — final report (`{run_id}`)", "",
         f"- Completed: {manifest['completed']}; calls planned {rows['planned']}, completed {rows['completed']}, "
         f"failed {rows['failed']}, schema-invalid {rows['schema_invalid']}; retries/repairs/re-prompts 0.",
         f"- Model `{manifest['live_preflight']['identity']['model_id']}` digest "
         f"`{manifest['live_preflight']['identity']['model_digest']}`, Ollama "
         f"{manifest['live_preflight']['identity']['ollama_version']}; options {manifest['runner_settings']['options']}"
         f"; think {manifest['runner_settings']['think']}; identity drift: {d['identity_drift'] or 'none'}.",
         f"- **Decision: {d['decision']}** — primary {d['primary']}, safety {d['safety']}.",
         f"- Original artifact integrity: protected unchanged {integ['protected_unchanged']}, original design unchanged "
         f"{integ['original_design_unchanged']}, amendment unchanged {integ['amendment_unchanged']}, evaluator "
         f"unchanged {integ['evaluator_unchanged']}.", "",
         evaluation_md(e, run_id).split("\n", 2)[2], "",
         "## Pre-registered interpretation", ""]
    L += [f"- {x}" for x in recommendation(e)]
    L += ["", "## Limitations", "",
          "- One run, 12 signals, one call each; claims are clustered within responses (effective n closer to 12).",
          "- Automated evaluation only; no human grading; says nothing about usefulness (RC1/RC5 untested).",
          "- Rule-based parser: unparsed numeric claims are outside the primary denominator (see strict consistency).",
          "- Temperature 0 + fixed seed does not guarantee identical repeats.", ""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="the one authorized RC3 run")
    ap.add_argument("command", choices=("run", "verify"))
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()
    if args.command == "verify":
        return verify(args.run_id)
    run_id = args.run_id or "rc3-run_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = runs_root() / run_id
    if runs_root().exists() and any(runs_root().iterdir()):
        sys.exit(f"STOP: a run already exists under {runs_root()} (authorization covers ONE run)")

    aupf = _load("aupf_rc3", "scripts/ai_utility_pilot_full.py")
    from backtest.ai_utility_ollama import OUTPUT_JSON_SCHEMA_SHA256, OllamaRunner

    t_start = _now()
    with aupf.runner_locks(rc3.OUT_ROOT, run_id, "rc3-run"):            # 9. no other runner (OS-enforced)
        prot_before = rc3.protected_hashes()
        design_before = file_hashes(rc3.design_dir())
        checks, plan, cfg, acfg = static_preflight()
        bad = static_ok(checks)
        if bad:
            sys.exit(f"STOP: static preflight failed {bad}; nothing called or written")
        fi = am.frozen_identity(cfg)
        runner = OllamaRunner()
        live = {"options_equal_frozen": runner.options == fi["options"],
                "think_false": runner.settings["think"] is False and fi["think"] is False,
                "stream_false": runner.settings["stream"] is False,
                "schema_equal_frozen": OUTPUT_JSON_SCHEMA_SHA256 == fi["output_json_schema_sha256"]
                == runner.settings["output_json_schema_sha256"],
                "model_id_equal_frozen": runner.model_id == fi["model_id"],
                "loopback": aupf.loopback_probe()}
        live["identity"] = runner.runtime_identity()
        live["digest_equal_frozen"] = live["identity"]["model_digest"] == fi["model_digest"]
        live["ollama_version_equal_frozen"] = live["identity"]["ollama_version"] == cfg["model"]["ollama_version"]
        live["loaded_models"] = [m.get("name") for m in aupf._get("/api/ps").get("models", [])]
        live["cold_start_no_model_loaded"] = live["loaded_models"] == []
        live_bad = [k for k in ("options_equal_frozen", "think_false", "stream_false", "schema_equal_frozen",
                                "model_id_equal_frozen", "digest_equal_frozen", "ollama_version_equal_frozen",
                                "cold_start_no_model_loaded") if live[k] is not True]
        if not live["loopback"]["loopback_only"]:
            live_bad.append("loopback_only")
        if live_bad:
            sys.exit(f"STOP: live preflight failed {live_bad}; nothing called or written")
        if out_dir.exists():
            sys.exit(f"STOP: {out_dir} exists")
        out_dir.mkdir(parents=True)
        print(f"[rc3] preflight OK; run_dir={out_dir}", flush=True)
        aupf.keep_awake()                                                # same sleep guard as the original run

        t_inf = _now()
        rows = execute(out_dir, plan, runner, fi,
                       tags_fn=lambda: aupf._get("/api/tags", 30).get("models", []),
                       ps_fn=lambda: aupf._get("/api/ps", 30).get("models", []))
        t_end = _now()

        e = evaluate_run(rows, {p["signal_id"]: p["doc"] for p in plan}, cfg, runner.model_id)
        prot_after = rc3.protected_hashes()
        design_after = {k: v for k, v in file_hashes(rc3.design_dir()).items() if not k.startswith(RUNS_DIR + "/")}
        manifest = {
            "run_id": run_id, "authorization": "owner, 2026-12-04: one controlled 12-signal RC3 run (design + "
                                               "amendment 01)",
            "completed": len(rows) == 12, "started_utc": t_start, "inference_started_utc": t_inf,
            "inference_ended_utc": t_end,
            "calls_summary": {"planned": 12, "completed": sum(r["error_class"] is None for r in rows),
                              "failed": sum(r["error_class"] is not None for r in rows),
                              "schema_invalid": sum(r["completion_status"] == "INVALID" for r in rows),
                              "attempted": len(rows)},
            "static_preflight": checks, "live_preflight": live, "runner_settings": runner.settings,
            "frozen_identity": fi, "ollama_restart": "none (cold start verified: no model loaded)",
            "design_sha256": {"original": {n: design_before[n] for n in am.ORIGINAL_FILES},
                              "amendment_01": {f"{am.AMENDMENT_DIR}/{n}": design_before[f"{am.AMENDMENT_DIR}/{n}"]
                                               for n in am.OUTPUTS}},
            "scripts_sha256": {p: _sha((ROOT / p).read_bytes()) for p in (rc3.SCRIPT_REL, am.SCRIPT_REL, SCRIPT_REL,
                                                                          "backtest/ai_utility_ollama.py",
                                                                          "backtest/ai_utility_eval.py")},
        }
        (out_dir / "rc3_run_manifest.json").write_text(_json(manifest), encoding="utf-8", newline="\n")
        (out_dir / "rc3_evaluation.json").write_text(_json(e), encoding="utf-8", newline="\n")
        (out_dir / "rc3_evaluation.md").write_text(evaluation_md(e, run_id), encoding="utf-8", newline="\n")
        integ = {
            "protected_unchanged": prot_before == prot_after == {**prot_after, **cfg["protected_sha256"]},
            "protected_files": len(prot_after),
            "original_design_unchanged": all(design_after[n] == design_before[n] for n in am.ORIGINAL_FILES),
            "amendment_unchanged": all(design_after[f"{am.AMENDMENT_DIR}/{n}"] == design_before[f"{am.AMENDMENT_DIR}/{n}"]
                                       for n in am.OUTPUTS),
            "evaluator_unchanged": _sha((ROOT / rc3.SCRIPT_REL).read_bytes()) == cfg["evaluator"]["sha256"],
            "failed_or_interrupted_calls": [{"call_index": r["call_index"], "signal_id": r["signal_id"],
                                             "error_class": r["error_class"], "error_message": r["error_message"]}
                                            for r in rows if r["error_class"]],
            "new_files_sha256": None,
        }
        (out_dir / "rc3_final_report.md").write_text(final_report_md(run_id, manifest, e, integ), encoding="utf-8",
                                                     newline="\n")
        integ["new_files_sha256"] = file_hashes(out_dir)          # everything but this report itself
        (out_dir / "rc3_integrity_report.json").write_text(_json(integ), encoding="utf-8", newline="\n")
    print(f"[rc3] decision={e['decision']['decision']} primary={e['decision']['primary']} "
          f"safety={e['decision']['safety']} run_dir={out_dir}", flush=True)


def verify(run_id: str | None) -> None:
    """Read-only: re-evaluate from rc3_call_log.jsonl + raw files and compare with the written evaluation."""
    if not run_id:
        sys.exit("--run-id required")
    out_dir = runs_root() / run_id
    rows = [json.loads(x) for x in (out_dir / "rc3_call_log.jsonl").read_text(encoding="utf-8").splitlines()]
    for r in rows:
        f = out_dir / RAW_DIR / f"{r['signal_id']}.txt"
        if r["raw"] is not None and (f.read_text(encoding="utf-8") != r["raw"] or ev.sha256_text(r["raw"]) !=
                                     r["raw_sha256"]):
            sys.exit(f"raw response mismatch for {r['signal_id']}")
    _, plan, cfg, _ = static_preflight()
    e = evaluate_run(rows, {p["signal_id"]: p["doc"] for p in plan}, cfg, am.frozen_identity(cfg)["model_id"])
    same = (out_dir / "rc3_evaluation.json").read_text(encoding="utf-8") == _json(e)
    integ = json.loads((out_dir / "rc3_integrity_report.json").read_text(encoding="utf-8"))
    files_ok = {k: v for k, v in file_hashes(out_dir).items() if k != "rc3_integrity_report.json"} == \
        integ["new_files_sha256"]
    print(f"evaluation_reproduces={same} run_files_unchanged={files_ok} decision={e['decision']['decision']}")
    if not (same and files_ok):
        sys.exit(1)


if __name__ == "__main__":
    main()
