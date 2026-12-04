"""scripts/ai_utility_partial_analysis.py: read-only analysis of an early-stopped `ai-utility-pilot-v1` full run.

The run is analysed as PARTIAL_EARLY_STOPPED. Nothing is inferred, retried, imputed, regenerated or rewritten:
- integrity: the persisted call_log.jsonl and the frozen configuration pass the same strict checks a resume uses
  (scripts/ai_utility_pilot_full.py: static_checks + prepare_resume): inputs re-derived and equal to the frozen run,
  call indices contiguous from 0, every record equal to the canonical call sequence (uid/arm/repeat/input and request
  SHA-256), recorded model digest, raw-output hash and re-validation outcome. The log's SHA-256 is checked again after
  the analysis; the run directory is never written.
- populations: PRIMARY = uid blocks whose 12 calls (A/B/C/P x repeats 1-3) are all persisted; SECONDARY = blocks
  with some calls persisted (the incomplete block: A/B/C only). They are computed separately and never pooled.
  A RUNNER_ERROR call stays in coverage counts but is never a valid model result.
- metrics: the frozen pilot metrics (backtest/ai_utility_eval.py: reproducibility, placebo_dependence, machine_check,
  Wilson intervals) applied per population, plus decompositions of the same quantities (per repeat pair, per uid) and
  uid-cluster percentile bootstrap intervals for means (fixed seed; SUPPLEMENTARY, not pre-registered).
- utility relative to control D is graded by a blind human reviewer in the frozen design (GRADE_CLASSES); no grade
  exists, so it is reported NOT_EVALUABLE, never estimated. A blind grading template for the PRIMARY population is
  written for that step (the existing grading_rows code; the key is kept in a separate file).

Outputs go to a new sibling directory `<out_root>/<run_id>.partial_analysis/` (write-once). Same inputs -> identical
bytes (no timestamps), so the analysis can be reproduced and compared.

Usage:
    python scripts/ai_utility_partial_analysis.py --frozen-run ai-utility-pilot-v1_20261129T000000Z \
        --run-id ai-utility-pilot-v1_full_20261130T053448Z [--out DIR]
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import importlib.util
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402
import backtest.ai_utility_pilot as pl  # noqa: E402

_spec = importlib.util.spec_from_file_location("aupf", ROOT / "scripts" / "ai_utility_pilot_full.py")
aupf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aupf)
aup = aupf.aup

STATUS = "PARTIAL_EARLY_STOPPED"
REPEATS = tuple(range(1, aup.N_REPEATS + 1))
REPEAT_PAIRS = ((1, 2), (2, 3), (1, 3))
BOOT_B = 10_000
BOOT_SEED = "ai-utility-pilot-v1/partial-analysis/bootstrap"
FLAGS = ("evidence_refs_resolve", "directive_language", "forward_looking_language", "outside_knowledge_language")


class AnalysisRefused(Exception):
    """The persisted data cannot be analysed safely (it changed, or populations would mix)."""


# ------------------------------------------------------------------------------------------- coverage / populations
def block_coverage(rows: list[dict], sequence: list[dict]) -> dict:
    """Per uid: which (arm, repeat) calls of its fixed 12-call block are persisted. rows must already be validated
    against `sequence` (aupf.validate_persisted_calls)."""
    expected: dict[str, set] = {}
    for s in sequence:
        expected.setdefault(s["uid"], set()).add((s["arm"], s["repeat"]))
    present: dict[str, set] = {}
    for r in rows:
        present.setdefault(r["uid"], set()).add((r["arm"], r["repeat"]))
    complete = sorted(u for u, got in present.items() if got == expected[u])
    partial = {u: {"present": sorted(f"{a}{k}" for a, k in got), "missing": sorted(f"{a}{k}" for a, k in
                                                                                     expected[u] - got)}
               for u, got in sorted(present.items()) if got != expected[u]}
    return {"uids_in_design": len(expected), "complete_uids": complete, "partial_uids": partial,
            "unstarted_uids": len(expected) - len(present)}


def record_from_row(r: dict) -> ev.RunRecord:
    """The pilot's RunRecord for one persisted call (claims re-derived by the frozen validator)."""
    if r["error_class"] is not None:
        return ev.RunRecord(r["uid"], r["arm"], r["repeat"], r["input_sha256"], r["request_sha256"], None,
                            "INVALID", "RUNNER_ERROR")
    v = ev.validate_output(r["raw"])
    return ev.RunRecord(r["uid"], r["arm"], r["repeat"], r["input_sha256"], r["request_sha256"], r["raw_sha256"],
                        "VALID" if v.ok else "INVALID", v.failure, v.claims)


