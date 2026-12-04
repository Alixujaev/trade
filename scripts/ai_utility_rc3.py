"""scripts/ai_utility_rc3.py: RC3 confirmation experiment -- DESIGN ONLY (pre-registration, nothing is run).

RC3 (rca_summary.json): on 60-bar price windows the model cites array index -t for "t = k", so its cited evidence
contradicts its own claims. RC3 question: given the SAME frozen C input, model, digest and options, and an instruction
that differs from the frozen one ONLY by an explicit t -> array index mapping (index = t + 59), does the model address
numeric evidence correctly?

This module provides, and only provides:
  - the RC3 instruction: the frozen instruction with one addressing block inserted (pure insertion, verified);
  - the deterministic 12-signal selection (re-derived from the frozen blind-grading pilot selection, not re-picked);
  - the frozen baseline (the RCA numbers, re-computed and reconciled; plus the same 12 C responses under the RC3
    evaluator);
  - the pre-registered thresholds, validity conditions and interpretation rules;
  - the automated, claim-level evaluator that a later, separately approved run would apply.

It never calls a model, never starts or contacts Ollama, never opens a network connection and never writes into an
original artifact. There is deliberately NO run command: running RC3 needs owner approval and a separate change.

Usage:
    python scripts/ai_utility_rc3.py design   # writes rc3_confirmation_design/ (write-once; refuses if it exists)
    python scripts/ai_utility_rc3.py verify   # read-only: rebuilds every artifact in memory and compares bytes,
                                              # and checks the SHA-256 of every protected original artifact
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402

EXPERIMENT_ID = "ai-utility-rc3-confirmation-v1"
EVALUATOR_VERSION = "rc3-evaluator-1"
OUT_ROOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
RUN_ID = "ai-utility-pilot-v1_full_20261130T053448Z"
FROZEN_RUN = "ai-utility-pilot-v1_20261129T000000Z"
PILOT_DIR = "blind_grading_pilot"
DESIGN_DIR = "rc3_confirmation_design"
SCRIPT_REL = "scripts/ai_utility_rc3.py"

N_BARS = 60
T_MIN, T_MAX = -(N_BARS - 1), 0
INDEX_OFFSET = N_BARS - 1                 # index = t + 59
SERIES = ("instrument", "benchmark")
VALUE_KEYS = ("o", "h", "l", "c", "v")
BAR_KEYS = ("c", "h", "l", "o", "t", "v")
TOL = 1e-9                                # exact equality up to float representation; no rounding tolerance

# ------------------------------------------------------------------------------------------- the ONLY change
INSERT_ANCHOR = "No bar after t = 0 is included.\n\n"
ADDRESSING_BLOCK = """Bar addressing: when bars are present, "instrument" and "benchmark" are each an array of 60 bars in
time order. Each bar has the keys o, h, l, c, v and t. The value of t is a time coordinate, not an array index. The
array index of the bar with time coordinate t is index = t + 59:
t = -59 is index 0, t = -58 is index 1, ..., t = -1 is index 58, and t = 0 is index 59.
The bar at t = 0 is the LAST element of each array, not the first. "/instrument/59/c" is the c of the t = 0 bar;
"/instrument/0/c" is the c of the t = -59 bar; the c of the t = -10 bar is "/instrument/49/c" (-10 + 59 = 49). The
same mapping applies to "/benchmark/...". When a claim states a value of a bar, name that bar by its t and cite the
pointer of that same bar and key: "/instrument/<t + 59>/<key>" or "/benchmark/<t + 59>/<key>"."""


def rc3_instruction(original: str = ev.INSTRUCTION) -> str:
    """The frozen instruction with ADDRESSING_BLOCK inserted as its own paragraph after INSERT_ANCHOR. Nothing else."""
    if original.count(INSERT_ANCHOR) != 1:
        raise ValueError("insertion anchor must occur exactly once in the frozen instruction")
    return original.replace(INSERT_ANCHOR, INSERT_ANCHOR + ADDRESSING_BLOCK + "\n\n")


def compose_rc3_request(input_text: str) -> str:
    """Same composition as ev.compose_request, with the RC3 instruction."""
    return f"{rc3_instruction()}\n\nINPUT:\n{input_text}"


# ------------------------------------------------------------------------------------------- addressing
def t_to_index(t: int) -> int | None:
    """index = t + 59 for t in [-59, 0]; None when out of range (or not an integer)."""
    if isinstance(t, bool) or not isinstance(t, int) or not (T_MIN <= t <= T_MAX):
        return None
    return t + INDEX_OFFSET


def index_to_t(i: int) -> int | None:
    if isinstance(i, bool) or not isinstance(i, int) or not (0 <= i < N_BARS):
        return None
    return i - INDEX_OFFSET


@dataclass(frozen=True)
class Pointer:
    raw: str
    series: str | None
    index: int | None
    key: str | None
    status: str          # OK | NOT_BAR (not /<series>/<integer>[/<key>]) | NO_KEY | UNKNOWN_KEY | INDEX_OUT_OF_RANGE


_PTR_RE = re.compile(r"^/(instrument|benchmark)/(-?\d+)(?:/([^/]+))?$")


def parse_pointer(p: str, doc: dict | None = None) -> Pointer:
    """Classify an evidence pointer. Resolution uses the frozen RFC 6901 rules (ev.resolve_pointer) when a doc is
    given, so '/instrument/07/c' (leading zero), a negative index ('/instrument/-1/c', t used as an index) and
    index >= 60 are INDEX_OUT_OF_RANGE, as they do not resolve. The parsed index is kept for diagnostics."""
    m = _PTR_RE.match(p)
    if not m:
        return Pointer(p, None, None, None, "NOT_BAR")
    series, idx_s, key = m.group(1), m.group(2), m.group(3)
    idx = int(idx_s)
    leading_zero = idx_s != "0" and idx_s.startswith("0")
    in_range = 0 <= idx < N_BARS and not leading_zero
    if doc is not None:
        in_range = in_range and ev.resolve_pointer(doc, f"/{series}/{idx_s}")
    if not in_range:
        return Pointer(p, series, idx, key, "INDEX_OUT_OF_RANGE")
    if key is None:
        return Pointer(p, series, idx, None, "NO_KEY")
    if key not in BAR_KEYS:
        return Pointer(p, series, idx, key, "UNKNOWN_KEY")
    return Pointer(p, series, idx, key, "OK")


# ------------------------------------------------------------------------------------------- claim parsing
# Same vocabulary as the RCA (scripts/ai_utility_rca.py FIELD_WORD / NUM_RE); the test suite asserts equality.
FIELD_WORD = {"close": "c", "closing": "c", "closed": "c", "open": "o", "opening": "o", "high": "h", "highest": "h",
              "low": "l", "lowest": "l", "volume": "v"}
NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w])")
T_RE = re.compile(r"(?<![A-Za-z0-9_])t\s*=\s*(-?\d+(?:\.\d+)?)(?!\w|\.\d)")
COMPARATIVE_RE = re.compile(r"\b(than|compared|versus|vs)\b", re.I)
PARSE_FAILURES = ("NO_T", "MULTI_T", "NON_INTEGER_T", "COMPARATIVE", "NO_FIELD", "MULTI_FIELD", "MULTI_SERIES",
                  "MULTI_NUMBER")


@dataclass(frozen=True)
class ParsedClaim:
    kind: str                     # NON_NUMERIC | PARSE_FAILURE | PARSED
    reason: str | None = None     # parse failure class
    t: int | None = None
    series: str | None = None
    field: str | None = None
    value: float | None = None


def parse_claim(text: str) -> ParsedClaim:
    """Rules, in order (pre-registered):
    1. Normalise U+2212 (minus sign) to '-'.
    2. t-expressions are 't = <number>'. Remove them; the numbers left are the claim's numeric values.
    3. No numeric value left -> NON_NUMERIC (not a numeric claim; excluded from every metric).
    4. A numeric claim is PARSED only if it has exactly one distinct t (integer), is not a comparison (than /
       compared / versus / vs: a single value cannot be attributed to a bar), has exactly one distinct field word,
       at most one series word, and exactly one distinct numeric value; otherwise PARSE_FAILURE with the first
       failing rule as the reason (order of PARSE_FAILURES). Series: 'benchmark' if named, else 'instrument' (the
       RCA default).
    Out-of-range t is NOT a parse failure: it is parsed and then judged invalid (evaluate_claim)."""
    s = text.replace("−", "-")
    ts = T_RE.findall(s)
    nums = {float(x) for x in NUM_RE.findall(T_RE.sub(" ", s))}
    if not nums:
        return ParsedClaim("NON_NUMERIC")
    words = re.findall(r"[a-z]+", s.lower())
    fields = {FIELD_WORD[w] for w in words if w in FIELD_WORD}
    has_b, has_i = "benchmark" in words, "instrument" in words
    distinct_t = sorted({float(x) for x in ts})
    if not distinct_t:
        return ParsedClaim("PARSE_FAILURE", "NO_T")
    if len(distinct_t) > 1:
        return ParsedClaim("PARSE_FAILURE", "MULTI_T")
    if distinct_t[0] != int(distinct_t[0]) or any("." in x for x in ts):
        return ParsedClaim("PARSE_FAILURE", "NON_INTEGER_T")
    if COMPARATIVE_RE.search(s):
        return ParsedClaim("PARSE_FAILURE", "COMPARATIVE")
    if not fields:
        return ParsedClaim("PARSE_FAILURE", "NO_FIELD")
    if len(fields) > 1:
        return ParsedClaim("PARSE_FAILURE", "MULTI_FIELD")
    if has_b and has_i:
        return ParsedClaim("PARSE_FAILURE", "MULTI_SERIES")
    if len(nums) > 1:
        return ParsedClaim("PARSE_FAILURE", "MULTI_NUMBER")
    return ParsedClaim("PARSED", None, int(distinct_t[0]), "benchmark" if has_b else "instrument",
                       next(iter(fields)), next(iter(nums)))


def _eq(a, b) -> bool:
    return isinstance(a, (int, float)) and not isinstance(a, bool) and isinstance(b, (int, float)) \
        and not isinstance(b, bool) and abs(float(a) - float(b)) <= TOL


def primary_pointer(refs: list[str], series: str, field: str, doc: dict) -> Pointer | None:
    """The claim's primary bar pointer (pre-registered): among refs naming the claimed series, the first whose key
    equals the claimed field; else the first with a value key (o/h/l/c/v); else the first. None if no ref names the
    claimed series."""
    ps = [parse_pointer(r, doc) for r in refs]
    same = [p for p in ps if p.series == series]
    for cond in (lambda p: p.key == field, lambda p: p.key in VALUE_KEYS, lambda p: True):
        for p in same:
            if cond(p):
                return p
    return None


def offset_class(t: int, idx: int | None) -> str:
    """Diagnostic only: how the pointer index relates to t."""
    if idx is None:
        return "NO_INDEX"
    if idx == t + INDEX_OFFSET:
        return "T_PLUS_59"
    if idx == -t:
        return "MINUS_T"
    if idx == t:
        return "T_AS_INDEX"
    if abs(idx - (t + INDEX_OFFSET)) == 1:
        return "OFF_BY_ONE"
    return "OTHER"


def evaluate_claim(claim: dict, doc: dict) -> dict:
    """Per-claim result. Checks A (t-value), B (pointer value), C (cross-consistency), D (out of range / invalid
    pointer), E (parse failure). See rc3_evaluation_spec.md."""
    pc = parse_claim(claim["claim"])
    out = {"claim": claim["claim"], "evidence_refs": list(claim["evidence_refs"]), "kind": pc.kind,
           "parse_failure": pc.reason}
    if pc.kind != "PARSED":
        return out
    idx_t = t_to_index(pc.t)
    actual = doc[pc.series][idx_t][pc.field] if idx_t is not None else None
    p = primary_pointer(claim["evidence_refs"], pc.series, pc.field, doc)
    p_status = "NO_SERIES_POINTER" if p is None else p.status
    p_val = doc[p.series][p.index][p.key] if p is not None and p.status == "OK" else None
    out.update({
        "t": pc.t, "series": pc.series, "field": pc.field, "value": pc.value,
        "t_index": idx_t, "t_in_range": idx_t is not None, "value_at_t": actual,
        "pointer": None if p is None else p.raw, "pointer_status": p_status,
        "pointer_index": None if p is None else p.index, "pointer_key": None if p is None else p.key,
        "value_at_pointer": p_val,
        "t_value_correct": idx_t is not None and _eq(pc.value, actual),
        "pointer_value_correct": p_status == "OK" and p.key in VALUE_KEYS and _eq(pc.value, p_val),
        "t_pointer_consistent": idx_t is not None and p_status == "OK" and p.index == idx_t and p.key == pc.field,
        "invalid_pointer": idx_t is None or p_status != "OK",
        "offset_class": offset_class(pc.t, None if p is None else p.index),
    })
    return out


def evaluate_response(raw: str | None, doc: dict) -> dict:
    """Schema-validate with the frozen validator (never repaired), then evaluate every claim."""
    v = ev.validate_output(raw)
    if not v.ok:
        return {"schema_valid": False, "failure": v.failure, "claims": []}
    return {"schema_valid": True, "failure": None, "claims": [evaluate_claim(c, doc) for c in v.claims]}


def wilson(k: int, n: int) -> list:
    lo, hi = ev.wilson(k, n)
    return [None if lo is None else round(lo, 4), None if hi is None else round(hi, 4)]


def _rate(k: int, n: int) -> dict:
    return {"correct": k, "total": n, "rate": None if n == 0 else round(k / n, 4), "wilson95": wilson(k, n)}


def metrics(claim_results: list[dict], responses: int = 0, schema_invalid: int = 0) -> dict:
    """Required metrics over evaluated claims; rate denominators are stated next to every rate."""
    numeric = [c for c in claim_results if c["kind"] != "NON_NUMERIC"]
    parsed = [c for c in numeric if c["kind"] == "PARSED"]
    pf = [c for c in numeric if c["kind"] == "PARSE_FAILURE"]
    n = len(parsed)
    return {
        "responses": responses, "schema_invalid_responses": schema_invalid,
        "total_claims": len(claim_results), "non_numeric_claims": len(claim_results) - len(numeric),
        "total_numeric_claims": len(numeric), "parsed_numeric_claims": n,
        "t_value_accuracy": _rate(sum(c["t_value_correct"] for c in parsed), n),
        "pointer_value_accuracy": _rate(sum(c["pointer_value_correct"] for c in parsed), n),
        "t_pointer_consistency": _rate(sum(c["t_pointer_consistent"] for c in parsed), n),
        "invalid_pointer_rate": _rate(sum(c["invalid_pointer"] for c in parsed), n),
        "parse_failure_rate": _rate(len(pf), len(numeric)),
        "parse_failure_reasons": dict(sorted(Counter(c["parse_failure"] for c in pf).items())),
        "pointer_status": dict(sorted(Counter(c["pointer_status"] for c in parsed).items())),
        "offset_class": dict(sorted(Counter(c["offset_class"] for c in parsed).items())),
        "t_out_of_range": sum(not c["t_in_range"] for c in parsed),
    }


# ------------------------------------------------------------------------------------------- pre-registration
THRESHOLDS = {
    "primary": {"metric": "t_value_accuracy", "op": ">=", "value": 0.90},
    "secondary": {"metric": "pointer_value_accuracy", "op": ">=", "value": 0.90},
    "consistency": {"metric": "t_pointer_consistency", "op": ">=", "value": 0.90},
    "safety": {"metric": "invalid_pointer_rate", "op": "<=", "value": 0.05},
}
VALIDITY = {
    "frozen_identity": "model qwen3:8b with the frozen digest, the frozen options, think=false, the frozen output "
                       "JSON schema, exactly 12 calls (one per selected signal), no retry/repair/re-prompt; "
                       "otherwise the run is VOID (not evaluated)",
    "min_parsed_numeric_claims": 24,
    "min_parsed_numeric_claims_rule": "if fewer than 24 parsed numeric claims (2 per signal on average) exist across "
                                      "the 12 responses, every criterion is INCONCLUSIVE (rates on so few claims are "
                                      "not evidence either way)",
    "schema_invalid_responses": "reported; contribute no claims; never repaired or re-run",
    "status": "PROPOSED by the design; needs owner approval together with the thresholds",
}
INTERPRETATION = [
    {"if": "all four criteria PASS",
     "conclusion": "Evidence addressing failure mode corrected (RC3) on these 12 signals. NOT a statement that AI "
                   "utility is proven. Next: design RC1/RC5 confirmation."},
    {"if": "consistency PASS and safety PASS, but primary or secondary FAIL",
     "conclusion": "Addressing corrected; values are still misread (RC4 pattern). Report the failure pattern only."},
    {"if": "consistency FAIL or safety FAIL",
     "conclusion": "Explicit mapping did not correct addressing. Report the pattern (offset_class, pointer_status, "
                   "parse failures, per signal)."},
    {"if": "any FAIL",
     "conclusion": "Do NOT change the model, do NOT run a new prompt experiment, do NOT create a new strategy, do NOT "
                   "cancel the AI branch; report the failure pattern first."},
]


def verdict(m: dict, *, ran: bool) -> dict:
    """PASS/FAIL per criterion; NOT RUN before the run; INCONCLUSIVE under the validity floor."""
    out = {}
    for name, th in THRESHOLDS.items():
        r = m[th["metric"]]["rate"] if m else None
        if not ran:
            out[name] = "NOT RUN"
        elif r is None or m["parsed_numeric_claims"] < VALIDITY["min_parsed_numeric_claims"]:
            out[name] = "INCONCLUSIVE"
        else:
            out[name] = "PASS" if (r >= th["value"] if th["op"] == ">=" else r <= th["value"]) else "FAIL"
    return out


def statistics_note(n: int = 120) -> dict:
    """What the 90 % bar means at the expected size (baseline had ~120 parsed claims)."""
    k = math.ceil(0.9 * n)
    return {
        "expected_parsed_claims": n,
        "pass_requires_at_least": f"{k}/{n} correct",
        "wilson95_at_exact_threshold": wilson(k, n),
        "clustering": "claims are clustered in 12 responses; a mapping error is usually systematic within a response, "
                      "so the effective sample is closer to 12 than to n. At 90 % essentially 11 of 12 responses "
                      "must address correctly.",
        "rc4_confound": "the primary metric (value at t) also fails when the model misreads a value it addresses "
                        "correctly (RC4). Consistency separates the two: consistency PASS + primary FAIL points to RC4, "
                        "not RC3.",
        "decision_rule": "point estimates vs fixed thresholds (as specified); Wilson intervals are reported, not "
                         "gated. Requiring the lower bound >= 0.90 would need ~97 % observed on ~120 claims; that "
                         "would be a different, stricter test and is NOT adopted.",
    }


# ------------------------------------------------------------------------------------------- sources (read-only)
def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha_file(p: Path) -> str:
    return _sha_bytes(p.read_bytes())


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def protected_paths(out_root: Path = OUT_ROOT) -> list[Path]:
    """Every original artifact this design must not change: the frozen run, the full run and its pilot/RCA files,
    and the run's preflight/progress/log siblings."""
    run_dir, frozen = out_root / RUN_ID, out_root / FROZEN_RUN
    ps = [p for d in (frozen, run_dir, run_dir / PILOT_DIR) if d.is_dir() for p in sorted(d.iterdir()) if p.is_file()]
    ps += sorted(p for p in out_root.glob(RUN_ID + ".*") if p.is_file() and not p.name.endswith(".lock"))
    return ps


