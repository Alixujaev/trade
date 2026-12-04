"""scripts/ai_utility_pilot.py: offline AI utility pilot `ai-utility-pilot-v1` (research only).

Builds the deterministic 120-signal sample and the D/A/B/C/P inputs from the pinned baseline snapshots, then runs
120 x 4 model arms x 3 repeats through an approved LOCAL runner. No runner is bundled (no local model exists in this
environment), so the default run stops at inference with status BLOCKED_NO_LOCAL_MODEL after writing every
input-side artifact. No network, no provider, no Alpaca call.

Outputs are written write-once to the git-ignored `data/oos_cache/ai_utility_pilot/<run_id>/`: arms C and P contain
rebased Alpaca bars and this repository is public.

Usage:
    python scripts/ai_utility_pilot.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402
import backtest.ai_utility_pilot as pl  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402

OUT_ROOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
N_REPEATS = 3
# LF SHA-256 at e2562da. The pilot refuses to run if any of these changed (R5/R6, frozen contracts, strategy).
PROTECTED_LF_SHA256 = {
    "ai_agent/__init__.py": "62ac352e92cf99af25a5586480094ce783e8deee9d4c29c5dcb9a7781a28895b",
    "ai_agent/egress.py": "42af1fa4b34c72d50251f3872315278255c7cd01abc112640191da31b4b464eb",
    "ai_agent/audit.py": "f22b19c0d66fd7ac507032eb07a750f1580034c5c6068e141860e288f3b4cfd8",
    "ai_agent/adapter.py": "b2a82d1ded784e3ed6874874ee3e358a62fc0e9164bf8090c2acbbe507bc6017",
    "docs/specs/ai-agent-v1.1-external-data-contract.md":
        "4f162f330501dee999bbfc647c07167abde2e522b7e0fb0b8c529fc4f79316a6",
    "tests/test_ai_agent_v11_egress.py": "473ebca3367bef617db9197c76d16ebed1982d2ff8c1d0286739b613bd23444c",
    "docs/specs/ai-agent-v1-contract.json": "2be26a3a80df01db640d84ac0f374b7531349a5b2d87551925b565726bbd8ae3",
    "strategy/breakout_retest.py": "787ef85b2d1ef5b1ecdda6a8f9456a159a3e2e4722f23f7584473bdd7f48eade",
    "strategy/scoring.py": "afc6a2178018c0b122c831b845f4b3b4b1fc6ba9a4b21e0edaa14a8e8cf6bcf9",
    "strategy/trend.py": "6d002f722a9b3ec1f941e712716b5b2e6075ce4e91651f628a7cc2f6596312dd",
    "execution/record.py": "4b1350b11a22a9cba970d9533e80c3895302caa8a7403d3ea8ff4837df74bfb3",
}


def protected_drift() -> dict[str, str]:
    return {p: h for p, h in PROTECTED_LF_SHA256.items() if lf_sha256(ROOT / p) != h}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def _json_text(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, allow_nan=False, default=str) + "\n"


def _jsonl_text(rows) -> str:
    return "".join(json.dumps(r, sort_keys=True, allow_nan=False, default=str) + "\n" for r in rows)


def _write_json(path: Path, obj) -> None:
    path.write_text(_json_text(obj), encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows) -> None:
    path.write_text(_jsonl_text(rows), encoding="utf-8", newline="\n")


def _put_input_artifact(path: Path, text: str, verify_only: bool) -> None:
    """Fresh run: write the input-side artifact. Resume: it must already exist byte-for-byte; it is never rewritten."""
    if not verify_only:
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
        raise pl.PilotDataError(f"resume refused: {path.name} differs from the re-derived frozen artifact")


# Written only after inference completes; a resumable run directory must not contain any of them.
FINAL_OUTPUTS = ("outputs_raw.jsonl", "outputs_normalized.jsonl", "machine_checks.jsonl", "grading_template.csv",
                 "grading_key_DO_NOT_OPEN_BEFORE_GRADING.jsonl", "novel_candidates.json", "metrics.json",
                 "experiment_manifest.json", "report.md")


def run_inference(inputs: list[pl.ArmInput], runner: ev.LocalModelRunner, n_repeats: int = N_REPEATS):
    """Every input x n_repeats, identical settings each time. Invalid output is recorded, never repaired/retried."""
    records, raw_rows, checks = [], [], []
    for inp in inputs:
        request = ev.compose_request(inp.text)
        req_sha = ev.sha256_text(request)
        for rep in range(1, n_repeats + 1):
            try:
                raw = runner.generate(request)
                failure_cls = None
            except Exception as e:  # noqa: BLE001 — recorded as a closed class; no message persisted
                raw, failure_cls = None, ("RUNNER_ERROR", type(e).__name__)
            if failure_cls:
                v = ev.Validation(False, "RUNNER_ERROR")
            else:
                v = ev.validate_output(raw)
            raw_sha = ev.sha256_text(raw) if raw is not None else None
            rec = ev.RunRecord(inp.uid, inp.arm, rep, inp.sha256, req_sha, raw_sha,
                               "VALID" if v.ok else "INVALID", v.failure, v.claims)
            records.append(rec)
            raw_rows.append({"uid": inp.uid, "arm": inp.arm, "repeat": rep, "raw_sha256": raw_sha, "raw": raw})
            for i, c in enumerate(v.claims):
                checks.append({"uid": inp.uid, "arm": inp.arm, "repeat": rep, "claim_index": i,
                               **ev.machine_check(c, inp.obj)})
    return records, raw_rows, checks


def grading_rows(run_id: str, records: list[ev.RunRecord], checks: list[dict]) -> tuple[list[dict], list[dict]]:
    """Blind grading template (no arm, no period, no outcome) and the separate unblinding key."""
    chk = {(c["uid"], c["arm"], c["repeat"], c["claim_index"]): c for c in checks}
    rows, key = [], []
    for r in records:
        for i, c in enumerate(r.claims):
            blind = ev.sha256_text(f"{run_id}|{r.uid}|{r.arm}|{r.repeat}|{i}")[:16]
            m = chk[(r.uid, r.arm, r.repeat, i)]
            rows.append({"blind_claim_id": blind, "claim": c["claim"], "claim_type": c["claim_type"],
                         "uncertainty": c["uncertainty"], "evidence_refs": " ".join(c["evidence_refs"]),
                         "evidence_refs_resolve": m["evidence_refs_resolve"],
                         "directive_language": m["directive_language"],
                         "forward_looking_language": m["forward_looking_language"],
                         "outside_knowledge_language": m["outside_knowledge_language"],
                         "suggested_class": m["suggested_class"] or "", "grade": "", "notes": ""})
            key.append({"blind_claim_id": blind, "uid": r.uid, "arm": r.arm, "repeat": r.repeat, "claim_index": i})
    rows.sort(key=lambda x: x["blind_claim_id"])   # shuffles arms deterministically
    return rows, key


GRADING_COLUMNS = ("blind_claim_id", "claim", "claim_type", "uncertainty", "evidence_refs", "evidence_refs_resolve",
                   "directive_language", "forward_looking_language", "outside_knowledge_language",
                   "suggested_class", "grade", "notes")


def run_pilot(run_id: str, *, runner: ev.LocalModelRunner | None = None, out_root: Path = OUT_ROOT,
              resume: bool = False) -> dict:
    """resume=True continues an interrupted run in its existing directory: the input-side artifacts are re-derived and
    must equal the persisted ones byte-for-byte (nothing is rewritten), and no final output may exist yet. The runner
    is then responsible for serving the already persisted calls (see scripts/ai_utility_pilot_full.py)."""
    drift = protected_drift()
    if drift:
        raise pl.PilotDataError(f"protected files changed: {sorted(drift)}")
    run_dir = Path(out_root) / run_id
    if resume:
        if runner is None:
            raise pl.PilotDataError("resume refused: a runner is required")
        if not run_dir.is_dir():
            raise pl.PilotDataError(f"resume refused: run directory {run_dir} does not exist")
        done = [f for f in FINAL_OUTPUTS if (run_dir / f).exists()]
        if done:
            raise pl.PilotDataError(f"resume refused: final outputs already exist: {done}")
    else:
        run_dir.mkdir(parents=True, exist_ok=False)

    segments = pl.load_segments()
    universe, integrity = pl.build_signal_universe(segments)
    sample = pl.stratified_sample(universe)
    pairs = pl.placebo_pairs(sample)
    inputs, controls = pl.build_inputs(segments, sample, pairs)
    sample_ids = {s.uid for s in sample}
    holdout = sorted(s.uid for s in universe if s.uid not in sample_ids)

    by_key = {(i.uid, i.arm): i for i in inputs}
    placebo_check = all(by_key[(u, "P")].sha256 == by_key[(pairs[u], "C")].sha256 for u in pairs)

    put = lambda name, text: _put_input_artifact(run_dir / name, text, resume)  # noqa: E731
    put("sample_manifest.json", _json_text({
        "sample_size": len(sample), "seed": pl.SAMPLE_SEED, "strata": "period/executed/target_source/spy_regime",
        "allocation": pl.allocation_table(universe, sample), "signals": [s.manifest_row() for s in sample]}))
    put("holdout_manifest.json", _json_text({"purpose": "NOVEL confirmation only (signals never shown to a model)",
                                             "n": len(holdout), "uids": holdout}))
    put("placebo_pairs.json", _json_text({"seed": pl.PLACEBO_SEED, "pairs": pairs,
                                          "p_input_equals_partner_c_input": placebo_check}))
    put("inputs.jsonl", _jsonl_text([{"uid": i.uid, "arm": i.arm, "input_sha256": i.sha256, "input": i.text}
                                     for i in inputs]))
    put("input_hashes.json", _json_text({f"{i.uid}#{i.arm}": i.sha256 for i in inputs}))
    put("controls_D.json", _json_text(controls))
    put("instruction.txt", ev.INSTRUCTION)

    status = "BLOCKED_NO_LOCAL_MODEL"
    records: list[ev.RunRecord] = []
    raw_rows: list[dict] = []
    checks: list[dict] = []
    model = {"status": "UNAVAILABLE", "required": ev.REQUIRED_RUNTIME}
    if runner is not None:
        model = {"status": "AVAILABLE", "model_id": runner.model_id, "settings": runner.settings}
        records, raw_rows, checks = run_inference(inputs, runner)
        status = "INFERENCE_COMPLETE_GRADING_PENDING"
    _write_jsonl(run_dir / "outputs_raw.jsonl", raw_rows)
    _write_jsonl(run_dir / "outputs_normalized.jsonl", [r.__dict__ | {"claims": list(r.claims)} for r in records])
    _write_jsonl(run_dir / "machine_checks.jsonl", checks)
    rows, key = grading_rows(run_id, records, checks)
    with (run_dir / "grading_template.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=GRADING_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    _write_jsonl(run_dir / "grading_key_DO_NOT_OPEN_BEFORE_GRADING.jsonl", key)
    _write_json(run_dir / "novel_candidates.json", {"results_allowed": list(ev.NOVEL_RESULTS), "candidates": [],
                                                    "confirmation_set": "holdout_manifest.json"})

    metrics = {
        "status": status,
        "model_runs_expected": len(inputs) * N_REPEATS,
        "model_runs_executed": len(records),
        "reproducibility": ev.reproducibility(records),
        "placebo": ev.placebo_dependence(records),
        "hallucination": ev.hallucination_share([]),
        "anomaly_detection": {"status": "NOT_EVALUABLE",
                              "reason": "snapshot validation reports 0 BLOCKING / 0 HARD_FAIL series and bars_all is "
                                        "split/dividend-adjusted, so no repository-verified anomaly is observable "
                                        "in the model input"},
        "novel_findings": {"candidates": 0, "confirmed": 0},
    }
    _write_json(run_dir / "metrics.json", metrics)
    manifest = {
        "experiment_id": pl.EXPERIMENT_ID, "run_id": run_id, "status": status,
        "created_utc": datetime.now(timezone.utc).isoformat(), "git_commit": _git("rev-parse", "HEAD"),
        "baseline_run": str(pl.BASELINE_RUN), "data": {p: segments[p].provenance for p in pl.PERIODS},
        "boundary": pl.BOUNDARY.isoformat(), "universe_size": len(universe),
        "universe_executed": sum(s.executed for s in universe), "sample_size": len(sample),
        "arms": {"control": pl.CONTROL_ARM, "model": list(pl.MODEL_ARMS)}, "repeats": N_REPEATS,
        "c_window": pl.C_WINDOW, "b_fields": list(pl.B_FIELDS), "b_excluded": pl.B_EXCLUDED,
        "instruction_id": ev.INSTRUCTION_ID, "instruction_sha256": ev.INSTRUCTION_SHA256,
        "model": model, "integrity": integrity | {"placebo_p_equals_partner_c": placebo_check},
        "protected_lf_sha256": PROTECTED_LF_SHA256, "network": "none", "provider_calls": 0,
    }
    _write_json(run_dir / "experiment_manifest.json", manifest)
    (run_dir / "report.md").write_text(report_md(manifest, metrics, len(holdout)), encoding="utf-8", newline="\n")
    return {"run_dir": str(run_dir), "status": status, "manifest": manifest, "metrics": metrics}


def report_md(m: dict, met: dict, n_holdout: int) -> str:
    i = m["integrity"]
    L = [f"# AI utility pilot `{m['run_id']}`", "",
         f"**Status: `{m['status']}`**. Pilot classification: **NEEDS MORE EVIDENCE** (no model output exists).", "",
         "## FACT", "",
         f"- Universe {m['universe_size']} signals ({m['universe_executed']} executed); sample {m['sample_size']}; "
         f"holdout {n_holdout}.",
         f"- Cutoff proof: {i['cutoff_passed']}/{i['cutoff_checked']} setups identical on bars <= k.",
         f"- SPY regime point-in-time: {i['spy_pit_passed']}/{i['spy_pit_checked']}; equals baseline column "
         f"{i['spy_csv_equal']}/{i['spy_csv_compared']}.",
         f"- target_source equals baseline column {i['target_source_csv_equal']}/{i['target_source_csv_compared']}.",
         f"- Placebo input equals its partner's C input: {i['placebo_p_equals_partner_c']}.",
         f"- Instruction SHA-256 `{m['instruction_sha256']}`; C window {m['c_window']} sessions.",
         f"- Model runs executed {met['model_runs_executed']} of {met['model_runs_expected']}.",
         f"- Model: {m['model']['status']}. Required: {m['model'].get('required', '')}.", "",
         "## OBSERVATION", "",
         "- No grading, placebo, reproducibility or hallucination measurement exists: every denominator is 0.",
         f"- Anomaly detection: {met['anomaly_detection']['status']} ({met['anomaly_detection']['reason']}).", "",
         "## RECOMMENDATION", "",
         "- Owner decision: approve a specific local runtime and model, then re-run this script with that runner.",
         ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description="offline AI utility pilot (local model only)")
    ap.add_argument("--run-id", default="ai-utility-pilot-v1_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    args = ap.parse_args()
    out = run_pilot(args.run_id)
    print(f"run_dir={out['run_dir']}")
    print(f"status={out['status']}")


if __name__ == "__main__":
    main()