def split_populations(records: list[ev.RunRecord], coverage: dict) -> tuple[list[ev.RunRecord], list[ev.RunRecord]]:
    """(primary, secondary). Primary holds complete blocks only; secondary only the incomplete ones. Disjoint."""
    comp, part = set(coverage["complete_uids"]), set(coverage["partial_uids"])
    if comp & part:
        raise AnalysisRefused("a uid is both complete and partial")
    primary = [r for r in records if r.uid in comp]
    secondary = [r for r in records if r.uid in part]
    if len(primary) + len(secondary) != len(records):
        raise AnalysisRefused("a persisted record belongs to no population")
    return primary, secondary


def coverage_table(records: list[ev.RunRecord]) -> dict:
    """arm -> repeat -> {persisted, valid, runner_error, invalid_output}."""
    out: dict = {}
    for r in records:
        c = out.setdefault(r.arm, {}).setdefault(str(r.repeat), Counter())
        c["persisted"] += 1
        c["valid"] += r.status == "VALID"
        c["runner_error"] += r.failure == "RUNNER_ERROR"
        c["invalid_output"] += r.status == "INVALID" and r.failure != "RUNNER_ERROR"
    return {a: {k: dict(v) for k, v in sorted(reps.items())} for a, reps in sorted(out.items())}


# ------------------------------------------------------------------------------------------- uncertainty
def cluster_bootstrap(per_uid: dict[str, list[float]], b: int = BOOT_B, seed: str = BOOT_SEED) -> dict:
    """Mean of all values, with a uid-cluster percentile bootstrap 95% interval (uids resampled with replacement)."""
    uids = sorted(u for u, xs in per_uid.items() if xs)
    vals = [x for u in uids for x in per_uid[u]]
    if not vals:
        return {"mean": None, "ci95": [None, None], "n_values": 0, "n_uids": 0}
    sums = [(sum(per_uid[u]), len(per_uid[u])) for u in uids]
    rng = random.Random(seed)
    means = []
    for _ in range(b):
        s = n = 0
        for _ in uids:
            ds, dn = sums[rng.randrange(len(uids))]
            s, n = s + ds, n + dn
        means.append(s / n)
    means.sort()
    return {"mean": sum(vals) / len(vals), "ci95": [means[int(0.025 * b)], means[int(0.975 * b) - 1]],
            "n_values": len(vals), "n_uids": len(uids), "method": f"uid-cluster percentile bootstrap, B={b}"}


# ------------------------------------------------------------------------------------------- metrics
def _by_unit(records):
    out: dict = {}
    for r in records:
        out.setdefault((r.uid, r.arm), {})[r.repeat] = r
    return out


def repeat_stability(records: list[ev.RunRecord]) -> dict:
    """Per arm and repeat pair: Jaccard of normalised claim sets (the frozen metric), identical raw output, equal
    claim count. Pairs involving a non-valid call are excluded and counted."""
    units = _by_unit(records)
    out: dict = {}
    for arm in sorted({r.arm for r in records}):
        res = {}
        for i, j in REPEAT_PAIRS:
            jac: dict[str, list[float]] = {}
            same_raw = same_n = pairs = excluded = both_empty = 0
            for (uid, a), reps in units.items():
                if a != arm or i not in reps or j not in reps:
                    continue
                x, y = reps[i], reps[j]
                if x.status != "VALID" or y.status != "VALID":
                    excluded += 1
                    continue
                pairs += 1
                same_raw += x.raw_sha256 == y.raw_sha256
                same_n += len(x.claims) == len(y.claims)
                v = ev.jaccard(ev.claim_set(x.claims), ev.claim_set(y.claims))
                if v is None:
                    both_empty += 1
                else:
                    jac.setdefault(uid, []).append(v)
            res[f"r{i}_vs_r{j}"] = {"valid_pairs": pairs, "excluded_pairs_non_valid": excluded,
                                    "both_empty": both_empty, "jaccard": cluster_bootstrap(jac),
                                    "identical_raw_output": ev.rate(same_raw, pairs),
                                    "equal_claim_count": ev.rate(same_n, pairs)}
        out[arm] = res
    return out