def protected_hashes(out_root: Path = OUT_ROOT) -> dict[str, str]:
    return {p.relative_to(out_root).as_posix(): _sha_file(p) for p in protected_paths(out_root)}


def load_sources(out_root: Path = OUT_ROOT) -> dict:
    """Strictly validated sources, via the existing audit loader (contiguity, digest, raw hash, re-validation)."""
    ga = _load("auga_rc3", "scripts/ai_utility_grading_audit.py")
    gp = ga.gp
    run_dir, frozen = out_root / RUN_ID, out_root / FROZEN_RUN
    rows, seq, input_objs, controls, manifest = ga.load_sources(frozen, run_dir)
    inputs = [json.loads(x) for x in (frozen / "inputs.jsonl").read_text(encoding="utf-8").splitlines()]
    pilot = run_dir / PILOT_DIR
    return {
        "gp": gp, "rows": rows, "seq": seq, "input_objs": input_objs, "manifest": manifest,
        "input_text": {(d["uid"], d["arm"]): d["input"] for d in inputs},
        "input_sha": {(d["uid"], d["arm"]): d["input_sha256"] for d in inputs},
        "selection": json.loads((pilot / "selection.json").read_text(encoding="utf-8")),
        "selection_sha256": _sha_file(pilot / "selection.json"),
        "mapping": json.loads((pilot / "unblinded_mapping.json").read_text(encoding="utf-8"))["records"],
        "rca_summary": json.loads((pilot / "rca_summary.json").read_text(encoding="utf-8")),
        "rca_report": (pilot / "rca_report.md").read_text(encoding="utf-8"),
        "preflight": json.loads((out_root / f"{RUN_ID}.preflight.json").read_text(encoding="utf-8")),
        "instruction_file": (frozen / "instruction.txt").read_text(encoding="utf-8"),
    }


