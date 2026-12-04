"""scripts/ai_utility_rc3_amendment.py: RC3 methodology amendment 01 -- DESIGN ONLY (nothing is run).

Why: the frozen RC3 design (rc3_confirmation_design/, evaluator scripts/ai_utility_rc3.py) made t_value_accuracy
the primary metric. That metric fails both when the model addresses the wrong bar (RC3) and when it addresses the right
bar but misreads the number (RC4), so it cannot isolate RC3. Amendment 01 makes t_pointer_consistency (does the cited
pointer index equal t + 59, with the claimed field?) the primary metric, keeps invalid_pointer_rate as the safety gate,
and demotes the value metrics to report-only.

What changes: ONLY the decision layer (primary metric, gates, decision precedence, VOID rule).
What does not change: the instruction, the C inputs, the 12-signal selection, the model/digest/options, the claim
parser, pointer rules and every metric definition -- the frozen evaluator scripts/ai_utility_rc3.py is reused as is
and its SHA-256 must equal the one pinned in the original rc3_frozen_config.json.

The original five design files are never written; amendment files live in a versioned subdirectory
rc3_confirmation_design/amendment_01/ (write-once). No model, no Ollama, no network, no run command.

Usage:
    python scripts/ai_utility_rc3_amendment.py amend    # write amendment_01/ (refuses if it exists)
    python scripts/ai_utility_rc3_amendment.py verify   # read-only: rebuild in memory, compare bytes, check hashes
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aurc3_frozen", ROOT / "scripts" / "ai_utility_rc3.py")
rc3 = importlib.util.module_from_spec(_spec)
sys.modules["aurc3_frozen"] = rc3
_spec.loader.exec_module(rc3)

AMENDMENT_ID = "ai-utility-rc3-confirmation-v1/amendment-01"
AMENDMENT_DIR = "amendment_01"
SCRIPT_REL = "scripts/ai_utility_rc3_amendment.py"
ORIGINAL_FILES = ("rc3_frozen_config.json", "rc3_selection.json", "rc3_confirmation_plan.md",
                  "rc3_instruction.txt", "rc3_evaluation_spec.md")
OUTPUTS = ("rc3_amendment_01_config.json", "rc3_amendment_01.md")

# ------------------------------------------------------------------------------------------- amended decision layer
MIN_PARSED = 24
PRIMARY = {"metric": "t_pointer_consistency", "op": ">=", "value": 0.90}
SAFETY = {"metric": "invalid_pointer_rate", "op": "<=", "value": 0.05}
REPORT_ONLY = {"t_value_accuracy": "secondary", "pointer_value_accuracy": "secondary",
               "parse_failure_rate": "diagnostic"}
DECISION_ORDER = ("NOT RUN", "VOID", "INCONCLUSIVE", "FAIL", "PASS")
IDENTITY_FIELDS = ("model_id", "model_digest", "options", "think", "output_json_schema_sha256", "n_calls",
                   "call_order", "rc3_request_sha256", "retries", "repairs", "re_prompts")


def _passes(rate: float, rule: dict) -> bool:
    return rate >= rule["value"] if rule["op"] == ">=" else rate <= rule["value"]


def frozen_identity(cfg: dict) -> dict:
    """What a run must match, taken from the ORIGINAL frozen config (not restated by hand)."""
    return {"model_id": cfg["model"]["model_id"], "model_digest": cfg["model"]["model_digest"],
            "options": cfg["runtime"]["options"], "think": cfg["runtime"]["think"],
            "output_json_schema_sha256": cfg["runtime"]["output_json_schema_sha256"],
            "n_calls": cfg["calls"]["n"], "call_order": cfg["calls"]["order"],
            "rc3_request_sha256": [c["rc3_request_sha256"] for c in cfg["calls"]["per_call"]],
            "retries": 0, "repairs": 0, "re_prompts": 0}


def identity_drift(observed: dict | None, frozen: dict) -> list[str]:
    """Fields whose observed value differs from the frozen identity (missing counts as drift)."""
    observed = observed or {}
    return [k for k in IDENTITY_FIELDS if observed.get(k) != frozen[k]]


def decide(m: dict | None, *, ran: bool, observed_identity: dict | None = None,
           frozen: dict | None = None) -> dict:
    """Amendment 01 decision. Precedence: NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS.
    Only the primary and safety gates decide; report-only metrics never change the decision."""
    out = {"decision": None, "primary": "NOT RUN", "safety": "NOT RUN", "identity_drift": [],
           "parsed_numeric_claims": None if not m else m["parsed_numeric_claims"],
           "report_only": {} if not m else {k: m[k] for k in REPORT_ONLY}}
    if not ran:
        out["decision"] = "NOT RUN"
        return out
    drift = identity_drift(observed_identity, frozen) if frozen is not None else ["frozen identity not given"]
    if drift:
        out.update(decision="VOID", primary="VOID", safety="VOID", identity_drift=drift)
        return out
    if m is None or m["parsed_numeric_claims"] < MIN_PARSED:
        out.update(decision="INCONCLUSIVE", primary="INCONCLUSIVE", safety="INCONCLUSIVE")
        return out
    p = _passes(m[PRIMARY["metric"]]["rate"], PRIMARY)
    s = _passes(m[SAFETY["metric"]]["rate"], SAFETY)
    out.update(primary="PASS" if p else "FAIL", safety="PASS" if s else "FAIL",
               decision="PASS" if p and s else "FAIL")
    return out


def strict_consistency(m: dict) -> dict:
    """Report-only robustness view: parse failures counted as NOT consistent (denominator = all numeric claims)."""
    return rc3._rate(m["t_pointer_consistency"]["correct"], m["total_numeric_claims"])


# ------------------------------------------------------------------------------------------- build
def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _json(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def original_dir() -> Path:
    return rc3.design_dir()


def amendment_dir() -> Path:
    return original_dir() / AMENDMENT_DIR


def load_original() -> tuple[dict, dict[str, str]]:
    d = original_dir()
    missing = [n for n in ORIGINAL_FILES if not (d / n).is_file()]
    if missing:
        raise SystemExit(f"REFUSED: original RC3 design files missing {missing}")
    hashes = {n: _sha((d / n).read_bytes()) for n in ORIGINAL_FILES}
    cfg = json.loads((d / "rc3_frozen_config.json").read_text(encoding="utf-8"))
    if cfg["status"] != "DESIGN_FROZEN_NOT_RUN" or cfg["run_authorized"] is not False:
        raise SystemExit("REFUSED: original RC3 design is not in the frozen, not-run state")
    ev_sha = _sha((ROOT / rc3.SCRIPT_REL).read_bytes())
    if ev_sha != cfg["evaluator"]["sha256"]:
        raise SystemExit("REFUSED: frozen evaluator scripts/ai_utility_rc3.py changed since the design was frozen")
    return cfg, hashes


def amendment_config(cfg: dict, original_hashes: dict[str, str]) -> dict:
    base = cfg["baseline"]["rc3_evaluator_on_baseline_C"]["aggregate"]
    ident = frozen_identity(cfg)
    return {
        "amendment_id": AMENDMENT_ID, "status": "DESIGN_FROZEN_NOT_RUN", "run_authorized": False,
        "run_requires": "owner approval of the original design AND of this amendment, then a separate RC3 run "
                        "authorization; no run script exists",
        "amends": {"experiment_id": cfg["experiment_id"], "files_sha256": original_hashes,
                   "evaluator": {"path": rc3.SCRIPT_REL, "sha256": cfg["evaluator"]["sha256"],
                                 "version": cfg["evaluator"]["version"]}},
        "supersedes": {
            "rc3_frozen_config.json": ["thresholds", "validity", "interpretation", "acceptance_status"],
            "rc3_confirmation_plan.md": ["7. Pre-registered acceptance criteria", "8. Interpretation"],
            "rc3_evaluation_spec.md": ["Acceptance (pre-registered)"],
            "scripts/ai_utility_rc3.py": ["verdict() (decision only; every metric function stays in force)"],
        },
        "unchanged": ["instruction and addressing block", "C inputs", "12-signal selection and call order",
                      "model, digest, options, think, output schema", "claim parser and pointer rules",
                      "metric definitions and denominators", "baseline", "evaluator code"],
        "rationale": "t_value_accuracy mixes addressing (RC3) with value extraction (RC4): a correctly addressed "
                     "claim with a misread number fails it. t_pointer_consistency depends only on the stated t, the "
                     "stated field and the cited pointer, so it measures addressing independently of the number.",
        "metrics": {
            "primary": {**PRIMARY, "role": "decides",
                        "definition": "parsed claim with t in [-59, 0], primary pointer status OK, pointer index == "
                                      "t + 59 and pointer key == claimed field",
                        "numerator": "t_pointer_consistent", "denominator": "parsed numeric claims"},
            "safety": {**SAFETY, "role": "decides",
                       "definition": "parsed claim whose t is out of range (t + 59 not in [0, 59]) or whose primary "
                                     "pointer is not OK: NO_SERIES_POINTER (no pointer into the claimed series), "
                                     "NOT_BAR (not /<series>/<integer>[/<key>]), INDEX_OUT_OF_RANGE (negative, >= 60, "
                                     "leading zero; does not resolve), NO_KEY (/instrument/49), UNKNOWN_KEY (key not "
                                     "in o h l c v t)",
                       "numerator": "invalid_pointer", "denominator": "parsed numeric claims"},
            "t_value_accuracy": {"role": "report only (secondary)", "numerator": "value == input[series][t+59][field]",
                                 "denominator": "parsed numeric claims"},
            "pointer_value_accuracy": {"role": "report only (secondary)",
                                       "numerator": "value == value at the primary pointer (key in o h l c v)",
                                       "denominator": "parsed numeric claims"},
            "parse_failure_rate": {"role": "report only (diagnostic)", "numerator": "PARSE_FAILURE claims",
                                   "denominator": "total numeric claims (PARSED + PARSE_FAILURE)"},
            "strict_t_pointer_consistency": {"role": "report only (diagnostic)",
                                             "numerator": "t_pointer_consistent",
                                             "denominator": "total numeric claims (parse failures count as not "
                                                            "consistent)"},
            "parse_failures_never_success": "a PARSE_FAILURE claim is never in any numerator; it is outside the "
                                            "primary/safety denominators and is reported by parse_failure_rate and "
                                            "strict_t_pointer_consistency",
            "pointer_key_t_note": "a pointer to the t key (/instrument/49/t) is a valid path, so it is not invalid; "
                                  "its key differs from the claimed field, so it is not consistent",
        },
        "decision_rules": {
            "precedence": list(DECISION_ORDER),
            "NOT RUN": "no run has happened (current state)",
            "VOID": "any observed run identity field differs from the frozen identity below (not evaluated)",
            "INCONCLUSIVE": f"parsed numeric claims < {MIN_PARSED} across the 12 responses",
            "FAIL": f"primary < {PRIMARY['value']:.2f} or safety > {SAFETY['value']:.2f}",
            "PASS": f"primary >= {PRIMARY['value']:.2f} and safety <= {SAFETY['value']:.2f} and parsed numeric "
                    f"claims >= {MIN_PARSED} and identity matches",
            "report_only_never_decide": True,
            "schema_invalid_responses": "reported; contribute no claims; never repaired or re-run",
        },
        "min_parsed_numeric_claims": MIN_PARSED,
        "frozen_identity": ident,
        "interpretation": [
            {"if": "PASS", "conclusion": "Evidence addressing failure mode corrected (RC3) on these 12 signals. Not a "
                                         "statement that AI utility is proven."},
            {"if": "PASS and t_value_accuracy / pointer_value_accuracy low",
             "conclusion": "Addressing fixed; value extraction remains (RC4 pattern). Reported, not a FAIL."},
            {"if": "FAIL", "conclusion": "Report the failure pattern (offset_class, pointer_status, per signal). Do not "
                                         "change the model, run a new prompt experiment, create a strategy or cancel "
                                         "the AI branch."},
            {"if": "INCONCLUSIVE or VOID", "conclusion": "No RC3 conclusion; report why."},
        ],
        "baseline_under_amended_rules": {
            "scope": "the 12 graded C responses (pre-change), for reference only; NOT an RC3 result",
            "t_pointer_consistency": base["t_pointer_consistency"],
            "invalid_pointer_rate": base["invalid_pointer_rate"],
            "strict_t_pointer_consistency": strict_consistency(base),
            "report_only": {k: base[k] for k in REPORT_ONLY},
            "decision_if_applied": decide(base, ran=True, observed_identity=ident, frozen=ident)["decision"],
        },
        "statistics": {
            "pass_requires_at_113_parsed": "102/113 consistent",
            "wilson95_at_exact_threshold_n113": rc3.wilson(102, 113),
            "clustering": cfg["statistics"]["clustering"],
            "note": "threshold not changed for statistical reasons; Wilson intervals reported, not gated",
        },
        "acceptance_status": decide(None, ran=False),
        "amendment_script": {"path": SCRIPT_REL, "sha256": _sha((ROOT / SCRIPT_REL).read_bytes())},
        "protected_sha256": cfg["protected_sha256"],
    }


def amendment_md(a: dict) -> str:
    b = a["baseline_under_amended_rules"]

    def r(x):
        return f"{x['correct']}/{x['total']} = {'n/a' if x['rate'] is None else f'{100 * x['rate']:.2f}%'}"

    L = ["# RC3 methodology amendment 01 (DESIGN ONLY, NOT RUN)", "",
         f"`{a['amendment_id']}`. Status **{a['status']}**, `run_authorized: false`.", "",
         "## Why", "", a["rationale"], "",
         "## What changes (decision layer only)", "",
         "| Item | Original design | Amendment 01 |", "|---|---|---|",
         "| Primary metric | t_value_accuracy ≥ 0.90 | **t_pointer_consistency ≥ 0.90** |",
         "| pointer_value_accuracy | gate ≥ 0.90 | report only (secondary) |",
         "| t_value_accuracy | gate ≥ 0.90 (primary) | report only (secondary) |",
         "| t_pointer_consistency | gate ≥ 0.90 | **primary gate** ≥ 0.90 |",
         "| invalid_pointer_rate | gate ≤ 0.05 | **safety gate** ≤ 0.05 (unchanged) |",
         "| parse_failure_rate | reported | report only (diagnostic) |",
         "| strict consistency (parse failures = not consistent) | — | report only (diagnostic) |",
         f"| Min parsed claims | 24 → INCONCLUSIVE (proposed) | 24 → INCONCLUSIVE (frozen) |",
         "| Identity drift | VOID (described) | VOID, checked field by field against the original config |",
         "| Overall decision | per-criterion PASS/FAIL | one decision: NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS |",
         "", "Unchanged: " + "; ".join(a["unchanged"]) + ".", "",
         "Superseded sections: " + "; ".join(f"`{k}`: {', '.join(v)}" for k, v in a["supersedes"].items()) + ".", "",
         "## Metric definitions and denominators", "",
         "| Metric | Role | Numerator | Denominator |", "|---|---|---|---|"]
    for k, v in a["metrics"].items():
        if isinstance(v, dict):
            L.append(f"| {k} | {v['role']}{' ' + v['op'] + ' ' + format(v['value'], '.2f') if 'op' in v else ''} | "
                     f"{v['numerator']} | {v['denominator']} |")
    L += ["", f"- Primary: {a['metrics']['primary']['definition']}.", f"- Safety: {a['metrics']['safety']['definition']}.",
          f"- {a['metrics']['parse_failures_never_success']}.", f"- {a['metrics']['pointer_key_t_note']}.", "",
          "## Frozen decision rules", ""]
    L += [f"- **{k}**: {a['decision_rules'][k]}" for k in DECISION_ORDER]
    L += ["- Report-only metrics never change the decision.", "",
          "Frozen identity (VOID if any differs): " + ", ".join(f"`{k}`" for k in IDENTITY_FIELDS) +
          f"; model `{a['frozen_identity']['model_id']}` digest `{a['frozen_identity']['model_digest']}`, options "
          f"`{a['frozen_identity']['options']}`, think `{a['frozen_identity']['think']}`, 12 pre-registered request "
          "hashes, 0 retries/repairs/re-prompts.", "",
          "## Interpretation", ""]
    L += [f"- **{x['if']}** → {x['conclusion']}" for x in a["interpretation"]]
    L += ["", "## Baseline under the amended rules (reference only, not an RC3 result)", "",
          f"- t_pointer_consistency {r(b['t_pointer_consistency'])}; strict {r(b['strict_t_pointer_consistency'])}",
          f"- invalid_pointer_rate {r(b['invalid_pointer_rate'])}",
          f"- report only: t_value_accuracy {r(b['report_only']['t_value_accuracy'])}, pointer_value_accuracy "
          f"{r(b['report_only']['pointer_value_accuracy'])}, parse_failure_rate "
          f"{r(b['report_only']['parse_failure_rate'])}",
          f"- decision if applied: **{b['decision_if_applied']}**", "",
          "## Statistics", "",
          f"- PASS at ~113 parsed claims needs {a['statistics']['pass_requires_at_113_parsed']}; Wilson 95% at exactly "
          f"90%: {a['statistics']['wilson95_at_exact_threshold_n113']}.", f"- {a['statistics']['clustering']}",
          f"- {a['statistics']['note']}.", "",
          "## Limitations", "",
          "- Not run. 12 signals, one call each; no human grading; RC1/RC5 untested.",
          "- Consistency isolates addressing from value reading, but not from parsing: claims the parser cannot read "
          "are outside the primary denominator (see strict consistency and parse_failure_rate).",
          "- A PASS says nothing about usefulness.", "",
          "## Integrity", "",
          "Original design files (never written by this amendment):", ""]
    L += [f"- `{n}`: `{h}`" for n, h in a["amends"]["files_sha256"].items()]
    L += [f"- evaluator `{a['amends']['evaluator']['path']}`: `{a['amends']['evaluator']['sha256']}`", "",
          "## Next step", "", "**Owner review → approval of the design + amendment 01 → separate RC3 run "
          "authorization.**", ""]
    return "\n".join(L)


def build() -> dict[str, str]:
    cfg, hashes = load_original()
    a = amendment_config(cfg, hashes)
    return {"rc3_amendment_01_config.json": _json(a), "rc3_amendment_01.md": amendment_md(a)}


def main() -> None:
    ap = argparse.ArgumentParser(description="RC3 amendment 01: design only (no run command exists)")
    ap.add_argument("command", choices=("amend", "verify"))
    args = ap.parse_args()
    before_prot = rc3.protected_hashes()
    _, before_orig = load_original()
    files = build()
    out = amendment_dir()
    if args.command == "amend":
        if out.exists():
            sys.exit(f"REFUSED: {out} already exists (write-once)")
        out.mkdir(parents=True)
        for n, text in files.items():
            (out / n).write_text(text, encoding="utf-8", newline="\n")
        print(f"out={out}")
    else:
        bad = [n for n, t in files.items() if not (out / n).is_file() or (out / n).read_text(encoding="utf-8") != t]
        a = json.loads((out / OUTPUTS[0]).read_text(encoding="utf-8"))
        orig_ok = a["amends"]["files_sha256"] == before_orig
        drift = sorted(k for k, v in a["protected_sha256"].items() if before_prot.get(k) != v)
        print(f"amendment_match={not bad} {bad}")
        print(f"original_design_unchanged={orig_ok} ({len(before_orig)} files)")
        print(f"protected_unchanged={not drift} ({len(a['protected_sha256'])} files) {drift}")
        if bad or not orig_ok or drift:
            sys.exit(1)
    _, after_orig = load_original()
    if rc3.protected_hashes() != before_prot or after_orig != before_orig:
        sys.exit("REFUSED: an original artifact changed")


if __name__ == "__main__":
    main()