def identical_request_agreement(records: list[ev.RunRecord], pairs: dict[str, str]) -> dict:
    """P(u) and C(partner u) receive a byte-identical request (frozen placebo construction). Same repeat, both valid:
    how often is the raw output identical? A determinism check of the runtime, not a utility metric."""
    units = _by_unit(records)
    n = same = mismatch_req = 0
    for u, partner in sorted(pairs.items()):
        p, c = units.get((u, "P"), {}), units.get((partner, "C"), {})
        for rep in REPEATS:
            if rep in p and rep in c:
                if p[rep].request_sha256 != c[rep].request_sha256:
                    mismatch_req += 1
                    continue
                if p[rep].status == "VALID" and c[rep].status == "VALID":
                    n += 1
                    same += p[rep].raw_sha256 == c[rep].raw_sha256
    return {"request_sha256_mismatches": mismatch_req, "identical_raw_output": ev.rate(same, n)}


def placebo_analysis(records: list[ev.RunRecord], pairs: dict[str, str]) -> dict:
    """The frozen placebo_dependence metric plus its per-uid paired difference (within-C minus C-vs-P Jaccard)."""
    sets: dict = {}
    for r in records:
        if r.status == "VALID":
            sets.setdefault((r.uid, r.arm), []).append(ev.claim_set(r.claims))
    within: dict[str, list[float]] = {}
    cross: dict[str, list[float]] = {}
    diff: dict[str, list[float]] = {}
    for (uid, arm), cs in sets.items():
        if arm != "C" or (uid, "P") not in sets:
            continue
        w = [v for i in range(len(cs)) for j in range(i + 1, len(cs))
             if (v := ev.jaccard(cs[i], cs[j])) is not None]
        x = [v for a in cs for b in sets[(uid, "P")] if (v := ev.jaccard(a, b)) is not None]
        if w:
            within[uid] = w
        if x:
            cross[uid] = x
        if w and x:
            diff[uid] = [sum(w) / len(w) - sum(x) / len(x)]
    return {"frozen_metric": ev.placebo_dependence(records),
            "c_within_repeat_jaccard": cluster_bootstrap(within),
            "c_vs_p_jaccard": cluster_bootstrap(cross),
            "paired_within_minus_cross": cluster_bootstrap(diff),
            "identical_request_agreement": identical_request_agreement(records, pairs)}