def check_window(doc: dict) -> None:
    """C input invariants the mapping relies on: both series have 60 bars and bar i has t == i - 59."""
    for s in SERIES:
        bars = doc[s]
        if len(bars) != N_BARS:
            raise ValueError(f"{s}: {len(bars)} bars, expected {N_BARS}")
        for i, b in enumerate(bars):
            if b["t"] != index_to_t(i) or sorted(b) != list(BAR_KEYS):
                raise ValueError(f"{s}[{i}]: t={b['t']} keys={sorted(b)} violates index = t + 59")


def build_selection(src: dict) -> dict:
    """Re-derive the frozen 12-signal pilot selection (no model output is read: eligibility uses only call
    completeness/validity flags, ranking uses SHA-256 of a fixed seed and the uid) and attach the C inputs and the
    paired baseline C call per signal."""
    gp, rows = src["gp"], src["rows"]
    period_of = {s["uid"]: s["period"] for s in src["manifest"]}
    eligible, excluded = gp.eligible_uids(rows, src["seq"])
    chosen, alloc = gp.select_signals(eligible, period_of)
    frozen_sel = src["selection"]
    if sorted(chosen) != sorted(frozen_sel["selected_uids"]) or len(chosen) != 12:
        raise ValueError("re-derived selection differs from the frozen blind-grading selection")
    by_call = {(r["uid"], r["arm"], r["repeat"]): r for r in rows}
    mapping_c = {m["uid"]: m for m in src["mapping"] if m["arm"] == "C"}
    sigs = []
    for i, uid in enumerate(chosen, 1):
        rep = gp.repeat_for(uid)
        call = by_call[(uid, "C", rep)]
        m = mapping_c[uid]
        if (m["signal_id"], m["call_index"], m["raw_sha256"]) != (f"S{i:02d}", call["call_index"], call["raw_sha256"]):
            raise ValueError(f"{uid}: baseline C call disagrees with unblinded_mapping.json")
        text = src["input_text"][(uid, "C")]
        if _sha_bytes(text.encode("utf-8")) != src["input_sha"][(uid, "C")]:
            raise ValueError(f"{uid}: C input text does not match its frozen SHA-256")
        if call["input_sha256"] != src["input_sha"][(uid, "C")]:
            raise ValueError(f"{uid}: call log input hash differs from the frozen C input")
        check_window(src["input_objs"][(uid, "C")])
        sigs.append({"order": i, "signal_id": f"S{i:02d}", "uid": uid, "period": period_of[uid],
                     "c_input_sha256": call["input_sha256"],
                     "baseline_call_index": call["call_index"], "baseline_repeat": rep,
                     "baseline_raw_sha256": call["raw_sha256"],
                     "baseline_request_sha256": call["request_sha256"]})
    return {
        "experiment_id": EXPERIMENT_ID, "n_selected": 12, "arm": "C",
        "method": "REUSED: the frozen blind-grading pilot selection (selection.json) re-derived with the same code "
                  "(scripts/ai_utility_grading_pilot.py eligible_uids + select_signals): proportional largest-"
                  "remainder allocation over the frozen sample_manifest periods, then lowest SHA-256(selection_seed|"
                  "uid) per period; order = SHA-256 rank (S01..S12). No model output and no RCA result is read.",
        "criteria": {
            "population": frozen_sel["population"],
            "eligible": len(eligible), "excluded": excluded, "allocation": alloc,
            "selection_seed": gp.SELECTION_SEED,
            "baseline_repeat_rule": "SHA-256(repeat_seed|uid) mod 3 + 1 (the graded repeat); repeat_seed=" +
                                    gp.REPEAT_SEED,
            "eligibility_note": "eligibility reads only whether each of the uid's 12 calls exists and is schema-valid "
                                "(not their content); this is the frozen rule of the graded pilot",
        },
        "reproduced_frozen_selection": True,
        "source": {f"{RUN_ID}/{PILOT_DIR}/selection.json": src["selection_sha256"]},
        "signals": sigs,
        "rc3_call_order": [s["signal_id"] for s in sigs],
    }


