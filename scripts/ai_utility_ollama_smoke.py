"""scripts/ai_utility_ollama_smoke.py: smoke test of the local Ollama runner for `ai-utility-pilot-v1`.

Three predetermined inputs from an existing pilot run (arms A, B and C of the first signal in the sorted sample
manifest), each run 3 times with identical settings through the unchanged pilot validator. Local loopback only.
Results are written to the git-ignored run directory as `smoke_<id>/`. It does not start the 1,440-run pilot.

Usage:
    python scripts/ai_utility_ollama_smoke.py --pilot-run ai-utility-pilot-v1_20261129T000000Z
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402
from backtest.ai_utility_ollama import OUTPUT_JSON_SCHEMA_SHA256, OllamaRunner  # noqa: E402

PILOT_ROOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
SMOKE_ARMS = ("C", "B", "A")      # C first: the first call after model load evaluates the full prompt
N_REPEATS = 3


def load_cases(run_dir: Path) -> list[dict]:
    first = json.loads((run_dir / "sample_manifest.json").read_text(encoding="utf-8"))["signals"][0]["uid"]
    rows = [json.loads(l) for l in (run_dir / "inputs.jsonl").read_text(encoding="utf-8").splitlines()]
    cases = []
    for arm in SMOKE_ARMS:
        r = next(x for x in rows if x["uid"] == first and x["arm"] == arm)
        if hashlib.sha256(r["input"].encode("utf-8")).hexdigest() != r["input_sha256"]:
            raise RuntimeError("stored input does not match its hash")
        cases.append(r)
    return cases


def run_smoke(pilot_run: str, runner: OllamaRunner) -> dict:
    run_dir = PILOT_ROOT / pilot_run
    out_dir = run_dir / ("smoke_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    out_dir.mkdir(parents=False, exist_ok=False)
    identity = runner.runtime_identity()
    results = []
    t_all = time.perf_counter()
    for case in load_cases(run_dir):
        request = ev.compose_request(case["input"])
        doc = json.loads(case["input"])
        for rep in range(1, N_REPEATS + 1):
            raw, err = None, None
            try:
                raw = runner.generate(request)
            except Exception as e:  # noqa: BLE001 — closed class recorded; no message persisted
                err = type(e).__name__
            v = ev.Validation(False, "RUNNER_ERROR") if err else ev.validate_output(raw)
            checks = [ev.machine_check(c, doc) for c in v.claims]
            results.append({
                "uid": case["uid"], "arm": case["arm"], "repeat": rep, "input_sha256": case["input_sha256"],
                "input_chars": len(case["input"]), "request_sha256": ev.sha256_text(request),
                "raw_sha256": ev.sha256_text(raw) if raw is not None else None, "raw": raw,
                "valid": v.ok, "failure": v.failure, "error_class": err, "n_claims": len(v.claims),
                "refs_resolve_all": all(c["evidence_refs_resolve"] for c in checks) if checks else None,
                "flags": {k: sum(bool(c[k]) for c in checks) for k in
                          ("directive_language", "forward_looking_language", "outside_knowledge_language")},
                "meta": dict(runner.last_meta), "claims": list(v.claims)})
    elapsed = round(time.perf_counter() - t_all, 1)
    by_arm = {}
    for arm in SMOKE_ARMS:
        rs = [r for r in results if r["arm"] == arm]
        valid = [r for r in rs if r["valid"]]
        sets = [ev.claim_set(r["claims"]) for r in valid]
        jac = [ev.jaccard(sets[i], sets[j]) for i in range(len(sets)) for j in range(i + 1, len(sets))]
        by_arm[arm] = {
            "runs": len(rs), "valid": len(valid), "invalid_rate": 1 - len(valid) / len(rs),
            "exact_duplicate_all_repeats": len({r["raw_sha256"] for r in rs}) == 1 and rs[0]["raw_sha256"] is not None,
            "distinct_outputs": len({r["raw_sha256"] for r in rs}),
            "pairwise_jaccard": jac,
            "prompt_eval_counts": [r["meta"].get("prompt_eval_count") for r in rs],
            "eval_counts": [r["meta"].get("eval_count") for r in rs],
            "done_reasons": [r["meta"].get("done_reason") for r in rs],
            "elapsed_s": [r["meta"].get("elapsed_s") for r in rs],
            "output_sha256": [r["raw_sha256"] for r in rs],
        }
    summary = {"pilot_run": pilot_run, "identity": identity, "settings": runner.settings,
               "instruction_sha256": ev.INSTRUCTION_SHA256, "output_json_schema_sha256": OUTPUT_JSON_SCHEMA_SHA256,
               "total_elapsed_s": elapsed, "by_arm": by_arm}
    (out_dir / "smoke_results.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in results),
                                                 encoding="utf-8", newline="\n")
    (out_dir / "smoke_summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n",
                                                encoding="utf-8", newline="\n")
    return {"out_dir": str(out_dir), "summary": summary, "results": results}


def main() -> None:
    ap = argparse.ArgumentParser(description="local Ollama smoke test for the AI utility pilot")
    ap.add_argument("--pilot-run", required=True)
    args = ap.parse_args()
    out = run_smoke(args.pilot_run, OllamaRunner())
    print(json.dumps(out["summary"], indent=1, sort_keys=True))
    print(f"out_dir={out['out_dir']}")


if __name__ == "__main__":
    main()