def claim_distribution(records: list[ev.RunRecord], input_objs: dict[tuple[str, str], object]) -> dict:
    """Per arm: valid rate, failure classes, claim counts (incl. at the 12-claim cap), claim types, uncertainty, and
    the frozen machine-check flags (pre-fills for the human grader, not grades)."""
    out = {}
    for arm in sorted({r.arm for r in records}):
        rs = [r for r in records if r.arm == arm]
        valid = [r for r in rs if r.status == "VALID"]
        claims = [(r, c) for r in valid for c in r.claims]
        per_uid_n: dict[str, list[float]] = {}
        for r in valid:
            per_uid_n.setdefault(r.uid, []).append(float(len(r.claims)))
        flags = Counter()
        unsupported: dict[str, list[float]] = {}
        for r, c in claims:
            m = ev.machine_check(c, input_objs[(r.uid, r.arm)])
            for f in FLAGS:
                flags[f] += bool(m[f])
            flags["suggested_UNSUPPORTED"] += m["suggested_class"] == "UNSUPPORTED"
            unsupported.setdefault(r.uid, []).append(float(m["suggested_class"] == "UNSUPPORTED"))
        out[arm] = {
            "calls": len(rs), "valid_output": ev.rate(len(valid), len(rs)),
            "failures": dict(Counter(r.failure for r in rs if r.failure)),
            "claims_total": len(claims),
            "claims_per_valid_call": cluster_bootstrap(per_uid_n),
            "claim_count_histogram": {str(k): v for k, v in sorted(Counter(len(r.claims) for r in valid).items())},
            "calls_at_claim_cap": ev.rate(sum(len(r.claims) == ev.MAX_CLAIMS for r in valid), len(valid)),
            "claim_type": dict(sorted(Counter(c["claim_type"] for _, c in claims).items())),
            "uncertainty": dict(sorted(Counter(c["uncertainty"] for _, c in claims).items())),
            "machine_flags": {k: ev.rate(flags[k], len(claims)) for k in (*FLAGS, "suggested_UNSUPPORTED")},
            "suggested_unsupported_share_uid_bootstrap": cluster_bootstrap(unsupported),
        }
    return out


def analyse(rows: list[dict], sequence: list[dict], input_objs: dict, pairs: dict[str, str]) -> dict:
    coverage = block_coverage(rows, sequence)
    records = [record_from_row(r) for r in rows]
    primary, secondary = split_populations(records, coverage)
    prim = {
        "uids": len(coverage["complete_uids"]), "calls": len(primary),
        "coverage": coverage_table(primary),
        "reproducibility_frozen_metric": ev.reproducibility(primary),
        "repeat_stability": repeat_stability(primary),
        "placebo": placebo_analysis(primary, pairs),
        "distribution": claim_distribution(primary, input_objs),
        "hallucination_frozen_metric": ev.hallucination_share([]),
        "utility_vs_control_D": {
            "status": "NOT_EVALUABLE",
            "reason": "the frozen design measures utility only through blind human grades (GRADE_CLASSES: "
                      "REDUNDANT vs DERIVED BUT USEFUL / NOVEL, hallucination = UNSUPPORTED + INCORRECT); no claim "
                      "has been graded. D is a control report, not a model arm, and no frozen automatic metric "
                      "compares model output with it."},
    }
    sec = {
        "uids": len(coverage["partial_uids"]), "calls": len(secondary),
        "blocks": coverage["partial_uids"],
        "coverage": coverage_table(secondary),
        "reproducibility_frozen_metric": ev.reproducibility(secondary),
        "repeat_stability": repeat_stability(secondary),
        "distribution": claim_distribution(secondary, input_objs),
        "placebo": "NOT_AVAILABLE: the incomplete block(s) have no P calls" if not any(
            r.arm == "P" for r in secondary) else placebo_analysis(secondary, pairs),
        "label": "INCOMPLETE - sensitivity/context only; never pooled with the primary population",
    }
    n_err = [r for r in rows if r["error_class"] is not None]
    return {
        "status": STATUS,
        "planned_calls": len(sequence), "persisted_calls": len(rows),
        "valid_calls": sum(r["valid"] is True for r in rows),
        "invalid_calls": sum(r["valid"] is not True for r in rows),
        "runner_errors": [{k: r[k] for k in ("call_index", "uid", "arm", "repeat", "error_class", "failure")}
                          for r in n_err],
        "call_index_range": [rows[0]["call_index"], rows[-1]["call_index"]] if rows else None,
        "coverage_all_persisted": coverage_table(records),
        "uid_blocks": {"design": coverage["uids_in_design"], "complete": len(coverage["complete_uids"]),
                       "partial": len(coverage["partial_uids"]), "unstarted": coverage["unstarted_uids"]},
        "primary": prim,
        "secondary": sec,
    }