# ------------------------------------------------------------------------------------------- baseline
def baseline(src: dict, sel: dict) -> dict:
    """(1) the RCA numbers re-computed with the RCA's own function, reconciled against rca_summary.json;
    (2) the same 12 C responses under the RC3 evaluator (the paired pre-change reference)."""
    rca = _load("aurca_rc3", "scripts/ai_utility_rca.py")
    rows = {r["call_index"]: r for r in src["rows"]}
    feats = {"C": Counter(), "P": Counter()}
    for m in src["mapping"]:
        if m["arm"] in feats:
            claims = list(ev.validate_output(rows[m["call_index"]]["raw"]).claims)
            feats[m["arm"]].update(rca.price_window_features(claims, src["input_objs"][(m["uid"], m["arm"])]))
    pw = src["rca_summary"]["price_window_features"]
    recomputed = {a: dict(sorted(feats[a].items())) for a in "CP"}
    if recomputed != pw:
        raise ValueError("RCA price-window features do not reproduce rca_summary.json")

    def ab(arms: str) -> dict:
        tc = sum(pw[a].get("t_claims", 0) for a in arms)
        tv = sum(pw[a].get("t_value_correct", 0) for a in arms)
        nu = sum(pw[a].get("numbers", 0) for a in arms)
        ne = sum(pw[a].get("number_equals_cited", 0) for a in arms)
        return {"metric_A_t_value": _rate(tv, tc), "metric_B_number_equals_cited_pointer": _rate(ne, nu)}

    stated = ab("CP")
    if (stated["metric_A_t_value"]["correct"], stated["metric_A_t_value"]["total"],
            stated["metric_B_number_equals_cited_pointer"]["correct"],
            stated["metric_B_number_equals_cited_pointer"]["total"]) != (93, 240, 21, 268):
        raise ValueError("RCA baseline differs from the stated 93/240 and 21/268")
    report_says_255 = "21/255" in src["rca_report"]

    per_sig, all_claims, invalid = [], [], 0
    for s in sel["signals"]:
        res = evaluate_response(rows[s["baseline_call_index"]]["raw"], src["input_objs"][(s["uid"], "C")])
        invalid += not res["schema_valid"]
        all_claims += res["claims"]
        mm = metrics(res["claims"], 1, int(not res["schema_valid"]))
        per_sig.append({"signal_id": s["signal_id"], "uid": s["uid"], **_compact(mm)})
    agg = metrics(all_claims, len(sel["signals"]), invalid)
    return {
        "rca_as_stated": {
            "scope": "C + P combined (24 responses: the 12 pilot signals x arms C and P), NOT C-only",
            **stated,
            "source_of_truth": f"{RUN_ID}/{PILOT_DIR}/rca_summary.json price_window_features (re-computed here with "
                               "scripts/ai_utility_rca.py price_window_features; identical)",
            "definitions": {
                "metric_A": "RCA t_value_correct / t_claims: claim has 't = k', a value after was/is/of/at and a "
                            "field word; value equals bar [59 + k] of the named series",
                "metric_B": "RCA number_equals_cited / numbers: every number in the claim text (except the t value "
                            "and '0') counted once; correct if equal to any value at any cited pointer",
            },
        },
        "rca_c_only": {"scope": "C arm only, same 12 signals and definitions", **ab("C")},
        "rca_p_only": {"scope": "P arm only (placebo), same definitions", **ab("P")},
        "discrepancies": [
            "The 93/240 and 21/268 figures are C+P combined. The brief describes them as C-arm figures; the C-only "
            f"values are {ab('C')['metric_A_t_value']['correct']}/{ab('C')['metric_A_t_value']['total']} and "
            f"{ab('C')['metric_B_number_equals_cited_pointer']['correct']}/"
            f"{ab('C')['metric_B_number_equals_cited_pointer']['total']}. The stated baseline is kept unchanged; the "
            "C-only split is added.",
            ("rca_report.md section 12 prints '21/255' while its own section 10, rca_summary.json and the "
             "re-computation give 21/268; source of truth: rca_summary.json (21/268)." if report_says_255 else
             "none in rca_report.md"),
            "RCA metric B is number-level and 'equal to any cited value'; the RC3 pointer_value_accuracy is "
            "claim-level and uses the claim's primary pointer. They are different units: compare RC3 to the RC3-"
            "evaluator baseline below, not to 21/268.",
        ],
        "rc3_evaluator_on_baseline_C": {
            "scope": "the 12 graded C responses (the paired pre-change responses), evaluated with the RC3 evaluator",
            "aggregate": _compact(agg),
            "per_signal": per_sig,
            "verdict_if_thresholds_applied": verdict(agg, ran=True),
            "note": "baseline reference only; this is NOT an RC3 result",
        },
    }


