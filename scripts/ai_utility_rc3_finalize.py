"""Finalize the interrupted RC3 run as VOID (owner instruction, 2026-12-04). Offline, no model calls.

Reads the existing run directory (rc3_call_log.jsonl + rc3_raw_responses/), verifies it against the frozen design,
re-evaluates the completed calls with the frozen evaluator (scripts/ai_utility_rc3.py) and the amendment 01 decision
layer, and writes, write-once, into the same run directory:

    rc3_evaluation.json  rc3_evaluation.md  rc3_integrity_report.json  rc3_final_report.md

It never contacts Ollama, never resumes/retries, never edits existing run data and never touches thresholds.
`rc3_evaluation.json` is byte-compatible with `ai_utility_rc3_run.py verify --run-id <id>`.

    python scripts/ai_utility_rc3_finalize.py finalize --run-id rc3-run_20261204T065712Z
    python scripts/ai_utility_rc3_finalize.py verify   --run-id rc3-run_20261204T065712Z
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


run = _load("aurc3_run_fin", "scripts/ai_utility_rc3_run.py")
am, rc3 = run.am, run.rc3

SCRIPT_REL = "scripts/ai_utility_rc3_finalize.py"
NEW_FILES = ("rc3_evaluation.json", "rc3_evaluation.md", "rc3_integrity_report.json", "rc3_final_report.md")
INTERRUPTION = {
    "cause": "Claude Code terminated the background runner process because the system was low on memory "
             "(about 214 MB of 16 GB free; qwen3:8b resident on CPU at about 7.9 GB). Not a runner/model error.",
    "in_flight_signal": "S06",
    "in_flight_note": "S06 request was sent; the process was killed before any response was persisted. No log row, "
                      "no raw file. Not retried.",
    "never_sent": ["S07", "S08", "S09", "S10", "S11", "S12"],
    "evidence": "rc3_call_log.jsonl holds exactly 5 rows (S01-S05); rc3_raw_responses/ holds exactly S01-S05.txt.",
    "artifacts_not_written_by_runner": ["rc3_run_manifest.json"],
}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write_once(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as f:      # refuses to overwrite anything
        f.write(text)


def _design_hashes() -> dict[str, str]:
    return {k: v for k, v in run.file_hashes(rc3.design_dir()).items() if not k.startswith(run.RUNS_DIR + "/")}


# ------------------------------------------------------------------------------------------- verification (pure)
def load_rows(out_dir: Path) -> list[dict]:
    return [json.loads(x) for x in (out_dir / "rc3_call_log.jsonl").read_text(encoding="utf-8").splitlines()]


def check_run_data(out_dir: Path, rows: list[dict], plan: list[dict], fi: dict) -> dict:
    """Every logged call must be a clean, frozen-identity call; the raw files must match the log exactly."""
    raw_dir = out_dir / run.RAW_DIR
    raw_files = sorted(p.name for p in raw_dir.iterdir()) if raw_dir.is_dir() else []
    n = len(rows)
    c = {
        "rows": n,
        "call_index_contiguous": [r["call_index"] for r in rows] == list(range(n)),
        "order_is_frozen_prefix": [r["signal_id"] for r in rows] == fi["call_order"][:n],
        "request_sha256_match_frozen": [r["request_sha256"] for r in rows] == fi["rc3_request_sha256"][:n]
        == [p["request_sha256"] for p in plan[:n]],
        "c_input_sha256_match": [r["c_input_sha256"] for r in rows] == [p["c_input_sha256"] for p in plan[:n]],
        "digest_match_frozen": all(r["model_digest_before_call"] == fi["model_digest"] for r in rows),
        "model_match_frozen": all(r["model"] == fi["model_id"] and r["meta"].get("model") == fi["model_id"]
                                  for r in rows),
        "settings_match_frozen": all(r["settings"]["options"] == fi["options"] and r["settings"]["think"] is False
                                     and r["settings"]["stream"] is False and r["settings"]["output_json_schema_sha256"]
                                     == fi["output_json_schema_sha256"] for r in rows),
        "no_errors": all(r["error_class"] is None for r in rows),
        "no_retry_repair_reprompt": all(r["retries"] == r["repairs"] == r["re_prompts"] == 0 for r in rows),
        "raw_files_exactly_logged": raw_files == [f"{r['signal_id']}.txt" for r in rows if r["raw"] is not None],
        "raw_files_equal_log": all((raw_dir / f"{r['signal_id']}.txt").read_text(encoding="utf-8") == r["raw"]
                                   and ev.sha256_text(r["raw"]) == r["raw_sha256"] for r in rows if r["raw"]),
        "statuses": {r["signal_id"]: r["completion_status"] for r in rows},
        "done_reasons": {r["signal_id"]: r["meta"].get("done_reason") for r in rows},
    }
    c["ok"] = all(v is True for k, v in c.items() if k not in ("rows", "statuses", "done_reasons"))
    return c


# ------------------------------------------------------------------------------------------- reports
def evaluation_md(e: dict, run_id: str, rows: list[dict]) -> str:
    n = len(rows)
    head = [f"# RC3 evaluation — run `{run_id}` (INTERRUPTED, finalized as VOID)", "",
            f"> **Decision: VOID.** Only {n}/12 frozen calls completed ({', '.join(r['signal_id'] for r in rows)}); "
            "S06 was in flight when the process was killed and has no persisted response; S07–S12 were never sent. "
            f"Identity drift: {', '.join(e['decision']['identity_drift'])}. All metrics below are descriptive, "
            "report-only observations on the completed calls and cannot establish RC3 PASS or FAIL.", ""]
    return "\n".join(head) + "\n" + run.evaluation_md(e, run_id).split("\n", 2)[2]


def final_report_md(run_id: str, e: dict, rows: list[dict], integ: dict) -> str:
    a, d = e["aggregate"], e["decision"]
    n = len(rows)
    L = [f"# RC3 confirmation run — final report (`{run_id}`)", "",
         "## Decision: VOID", "",
         f"- **Completed calls: {n}/12** ({', '.join(r['signal_id'] for r in rows)}; all VALID, done_reason stop).",
         "- **S06 was interrupted without a persisted response** (request sent; process killed before the response "
         "was written; not retried).",
         "- **S07–S12 were never sent.**",
         "- Retries, repairs, re-prompts: 0. No call was resumed or repeated.",
         f"- Cause: {INTERRUPTION['cause']}",
         f"- Why VOID: amendment 01 requires the frozen 12-call identity; observed drift in "
         f"{', '.join(d['identity_drift'])}. Precedence NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS, so the gates "
         f"below are not applied (primary: {d['primary']}, safety: {d['safety']}).",
         "- **Partial metrics are descriptive only and cannot establish RC3 PASS or FAIL.**",
         "- **No AI utility conclusion is supported.**", "",
         "## Identity of the completed calls", "",
         f"- Model `{e['frozen_identity']['model_id']}` digest `{e['frozen_identity']['model_digest']}` on every "
         f"completed call; options {e['frozen_identity']['options']}; think false; schema sha "
         f"`{e['frozen_identity']['output_json_schema_sha256']}`; request hashes equal the frozen S01–S0{n} hashes.",
         "",
         f"## Report-only observations ({n} completed signals)", "",
         f"- Addressing: t_pointer_consistency {run._r(a['t_pointer_consistency'])}; offset classes "
         f"{a['offset_class']} (baseline on the same signals was MINUS_T / T_AS_INDEX).",
         f"- invalid_pointer_rate {run._r(a['invalid_pointer_rate'])}; parse_failure_rate "
         f"{run._r(a['parse_failure_rate'])}; strict consistency {run._r(a['strict_t_pointer_consistency'])}.",
         f"- Numeric value accuracy: t_value_accuracy {run._r(a['t_value_accuracy'])}; pointer_value_accuracy "
         f"{run._r(a['pointer_value_accuracy'])} — numbers are misread about half the time even where the pointer "
         "is correct.",
         "- These are 5 of 12 pre-selected signals, claims are clustered within responses, and the 7 missing "
         "signals are not missing at random with respect to anything known. They are suggestive at most.", "",
         "| Signal | parsed | consistency | invalid | t-value | pointer-value |", "|---|---:|---|---|---|---|"]
    for s in e["per_signal"]:
        L.append(f"| {s['signal_id']} | {s['parsed_numeric_claims']} | {run._r(s['t_pointer_consistency'])} | "
                 f"{run._r(s['invalid_pointer_rate'])} | {run._r(s['t_value_accuracy'])} | "
                 f"{run._r(s['pointer_value_accuracy'])} |")
    L += ["", "## Artifact integrity", "",
          f"- Protected originals unchanged ({integ['protected_files']} files): {integ['protected_unchanged']}.",
          f"- Original RC3 design unchanged: {integ['original_design_unchanged']}; amendment 01 unchanged: "
          f"{integ['amendment_unchanged']}; evaluator sha unchanged: {integ['evaluator_unchanged']}.",
          f"- Existing run data (call log + raw responses) unchanged by finalization: "
          f"{integ['existing_run_data_unchanged']}.",
          "- New files and hashes: see `rc3_integrity_report.json` (`finalize_new_files_sha256`).", "",
          "## Limitations", "",
          "- VOID run: no RC3 verdict exists. 5 signals, one call each, automated evaluation only, no human grading.",
          "- S06's interruption is documented from the session (process termination notice and Ollama activity), "
          "not from a persisted artifact; the runner never wrote `rc3_run_manifest.json`.",
          "- Says nothing about usefulness (RC1/RC5 untested). Thresholds were not changed.", "",
          "## Next step", "",
          "- None started. Any rerun or resume requires a new, explicit owner authorization.", ""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def finalize(run_id: str) -> None:
    out_dir = run.runs_root() / run_id
    if not (out_dir / "rc3_call_log.jsonl").is_file():
        sys.exit(f"STOP: no call log in {out_dir}")
    existing = [f for f in NEW_FILES + ("rc3_run_manifest.json",) if (out_dir / f).exists()]
    if existing:
        sys.exit(f"STOP: {existing} already exist; finalization is write-once")

    prot_before, design_before = rc3.protected_hashes(), _design_hashes()
    run_before = run.file_hashes(out_dir)
    checks, plan, cfg, _ = run.static_preflight()
    bad = run.static_ok(checks)
    if bad:
        sys.exit(f"STOP: frozen design check failed {bad}; nothing written")
    fi = am.frozen_identity(cfg)
    rows = load_rows(out_dir)
    data = check_run_data(out_dir, rows, plan, fi)
    if not data["ok"]:
        sys.exit(f"STOP: run data check failed {data}; nothing written")

    e = run.evaluate_run(rows, {p["signal_id"]: p["doc"] for p in plan}, cfg, fi["model_id"])
    if e["decision"]["decision"] != "VOID":
        sys.exit(f"STOP: expected VOID for an incomplete run, got {e['decision']}")

    _write_once(out_dir / "rc3_evaluation.json", run._json(e))
    _write_once(out_dir / "rc3_evaluation.md", evaluation_md(e, run_id, rows))

    prot_after, design_after = rc3.protected_hashes(), _design_hashes()
    run_after = run.file_hashes(out_dir)
    integ = {
        "run_id": run_id, "finalized_by": SCRIPT_REL, "finalize_script_sha256": _sha((ROOT / SCRIPT_REL).read_bytes()),
        "decision": "VOID", "interruption": INTERRUPTION,
        "calls": {"planned": 12, "completed": len(rows), "in_flight_no_response": 1, "never_sent": 6,
                  "retries": 0, "repairs": 0, "re_prompts": 0},
        "frozen_design_checks": checks, "run_data_checks": data,
        "protected_unchanged": prot_before == prot_after == {**prot_after, **cfg["protected_sha256"]},
        "protected_files": len(prot_after),
        "original_design_unchanged": all(design_after[n] == design_before[n] for n in am.ORIGINAL_FILES),
        "amendment_unchanged": all(design_after[f"{am.AMENDMENT_DIR}/{n}"] == design_before[f"{am.AMENDMENT_DIR}/{n}"]
                                   for n in am.OUTPUTS),
        "design_dir_unchanged": design_before == design_after,
        "evaluator_unchanged": _sha((ROOT / rc3.SCRIPT_REL).read_bytes()) == cfg["evaluator"]["sha256"],
        "existing_run_data_sha256": run_before,
        "existing_run_data_unchanged": all(run_after.get(k) == v for k, v in run_before.items()),
        "model_calls_made": 0, "ollama_contacted": False,
        "new_files_sha256": None, "finalize_new_files_sha256": None,
    }
    _write_once(out_dir / "rc3_final_report.md", final_report_md(run_id, e, rows, integ))
    allf = run.file_hashes(out_dir)
    integ["new_files_sha256"] = allf                     # every file but this report (run.verify compatible)
    integ["finalize_new_files_sha256"] = {k: allf[k] for k in NEW_FILES if k in allf}
    _write_once(out_dir / "rc3_integrity_report.json", run._json(integ))
    print(f"[rc3-finalize] decision=VOID calls={len(rows)}/12 drift={e['decision']['identity_drift']} "
          f"integrity_ok={integ['protected_unchanged'] and integ['design_dir_unchanged'] and integ['existing_run_data_unchanged']}")


def verify(run_id: str) -> None:
    """Read-only: re-evaluate, compare with the written evaluation, check every hash in the integrity report."""
    out_dir = run.runs_root() / run_id
    checks, plan, cfg, _ = run.static_preflight()
    fi = am.frozen_identity(cfg)
    rows = load_rows(out_dir)
    data = check_run_data(out_dir, rows, plan, fi)
    e = run.evaluate_run(rows, {p["signal_id"]: p["doc"] for p in plan}, cfg, fi["model_id"])
    integ = json.loads((out_dir / "rc3_integrity_report.json").read_text(encoding="utf-8"))
    same = (out_dir / "rc3_evaluation.json").read_text(encoding="utf-8") == run._json(e)
    files_ok = {k: v for k, v in run.file_hashes(out_dir).items() if k != "rc3_integrity_report.json"} == \
        integ["new_files_sha256"]
    prot_ok = rc3.protected_hashes() == {**rc3.protected_hashes(), **cfg["protected_sha256"]}
    ok = same and files_ok and data["ok"] and prot_ok and not run.static_ok(checks) and \
        e["decision"]["decision"] == "VOID"
    print(f"evaluation_reproduces={same} run_files_unchanged={files_ok} run_data_ok={data['ok']} "
          f"protected_ok={prot_ok} frozen_design_ok={not run.static_ok(checks)} decision={e['decision']['decision']}")
    if not ok:
        sys.exit(1)


def main() -> None:
    ap = argparse.ArgumentParser(description="finalize the interrupted RC3 run as VOID (offline)")
    ap.add_argument("command", choices=("finalize", "verify"))
    ap.add_argument("--run-id", required=True)
    args = ap.parse_args()
    (finalize if args.command == "finalize" else verify)(args.run_id)


if __name__ == "__main__":
    main()