# ------------------------------------------------------------------------------------------- report
def _ci(x: dict, pct: bool = False) -> str:
    if x.get("mean", x.get("rate")) is None:
        return "n/a"
    v = x.get("mean", x.get("rate"))
    lo, hi = x["ci95"]
    f = (lambda z: f"{100 * z:.1f}%") if pct else (lambda z: f"{z:.3f}")
    return f"{f(v)} [{f(lo)}, {f(hi)}]"


def report_md(run_id: str, a: dict, integrity: dict) -> str:
    p, s = a["primary"], a["secondary"]
    L = [f"# AI utility pilot `{run_id}`: partial analysis", "",
         f"**Status: `{a['status']}`.** Planned {a['planned_calls']} calls; persisted {a['persisted_calls']}; valid "
         f"{a['valid_calls']}; invalid {a['invalid_calls']}. The 1,440-call design was NOT completed; nothing was "
         f"rerun, imputed or regenerated.", "",
         "## Integrity", ""]
    L += [f"- {k}: `{v}`" for k, v in integrity.items()]
    L += ["", f"- Runner errors (excluded from valid results): {a['runner_errors']}",
          f"- UID blocks: {a['uid_blocks']}", "", "## Coverage (all persisted calls)", "",
          "| arm | r1 | r2 | r3 | total | valid |", "|---|---|---|---|---|---|"]
    for arm, reps in a["coverage_all_persisted"].items():
        tot = sum(v["persisted"] for v in reps.values())
        val = sum(v["valid"] for v in reps.values())
        L.append(f"| {arm} | " + " | ".join(str(reps.get(str(k), {}).get("persisted", 0)) for k in REPEATS)
                 + f" | {tot} | {val} |")
    L += ["", f"## PRIMARY: {p['uids']} complete uid blocks, {p['calls']} calls", "",
          "| arm | valid output | claims/valid call | at 12-claim cap | suggested UNSUPPORTED (claims) | "
          "refs resolve |", "|---|---|---|---|---|---|"]
    for arm, d in p["distribution"].items():
        L.append(f"| {arm} | {_ci(d['valid_output'], True)} | {_ci(d['claims_per_valid_call'])} | "
                 f"{_ci(d['calls_at_claim_cap'], True)} | {_ci(d['suggested_unsupported_share_uid_bootstrap'], True)}"
                 f" | {_ci(d['machine_flags']['evidence_refs_resolve'], True)} |")
    L += ["", "### Repeat stability (Jaccard of normalised claim sets; identical raw output)", "",
          "| arm | pair | valid pairs | mean Jaccard [95% CI] | identical raw [95% CI] |", "|---|---|---|---|---|"]
    for arm, prs in p["repeat_stability"].items():
        for k, d in prs.items():
            L.append(f"| {arm} | {k} | {d['valid_pairs']} | {_ci(d['jaccard'])} | "
                     f"{_ci(d['identical_raw_output'], True)} |")
    pc = p["placebo"]
    L += ["", "### Placebo (C vs P)", "",
          f"- Frozen metric: {pc['frozen_metric']}",
          f"- C within-repeat Jaccard {_ci(pc['c_within_repeat_jaccard'])}; C-vs-P Jaccard {_ci(pc['c_vs_p_jaccard'])}"
          f"; paired difference {_ci(pc['paired_within_minus_cross'])}",
          f"- P(u) vs C(partner) identical request: {pc['identical_request_agreement']}", "",
          f"### Utility vs control D: `{p['utility_vs_control_D']['status']}`", "",
          p["utility_vs_control_D"]["reason"], "",
          f"## SECONDARY (incomplete, not pooled): {s['uids']} uid block(s), {s['calls']} calls", "",
          f"- Blocks: {s['blocks']}", f"- Placebo: {s['placebo'] if isinstance(s['placebo'], str) else 'see json'}"]
    for arm, d in s["distribution"].items():
        L.append(f"- {arm}: valid {_ci(d['valid_output'], True)}, claims/valid call {_ci(d['claims_per_valid_call'])}")
    L += ["", "Intervals: Wilson 95% for rates (frozen `ev.rate`; claims are clustered within calls, so claim-level "
          "Wilson intervals are too narrow), uid-cluster percentile bootstrap for means (supplementary, seed "
          f"`{BOOT_SEED}`).", ""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    ap = argparse.ArgumentParser(description="read-only analysis of an early-stopped ai-utility-pilot-v1 run")
    ap.add_argument("--frozen-run", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", default=None, help="output directory (must not exist)")
    args = ap.parse_args()
    out_root = aup.OUT_ROOT
    frozen = out_root / args.frozen_run
    out = Path(args.out) if args.out else out_root / f"{args.run_id}.partial_analysis"
    if out.exists():
        sys.exit(f"REFUSED: {out} already exists (write-once)")
    run_dir = out_root / args.run_id
    log = run_dir / "call_log.jsonl"
    sha_before = aupf._sha_file(log)

    checks, seq = aupf.static_checks(frozen)
    if not aupf.static_ok(checks):
        sys.exit("REFUSED: frozen configuration checks failed")
    try:
        st = aupf.prepare_resume(out_root, args.run_id, args.frozen_run, checks, seq)
    except aupf.ResumeRefused as e:
        sys.exit(f"REFUSED: {e}")
    if st["log_sha256"] != sha_before:
        sys.exit("REFUSED: call_log.jsonl changed during validation")

    inputs = [json.loads(line) for line in (frozen / "inputs.jsonl").read_text(encoding="utf-8").splitlines()]
    input_objs = {(i["uid"], i["arm"]): json.loads(i["input"]) for i in inputs}
    pairs = json.loads((frozen / "placebo_pairs.json").read_text(encoding="utf-8"))["pairs"]
    result = analyse(st["rows"], seq, input_objs, pairs)
    integrity = {
        "call_log_sha256": sha_before, "call_log_bytes": st["log_bytes"],
        "strict_log_validation": "passed (contiguous 0..N-1, canonical sequence, digest, raw hash, re-validation)",
        "frozen_config": "passed (protected files, instruction, schema, inputs, D controls, sample, arms, order)",
        "frozen_file_sha256": checks["frozen_file_sha256"],
    }
    result["integrity"] = integrity

    # Blind grading template for the PRIMARY population only (existing code; arm hidden, key separate).
    complete = set(block_coverage(st["rows"], seq)["complete_uids"])
    prim_rows = [r for r in st["rows"] if r["uid"] in complete]
    recs = [record_from_row(r) for r in prim_rows]
    mchecks = [{"uid": r.uid, "arm": r.arm, "repeat": r.repeat, "claim_index": i,
                **ev.machine_check(c, input_objs[(r.uid, r.arm)])} for r in recs for i, c in enumerate(r.claims)]
    grows, gkey = aup.grading_rows(args.run_id, recs, mchecks)

    if aupf._sha_file(log) != sha_before:
        sys.exit("REFUSED: call_log.jsonl changed during the analysis; nothing written")
    out.mkdir(parents=True, exist_ok=False)
    _write(out / "run_status.json", aup._json_text({
        "run_id": args.run_id, "frozen_run": args.frozen_run, "status": STATUS,
        "planned_calls": result["planned_calls"], "persisted_calls": result["persisted_calls"],
        "valid_calls": result["valid_calls"], "invalid_calls": result["invalid_calls"],
        "call_log_sha256": sha_before, "inference_rerun": False, "imputed_calls": 0}))
    _write(out / "analysis.json", aup._json_text(result))
    _write(out / "report.md", report_md(args.run_id, result, {k: v for k, v in integrity.items()
                                                              if k != "frozen_file_sha256"}))
    with (out / "grading_template_primary.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=aup.GRADING_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(grows)
    _write(out / "grading_key_primary_DO_NOT_OPEN_BEFORE_GRADING.jsonl", aup._jsonl_text(gkey))
    print(f"out={out}")
    print(f"status={STATUS} persisted={result['persisted_calls']} valid={result['valid_calls']} "
          f"primary_uids={result['primary']['uids']} secondary_uids={result['secondary']['uids']} "
          f"graded_claims_to_review={len(grows)}")


if __name__ == "__main__":
    main()