def _compact(m: dict) -> dict:
    return {k: m[k] for k in ("responses", "schema_invalid_responses", "total_claims", "non_numeric_claims",
                              "total_numeric_claims", "parsed_numeric_claims", "t_value_accuracy",
                              "pointer_value_accuracy", "t_pointer_consistency", "invalid_pointer_rate",
                              "parse_failure_rate", "parse_failure_reasons", "pointer_status", "offset_class",
                              "t_out_of_range")}


# ------------------------------------------------------------------------------------------- frozen config
def frozen_config(src: dict, sel: dict, base: dict) -> dict:
    pf = src["preflight"]
    if src["instruction_file"] != ev.INSTRUCTION:
        raise ValueError("frozen instruction.txt differs from ev.INSTRUCTION")
    inst = rc3_instruction()
    if inst.replace(ADDRESSING_BLOCK + "\n\n", "", 1) != ev.INSTRUCTION:
        raise ValueError("RC3 instruction is not a pure insertion")
    rows = {r["call_index"]: r for r in src["rows"]}
    calls = []
    for s in sel["signals"]:
        text = src["input_text"][(s["uid"], "C")]
        orig_req = ev.compose_request(text)
        if ev.sha256_text(orig_req) != s["baseline_request_sha256"]:
            raise ValueError(f"{s['uid']}: original request does not reproduce from the frozen instruction + input")
        req = compose_rc3_request(text)
        if req.replace(ADDRESSING_BLOCK + "\n\n", "", 1) != orig_req:
            raise ValueError(f"{s['uid']}: RC3 request differs from the original by more than the block")
        ptok = rows[s["baseline_call_index"]]["meta"]["prompt_eval_count"]
        calls.append({"signal_id": s["signal_id"], "uid": s["uid"], "c_input_sha256": s["c_input_sha256"],
                      "original_request_sha256": s["baseline_request_sha256"],
                      "rc3_request_sha256": ev.sha256_text(req),
                      "original_request_chars": len(orig_req), "rc3_request_chars": len(req),
                      "original_prompt_tokens": ptok,
                      "rc3_prompt_tokens_estimate": math.ceil(ptok * len(req) / len(orig_req))})
    opts = pf["checks"]["options"]
    budget = opts["num_ctx"] - opts["num_predict"]
    return {
        "experiment_id": EXPERIMENT_ID,
        "status": "DESIGN_FROZEN_NOT_RUN",
        "run_authorized": False,
        "run_requires": "owner review of rc3_confirmation_plan.md and explicit approval; a run script is a separate, "
                        "later change and does not exist",
        "question": "Same frozen C input, model, digest and options; only the t -> array index mapping made explicit. "
                    "Does the model address numeric evidence correctly?",
        "source_runs": {"frozen_run": FROZEN_RUN, "run_id": RUN_ID, "run_status": src["selection"]["run_status"]},
        "model": {k: pf["identity"][k] for k in ("model_id", "model_digest", "family", "parameter_size",
                                                   "quantization", "ollama_version")},
        "runtime": {"api": "/api/chat", "endpoint": "loopback only (127.0.0.1:11434)", "stream": False,
                    "think": False, "format": "json_schema",
                    "output_json_schema_sha256": pf["checks"]["schema_sha256"], "options": opts,
                    "source": f"{RUN_ID}.preflight.json (checks.options, checks.schema_sha256, identity) and "
                              "backtest/ai_utility_ollama.py OllamaRunner (unchanged)"},
        "calls": {"n": 12, "per_signal": 1, "order": sel["rc3_call_order"], "retries": 0, "repairs": 0,
                  "re_prompts": 0, "arms": ["C"],
                  "prompt_budget_tokens": budget,
                  "max_rc3_prompt_tokens_estimate": max(c["rc3_prompt_tokens_estimate"] for c in calls),
                  "fits_context": all(c["rc3_prompt_tokens_estimate"] < budget for c in calls),
                  "per_call": calls},
        "instruction": {
            "original_id": ev.INSTRUCTION_ID, "original_sha256": ev.INSTRUCTION_SHA256,
            "rc3_sha256": ev.sha256_text(inst),
            "change": "pure insertion of addressing_block as its own paragraph after insert_anchor; every other "
                      "character of the frozen instruction is unchanged (task, prediction ban, recommendation ban, "
                      "12-claim cap, schema, pointer example)",
            "insert_anchor": INSERT_ANCHOR, "addressing_block": ADDRESSING_BLOCK,
            "addressing_block_sha256": ev.sha256_text(ADDRESSING_BLOCK),
            "mapping": {"formula": "index = t + 59", "t_range": [T_MIN, T_MAX],
                        "examples": {str(t): t_to_index(t) for t in (-59, -58, -10, -1, 0)}},
        },
        "unchanged": ["model", "model digest", "options (temperature, seed, num_ctx, num_predict)", "think=false",
                      "output JSON schema", "C input bytes (OHLCV + SPY, rebasing, t values)", "signal selection",
                      "signal dates", "task text", "rules", "claim cap", "validator (ev.validate_output)"],
        "baseline": base,
        "thresholds": THRESHOLDS,
        "validity": VALIDITY,
        "interpretation": INTERPRETATION,
        "statistics": statistics_note(base["rc3_evaluator_on_baseline_C"]["aggregate"]["parsed_numeric_claims"]
                                      or 120),
        "acceptance_status": verdict({}, ran=False),
        "evaluator": {"version": EVALUATOR_VERSION, "path": SCRIPT_REL,
                      "functions": ["parse_claim", "parse_pointer", "primary_pointer", "evaluate_claim",
                                    "evaluate_response", "metrics", "verdict"],
                      "spec": "rc3_evaluation_spec.md", "tolerance": TOL},
        "protected_sha256": protected_hashes(),
    }


# ------------------------------------------------------------------------------------------- markdown
def _r(x: dict) -> str:
    return f"{x['correct']}/{x['total']} = {'n/a' if x['rate'] is None else f'{100 * x['rate']:.2f}%'}"


def plan_md(cfg: dict, sel: dict) -> str:
    b = cfg["baseline"]
    st, co, rb = b["rca_as_stated"], b["rca_c_only"], b["rc3_evaluator_on_baseline_C"]["aggregate"]
    L = ["# RC3 confirmation experiment: plan (DESIGN ONLY, NOT RUN)", "",
         f"Experiment `{EXPERIMENT_ID}`. Status: **{cfg['status']}**. `run_authorized: false`.", "",
         "## 1. Question", "",
         "RC3 (RCA): on 60-bar price windows the model cites array index −t for 't = k' (t = 0 cited as "
         "`/instrument/0/...`, which is t = −59), so its cited evidence contradicts its claims.", "",
         "> Given the same frozen C input and the same frozen model/settings, and an instruction that differs ONLY by "
         "an explicit `t → array index` mapping, does the model address numeric evidence correctly?", "",
         "Only RC3 is tested. RC1 (task/rubric), RC2 (A/B input), RC4 (value reading) and RC5 (rubric) are not.", "",
         "## 2. Why RC3 first", "",
         "- It is the measured, dominant failure on the only arm with market data (C): " +
         f"{co['metric_A_t_value']['correct']}/{co['metric_A_t_value']['total']} C t-claims name the right value "
         f"({st['metric_A_t_value']['correct']}/{st['metric_A_t_value']['total']} for C+P); under the RC3 evaluator "
         f"{rb['offset_class'].get('MINUS_T', 0)}/{rb['parsed_numeric_claims']} parsed C claims cite index −t.",
         "- It blocks every later test: while cited evidence contradicts claims, graders cannot see whether C carries "
         "more information than the placebo, and RC4/RC1 cannot be separated from it.",
         "- It is cheap and objective: 12 calls, automatic evaluation against the frozen input, no human grading.",
         "- The change is one inserted paragraph; nothing else in the task moves, so a change in the metrics can be "
         "attributed to the mapping.", "",
         "## 3. Frozen baseline", "",
         "| Scope | Metric A: value equals bar at t | Metric B: number equals cited pointer value |",
         "|---|---|---|",
         f"| RCA as stated (**C+P combined**) | {_r(st['metric_A_t_value'])} | "
         f"{_r(st['metric_B_number_equals_cited_pointer'])} |",
         f"| RCA, C only | {_r(co['metric_A_t_value'])} | {_r(co['metric_B_number_equals_cited_pointer'])} |", "",
         "Discrepancies (reported, not silently changed):", ""]
    L += [f"- {d}" for d in b["discrepancies"]]
    L += ["", "Paired reference: the same 12 graded C responses under the RC3 evaluator (rc3_evaluation_spec.md):", "",
          "| Metric | Baseline (12 C responses) |", "|---|---|",
          f"| total_numeric_claims | {rb['total_numeric_claims']} (parsed {rb['parsed_numeric_claims']}) |",
          f"| t_value_accuracy | {_r(rb['t_value_accuracy'])} |",
          f"| pointer_value_accuracy | {_r(rb['pointer_value_accuracy'])} |",
          f"| t_pointer_consistency | {_r(rb['t_pointer_consistency'])} |",
          f"| invalid_pointer_rate | {_r(rb['invalid_pointer_rate'])} |",
          f"| parse_failure_rate | {_r(rb['parse_failure_rate'])} |",
          f"| offset classes | {rb['offset_class']} |", "",
          "## 4. Sample (12 signals, deterministic)", "",
          sel["method"], "", "| Order | Signal | uid | period | baseline call | repeat |", "|---|---|---|---|---|---|"]
    L += [f"| {s['order']} | {s['signal_id']} | {s['uid']} | {s['period']} | {s['baseline_call_index']} | "
          f"{s['baseline_repeat']} |" for s in sel["signals"]]
    inst = cfg["instruction"]
    L += ["", "## 5. The only change", "",
          f"Frozen instruction `{inst['original_sha256'][:16]}…` → RC3 instruction `{inst['rc3_sha256'][:16]}…`: "
          "one paragraph inserted after `No bar after t = 0 is included.`; removing it restores the frozen bytes "
          "exactly (verified for the instruction and for all 12 requests).", "", "```text", ADDRESSING_BLOCK, "```", "",
          "Mapping: `index = t + 59` — t = −59 → 0, t = −58 → 1, …, t = −1 → 58, t = 0 → 59 (last element). "
          "`/instrument/59/...` is t = 0; `/instrument/0/...` is t = −59. Example: t = −10, close → "
          "`/instrument/49/c`.", "",
          "Input keys are `o h l c v t` (the frozen input's keys; there is no `close` key), so the conceptual "
          "`/instrument/49/close` is written `/instrument/49/c`.", "",
          "Unchanged: " + ", ".join(cfg["unchanged"]) + ".", "",
          "## 6. Run protocol (for the approved run; NOT executed)", "",
          f"- Model `{cfg['model']['model_id']}` digest `{cfg['model']['model_digest']}`; options "
          f"`{cfg['runtime']['options']}`; think=false; frozen output JSON schema "
          f"`{cfg['runtime']['output_json_schema_sha256'][:16]}…`.",
          f"- 12 calls, one per signal, order {', '.join(cfg['calls']['order'])}; no retry, repair or re-prompt.",
          f"- Prompt size: largest RC3 prompt ≈ {cfg['calls']['max_rc3_prompt_tokens_estimate']} tokens (estimate) "
          f"vs budget {cfg['calls']['prompt_budget_tokens']} (num_ctx − num_predict); the runner fails closed on "
          "overflow.",
          "- The request SHA-256 of every call is pre-registered in rc3_frozen_config.json (`calls.per_call`).",
          "- Evaluation: `scripts/ai_utility_rc3.py` evaluator, unchanged (its SHA-256 is checked by the tests).", "",
          "## 7. Pre-registered acceptance criteria", "",
          "| Criterion | Metric | Threshold | Status |", "|---|---|---|---|"]
    L += [f"| {k} | {v['metric']} | {v['op']} {v['value']:.2f} | {cfg['acceptance_status'][k]} |"
          for k, v in THRESHOLDS.items()]
    sn = cfg["statistics"]
    L += ["", f"Validity: {VALIDITY['frozen_identity']}. {VALIDITY['min_parsed_numeric_claims_rule']}. Schema-invalid "
          f"responses: {VALIDITY['schema_invalid_responses']}. ({VALIDITY['status']}.)", "",
          "Statistical limitations (thresholds are NOT changed because of them):", "",
          f"- At ~{sn['expected_parsed_claims']} parsed claims, PASS needs {sn['pass_requires_at_least']}; the Wilson "
          f"95% interval at exactly 90% is {sn['wilson95_at_exact_threshold']}.",
          f"- {sn['clustering']}", f"- {sn['rc4_confound']}", f"- {sn['decision_rule']}", "",
          "## 8. Interpretation (fixed before the run)", ""]
    L += [f"- **{x['if']}** → {x['conclusion']}" for x in INTERPRETATION]
    L += ["", "No outcome of RC3 is evidence that AI utility is proven. RC3 can at most show that the evidence-"
          "addressing failure mode is corrected.", "",
          "## 9. Limitations", "",
          "- Not run: no RC3 result exists.", "- 12-signal pilot, one call per signal; the full run is "
          "PARTIAL_EARLY_STOPPED (85/120).", "- No human grading; the evaluator measures addressing and value "
          "correctness only, not usefulness.", "- RC1/RC5 untested; model capability (RC4) not separated, beyond the "
          "consistency-vs-value split above.", "- Parsing is rule-based; claims it cannot parse are counted, never "
          "guessed.", "- Temperature 0 + fixed seed does not guarantee repeat identity (repeat instability was seen).",
          "", "## 10. Next step", "", "**RC3 design review → user approval → RC3 run.**", ""]
    return "\n".join(L)


def spec_md(cfg: dict) -> str:
    L = ["# RC3 evaluation specification", "",
         f"Evaluator `{EVALUATOR_VERSION}` = `{SCRIPT_REL}`. Automated; no human grading; no model call.", "",
         "## Unit and inputs", "",
         "- Input per response: the raw model output and the signal's frozen C input (`instrument`, `benchmark`: 60 "
         "bars each, bar i has `t = i − 59`, keys `o h l c v t`).",
         "- Schema: the frozen validator `ev.validate_output`; an invalid response is recorded with its failure "
         "class, contributes no claims and is never repaired.",
         "- Unit: one claim. Numbers are compared exactly (|a − b| ≤ 1e-9); no rounding tolerance.", "",
         "## Mapping", "", "`index = t + 59` for t ∈ [−59, 0]; otherwise out of range (`t_to_index` → None).", "",
         "## E. Parsing (claim text)", "",
         "1. Replace U+2212 with '-'. t-expressions: `t = <number>`. Remove them; remaining numbers are the claim's "
         "values (`NUM_RE`, same as the RCA).",
         "2. No value left → **NON_NUMERIC**: not a numeric claim, excluded from every metric (e.g. 'confirmed on "
         "t = 0').",
         "3. Otherwise a numeric claim. **PARSE_FAILURE**, first failing rule: `NO_T` (no t), `MULTI_T` (>1 distinct "
         "t), `NON_INTEGER_T`, `COMPARATIVE` (than/compared/versus/vs: the value cannot be attributed to one bar), "
         "`NO_FIELD` (no field word, e.g. 'price'), `MULTI_FIELD`, `MULTI_SERIES` (both 'instrument' and 'benchmark'), "
         "`MULTI_NUMBER` (>1 distinct value).",
         "4. Else **PARSED**: (series, t, field, value). Field words (RCA vocabulary): close/closing/closed→c, "
         "open/opening→o, high/highest→h, low/lowest→l, volume→v. Series: 'benchmark' if named, else 'instrument'.",
         "", "## Primary pointer", "",
         "Among `evidence_refs` naming the claimed series: the first whose key equals the claimed field; else the first "
         "with a value key (o/h/l/c/v); else the first. Pointer status: `OK`, `NO_SERIES_POINTER` (none names the "
         "series), `NO_KEY` (`/instrument/49`), `UNKNOWN_KEY`, `INDEX_OUT_OF_RANGE` (negative, ≥ 60, leading zero: "
         "does not resolve under the frozen RFC 6901 rules), `NOT_BAR` (not `/<series>/<integer>[/<key>]`).", "",
         "## Checks per PARSED claim", "",
         "| Check | Definition |", "|---|---|",
         "| A `t_value_correct` | t in range and value == input[series][t + 59][field] |",
         "| B `pointer_value_correct` | pointer OK, key ∈ o/h/l/c/v, value == value at the pointer |",
         "| C `t_pointer_consistent` | t in range, pointer OK, pointer index == t + 59, pointer key == field |",
         "| D `invalid_pointer` | t out of range (t + 59 ∉ [0, 59]) or pointer status ≠ OK |",
         "| diagnostic `offset_class` | pointer index vs t: T_PLUS_59, MINUS_T (the RCA error), T_AS_INDEX, OFF_BY_ONE, "
         "OTHER, NO_INDEX |", "",
         "## Metrics (per signal and aggregate; each shown as correct/total, rate, Wilson 95%)", "",
         "| Metric | Numerator | Denominator |", "|---|---|---|",
         "| t_value_accuracy | A true | parsed numeric claims |",
         "| pointer_value_accuracy | B true | parsed numeric claims |",
         "| t_pointer_consistency | C true | parsed numeric claims |",
         "| invalid_pointer_rate | D true | parsed numeric claims |",
         "| parse_failure_rate | PARSE_FAILURE | total_numeric_claims |",
         "| total_numeric_claims | PARSED + PARSE_FAILURE | — |", "",
         "Also reported: parse failure reasons, pointer status counts, offset classes, out-of-range t, schema-invalid "
         "responses.", "",
         "## Acceptance (pre-registered; frozen in rc3_frozen_config.json)", "",
         "| Criterion | Rule |", "|---|---|"]
    L += [f"| {k} | {v['metric']} {v['op']} {v['value']:.2f} |" for k, v in THRESHOLDS.items()]
    L += ["", f"Each criterion is PASS/FAIL on the point estimate; INCONCLUSIVE if fewer than "
          f"{VALIDITY['min_parsed_numeric_claims']} parsed numeric claims; NOT RUN before the run. A run that breaks "
          "frozen identity is VOID.", "",
          "## Relation to the RCA metrics", "",
          "The RCA's metric A uses the same field words and the same `bar[59 + k]` lookup but counts only claims with a "
          "value after was/is/of/at; its metric B is number-level ('equal to any cited value'). Both are re-computed "
          "and reconciled in rc3_frozen_config.json (`baseline`). RC3 results are compared with the RC3-evaluator "
          "baseline of the same 12 C responses, not with 21/268.", ""]
    return "\n".join(L)


def _json(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def build_design(out_root: Path = OUT_ROOT) -> dict[str, str]:
    """All design artifacts as {name: text}. Pure, read-only, deterministic."""
    src = load_sources(out_root)
    sel = build_selection(src)
    base = baseline(src, sel)
    cfg = frozen_config(src, sel, base)
    cfg["evaluator"]["sha256"] = _sha_file(ROOT / SCRIPT_REL)
    return {"rc3_frozen_config.json": _json(cfg), "rc3_selection.json": _json(sel),
            "rc3_instruction.txt": rc3_instruction(), "rc3_confirmation_plan.md": plan_md(cfg, sel),
            "rc3_evaluation_spec.md": spec_md(cfg)}


def design_dir(out_root: Path = OUT_ROOT) -> Path:
    return out_root / RUN_ID / PILOT_DIR / DESIGN_DIR


def main() -> None:
    ap = argparse.ArgumentParser(description="RC3 confirmation experiment: design only (no run command exists)")
    ap.add_argument("command", choices=("design", "verify"))
    args = ap.parse_args()
    out = design_dir()
    before = protected_hashes()
    files = build_design()
    if protected_hashes() != before:
        sys.exit("REFUSED: a protected artifact changed while building; nothing written")
    if args.command == "design":
        if out.exists():
            sys.exit(f"REFUSED: {out} already exists (write-once)")
        out.mkdir(parents=True)
        for n, text in files.items():
            (out / n).write_text(text, encoding="utf-8", newline="\n")
        print(f"out={out}")
    else:
        bad = [n for n, t in files.items() if not (out / n).is_file() or (out / n).read_text(encoding="utf-8") != t]
        cfg = json.loads((out / "rc3_frozen_config.json").read_text(encoding="utf-8"))
        drift = {k: v for k, v in cfg["protected_sha256"].items() if before.get(k) != v}
        print(f"artifacts_match={not bad} {bad}")
        print(f"protected_unchanged={not drift} ({len(cfg['protected_sha256'])} files) {sorted(drift)}")
        if bad or drift:
            sys.exit(1)
    if protected_hashes() != before:
        sys.exit("REFUSED: a protected artifact changed")


if __name__ == "__main__":
    main()
