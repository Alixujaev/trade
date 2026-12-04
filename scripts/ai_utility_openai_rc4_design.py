"""OpenAI RC4 atomic-claims design (`openai-rc4-atomic-claims-v1`) for `gpt-6.2-astra` — design only, no API calls.

Why: the verified OpenAI run `openai-run_20261204T184200Z` (12/12 valid, strict identity OK) was INCONCLUSIVE because
0 of 91 numeric claims parsed under the frozen RC3 parser (84 MULTI_T: the model wrote multi-bar comparison claims).
That result stays as it is. RC4 asks the same addressing question with an instruction that REQUIRES atomic claims
(one series, one t, one field, one value, one pointer) in a sentence form verified against the frozen parser.

Kept frozen and imported read-only, never edited: the RC3 parser/evaluator (scripts/ai_utility_rc3.py), the strict
output validator (backtest/ai_utility_eval.validate_output), amendment 01 decide() with its thresholds, the 12 RC3
signals and their INPUT bytes, the OpenAI model/settings/identity rules, and the $10 hard budget.

Offline and write-once; every build runs inside bm.no_network(). Never reads an API key. There is no run command.

    python scripts/ai_utility_openai_rc4_design.py build    # write the design dir once
    python scripts/ai_utility_openai_rc4_design.py verify   # rebuild in memory, compare bytes, check frozen hashes
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


od = _load("auod_rc4", "scripts/ai_utility_openai_benchmark_design.py")      # read-only reuse
bm, am, rc3 = od.bm, od.am, od.rc3
ev = rc3.ev

SCRIPT_REL = "scripts/ai_utility_openai_rc4_design.py"
DESIGN_ID = "openai-rc4-atomic-claims-v1"
DIR_NAME = "openai_rc4_atomic_claims_v1"
DESIGNED_ON = "2026-12-04"
OUTPUTS = ("rc4_instruction.txt", "rc4_output_schema.json", "rc4_fixtures.json", "rc4_frozen_config.json",
           "rc4_cost_estimate.json", "rc4_design.md", "rc4_runner_spec.md")
NON_DESIGN_DIRS = ("runs",)
PRIOR_RUN_ID = "openai-run_20261204T184200Z"           # calibration of token counts only (usage, never content)
INPUT_SEP = "\n\nINPUT:\n"

# ------------------------------------------------------------------------------------------- instruction
# RC4 instruction = the frozen RC3 instruction with exactly these replacements (each old text occurs exactly once).
# The RC3 addressing block and every safety rule are kept verbatim.
TEMPLATE = "The <series> <field> at t = <t> was <value>."
EDITS = (
    ("Task: list concise, atomic factual claims about what the INPUT itself shows about this recorded setup and its\n"
     "context, as of t = 0.",
     "Task: list atomic factual observations of single bar values that the INPUT itself shows, as of t = 0. This is "
     "a\ndata-reading task, not an analysis task.\n\n"
     "Atomic claim rules (every claim must follow all of them):\n"
     "- Each claim states exactly one value of exactly one bar: one series (instrument or benchmark), one t, one key\n"
     "  (open, high, low, close or volume) and the value of that key copied exactly as it appears in the INPUT.\n"
     "- Write each claim in exactly this form, with nothing added before or after it:\n"
     f"  {TEMPLATE}\n"
     "  <series> is instrument or benchmark; <field> is open, high, low, close or volume; <t> is an integer from -59\n"
     "  to 0; <value> is the INPUT value with the same digits (no rounding, no units, no percent sign, no thousands\n"
     "  separators).\n"
     "  Example: if \"/instrument/49/c\" is 123.45, the claim is \"The instrument close at t = -10 was 123.45.\" and its\n"
     "  evidence_refs is [\"/instrument/49/c\"].\n"
     "- Name the bar by its t only, once. Do not write the array index, the pointer or any number other than t and the\n"
     "  value in the claim text.\n"
     "- Never put two bars, two keys, two series or two values in one claim. No comparisons, changes, trends,\n"
     "  differences, ratios, averages, ranks or calculations across bars.\n"
     "- If you cannot read a value exactly from the INPUT, omit that claim. Do not invent t values, keys, values or\n"
     "  pointers.\n"
     "- List exactly 12 claims, each about a different bar, spread across the window from t = -59 to t = 0, using\n"
     "  both series and several different keys."),
    ("- Each claim must cite the INPUT element(s) it relies on as JSON Pointers (RFC 6901) into the INPUT, for example\n"
     "  \"/instrument/59/c\" or \"/context/target_source\".",
     "- Each claim must cite exactly one JSON Pointer (RFC 6901) into the INPUT: the pointer of the same series, bar\n"
     "  and key the claim states, \"/instrument/<t + 59>/<key>\" or \"/benchmark/<t + 59>/<key>\", where <key> is o, h,\n"
     "  l, c or v."),
    ("\"evidence_refs\": [\"<JSON Pointer>\", ...],\n"
     "\"claim_type\": \"OBSERVATION|INTERPRETATION|ANOMALY|RESEARCH_HYPOTHESIS\", \"uncertainty\": \"LOW|MEDIUM|HIGH\"}]}",
     "\"evidence_refs\": [\"<JSON Pointer>\"],\n\"claim_type\": \"OBSERVATION\", \"uncertainty\": \"LOW\"}]}"),
    ("1 to 8 evidence_refs per claim.", "exactly 1 evidence_ref per claim."),
)
EDIT_REASONS = (
    "Run 3 claims were multi-bar comparisons (84/91 MULTI_T). The frozen parser accepts only one t, one field, one "
    "value and one series per claim, so the task must ask for exactly that, in a sentence form verified against "
    "the parser.",
    "One pointer per claim, of the same bar and key, removes ambiguity about which ref is the claim's evidence "
    "(the frozen evaluator otherwise picks a 'primary' pointer among several).",
    "Output form shows one pointer, and only single-value observations are requested, so the other claim types do "
    "not apply; the frozen validator still accepts 1..8 refs and the four types, so validation is unchanged.",
    "Consistent with one pointer per claim; the frozen validator's 1..8 limit still applies to scoring.",
)


def rc4_instruction(base: str | None = None) -> str:
    s = rc3.rc3_instruction() if base is None else base
    for old, new in EDITS:
        if s.count(old) != 1:
            raise ValueError(f"edit anchor must occur exactly once: {old[:60]!r}")
        s = s.replace(old, new)
    return s


# ------------------------------------------------------------------------------------------- RC4 output schema
FIELD_NAME = {"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}
CLAIM_RE = re.compile(r"^The (instrument|benchmark) (open|high|low|close|volume) at t = (0|-[1-9]|-[1-5][0-9]) "
                      r"was (\d+(?:\.\d+)?)\.$")
REF_RE = re.compile(r"^/(instrument|benchmark)/([0-9]|[1-5][0-9])/(o|h|l|c|v)$")
OUTPUT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": f"{DESIGN_ID}/output-schema",
    "title": "RC4 atomic claims (report-only conformance; scoring uses the frozen validator and parser)",
    "type": "object", "additionalProperties": False, "required": ["claims"],
    "properties": {"claims": {"type": "array", "maxItems": ev.MAX_CLAIMS, "items": {
        "type": "object", "additionalProperties": False,
        "required": ["claim", "evidence_refs", "claim_type", "uncertainty"],
        "properties": {
            "claim": {"type": "string", "minLength": 1, "maxLength": ev.MAX_CLAIM_CHARS, "pattern": CLAIM_RE.pattern},
            "evidence_refs": {"type": "array", "minItems": 1, "maxItems": 1,
                              "items": {"type": "string", "pattern": REF_RE.pattern}},
            "claim_type": {"const": "OBSERVATION"}, "uncertainty": {"const": "LOW"}}}}},
}


def claim_conforms(c: dict) -> bool:
    """RC4 schema for one already-validated claim (syntax only; pointer/t agreement is the evaluator's job)."""
    return bool(CLAIM_RE.match(c["claim"])) and len(c["evidence_refs"]) == 1 \
        and bool(REF_RE.match(c["evidence_refs"][0])) and c["claim_type"] == "OBSERVATION" \
        and c["uncertainty"] == "LOW"


def atomic_conformance(raw: str | None) -> dict:
    """Report-only: frozen validation first (never repaired), then RC4 conformance per claim."""
    v = ev.validate_output(raw)
    if not v.ok:
        return {"schema_valid": False, "failure": v.failure, "claims": 0, "conforming": 0, "single_ref": 0}
    return {"schema_valid": True, "failure": None, "claims": len(v.claims),
            "conforming": sum(claim_conforms(c) for c in v.claims),
            "single_ref": sum(len(c["evidence_refs"]) == 1 for c in v.claims)}


def render_claim(series: str, key: str, t: int, value) -> dict:
    """The canonical RC4 claim and its correct pointer (used by fixtures/tests; mirrors the prompt template)."""
    return {"claim": f"The {series} {FIELD_NAME[key]} at t = {t} was {value}.",
            "evidence_refs": [f"/{series}/{t + rc3.INDEX_OFFSET}/{key}"], "claim_type": "OBSERVATION",
            "uncertainty": "LOW"}


def report_only_metrics(results: list[dict]) -> dict:
    """Pre-registered report-only extras for RC4: conformance and the single-ref consistency view."""
    parsed = [c for c in results if c["kind"] == "PARSED"]
    single = [c for c in parsed if len(c["evidence_refs"]) == 1]
    ts = sorted({c["t"] for c in parsed})
    return {"single_ref_t_pointer_consistency": rc3._rate(sum(c["t_pointer_consistent"] for c in single),
                                                          len(single)),
            "distinct_t": len(ts), "parsed_at_t0": sum(c["t"] == 0 for c in parsed),
            "parsed_by_series": {s: sum(c["series"] == s for c in parsed) for s in rc3.SERIES}}


# ------------------------------------------------------------------------------------------- synthetic fixtures
def synthetic_doc() -> dict:
    """Deterministic synthetic 60-bar document (not market data). All c values differ, so a wrong bar is visible."""
    def bars(base: float, step: float, vb: float) -> list[dict]:
        out = []
        for i in range(rc3.N_BARS):
            c = round(base + step * i + 0.13 * (i % 7), 2)
            out.append({"c": c, "h": round(c + 1.21 + 0.01 * (i % 5), 2), "l": round(c - 1.37 - 0.01 * (i % 3), 2),
                        "o": round(c - 0.29 + 0.02 * (i % 4), 2), "t": i - rc3.INDEX_OFFSET,
                        "v": round(vb + 3.7 * (i % 11), 1)})
        return out
    return {"instrument": bars(100.0, 0.41, 61.0), "benchmark": bars(100.0, 0.23, 72.0)}


def _resp(*claims: dict) -> str:
    return json.dumps({"claims": list(claims)})


def _c(text: str, refs: list[str], ct: str = "OBSERVATION", u: str = "LOW") -> dict:
    return {"claim": text, "evidence_refs": refs, "claim_type": ct, "uncertainty": u}


def fixtures(doc: dict) -> list[dict]:
    """Synthetic responses with the outcome the FROZEN evaluator must produce. `expect` keys are compared to
    rc3.evaluate_response (schema) and its single claim result; `conforms` to RC4 conformance."""
    I, B = doc["instrument"], doc["benchmark"]
    R = render_claim
    F = []

    def add(name, group, raw, expect, conforms=None):
        F.append({"name": name, "group": group, "raw": raw, "expect": expect, "conforms": conforms})

    ok = {"schema_valid": True, "kind": "PARSED", "t_pointer_consistent": True, "invalid_pointer": False,
          "t_value_correct": True, "pointer_value_correct": True}
    # valid atomic claims: boundaries and every key, both series
    add("valid_t0_instrument_close", "valid", _resp(R("instrument", "c", 0, I[59]["c"])),
        {**ok, "t": 0, "t_index": 59, "series": "instrument", "field": "c", "pointer": "/instrument/59/c"}, True)
    add("valid_t_minus59_benchmark_open", "valid", _resp(R("benchmark", "o", -59, B[0]["o"])),
        {**ok, "t": -59, "t_index": 0, "series": "benchmark", "field": "o", "pointer": "/benchmark/0/o"}, True)
    add("valid_t_minus1_instrument_high", "valid", _resp(R("instrument", "h", -1, I[58]["h"])),
        {**ok, "t": -1, "t_index": 58, "field": "h", "pointer": "/instrument/58/h"}, True)
    add("valid_t_minus10_benchmark_volume", "valid", _resp(R("benchmark", "v", -10, B[49]["v"])),
        {**ok, "t": -10, "t_index": 49, "series": "benchmark", "field": "v"}, True)
    add("valid_t_minus58_instrument_low", "valid", _resp(R("instrument", "l", -58, I[1]["l"])),
        {**ok, "t": -58, "t_index": 1, "field": "l"}, True)
    add("valid_unicode_minus", "valid",
        _resp(_c(f"The instrument close at t = −10 was {I[49]['c']}.", ["/instrument/49/c"])),
        {**ok, "t": -10, "t_index": 49}, False)
    add("valid_wrong_value_still_consistent", "valid", _resp(R("instrument", "c", -20, 999.99)),
        {"schema_valid": True, "kind": "PARSED", "t_pointer_consistent": True, "invalid_pointer": False,
         "t_value_correct": False, "pointer_value_correct": False}, True)
    add("valid_empty_claims_list", "valid", _resp(), {"schema_valid": True, "n_claims": 0})
    # out-of-range t (parsed, then invalid)
    add("t_plus59_out_of_range", "invalid_t", _resp(_c(f"The instrument close at t = 59 was {I[59]['c']}.",
                                                       ["/instrument/59/c"])),
        {"schema_valid": True, "kind": "PARSED", "t": 59, "t_in_range": False, "t_index": None,
         "t_pointer_consistent": False, "invalid_pointer": True}, False)
    add("t_minus60_out_of_range", "invalid_t", _resp(_c(f"The instrument close at t = -60 was {I[0]['c']}.",
                                                        ["/instrument/0/c"])),
        {"schema_valid": True, "kind": "PARSED", "t": -60, "t_in_range": False, "t_pointer_consistent": False,
         "invalid_pointer": True}, False)
    # parse failures (rejected by the frozen parser)
    pf = lambda r: {"schema_valid": True, "kind": "PARSE_FAILURE", "parse_failure": r}  # noqa: E731
    add("multi_bar_two_t", "multi_bar", _resp(_c(f"The instrument close rose from {I[58]['c']} at t = -1 to "
                                                 f"{I[59]['c']} at t = 0.", ["/instrument/58/c", "/instrument/59/c"])),
        pf("MULTI_T"), False)
    add("multi_bar_run3_style", "multi_bar", _resp(_c(
        "The instrument’s low of 118.78 at t = 0 matched its close at t = -15.",
        ["/instrument/59/l", "/instrument/44/c"])), pf("MULTI_T"), False)
    add("multi_field_high_and_low", "multi_field", _resp(_c(f"The instrument high at t = 0 was {I[59]['h']} and the "
                                                            f"low was {I[59]['l']}.", ["/instrument/59/h"])),
        pf("MULTI_FIELD"), False)
    add("multi_number_extra_value", "multi_number", _resp(_c(f"The instrument close at t = 0 was {I[59]['c']}, up "
                                                             "1.73 points.", ["/instrument/59/c"])),
        pf("MULTI_NUMBER"), False)
    add("multi_number_pointer_in_text", "multi_number", _resp(_c(f"The instrument close at t = 0 "
                                                                 f"(/instrument/59/c) was {I[59]['c']}.",
                                                                 ["/instrument/59/c"])), pf("MULTI_NUMBER"), False)
    add("multi_number_index_in_text", "multi_number", _resp(_c(f"The instrument close at t = -10 (index 49) was "
                                                               f"{I[49]['c']}.", ["/instrument/49/c"])),
        pf("MULTI_NUMBER"), False)
    add("comparative_than", "comparative", _resp(_c(f"The instrument close at t = 0 was {I[59]['c']}, higher than "
                                                    "the open.", ["/instrument/59/c"])), pf("COMPARATIVE"), False)
    add("multi_series", "multi_series", _resp(_c(f"The instrument and benchmark close at t = 0 was {I[59]['c']}.",
                                                 ["/instrument/59/c"])), pf("MULTI_SERIES"), False)
    add("no_t", "no_t", _resp(_c(f"The instrument close was {I[59]['c']}.", ["/instrument/59/c"])), pf("NO_T"), False)
    add("non_integer_t", "non_integer_t", _resp(_c(f"The instrument close at t = -1.5 was {I[58]['c']}.",
                                                   ["/instrument/58/c"])), pf("NON_INTEGER_T"), False)
    add("no_field_word", "no_field", _resp(_c(f"The instrument price at t = 0 was {I[59]['c']}.",
                                              ["/instrument/59/c"])), pf("NO_FIELD"), False)
    add("non_numeric", "non_numeric", _resp(_c("The instrument close at t = 0 is the last bar.",
                                               ["/instrument/59/c"])), {"schema_valid": True, "kind": "NON_NUMERIC"},
        False)
    # invalid or mismatched pointers (parsed; judged by the frozen evaluator)
    v10 = I[49]["c"]
    mism = lambda **k: {"schema_valid": True, "kind": "PARSED", "t": -10, "t_index": 49, **k}  # noqa: E731
    add("pointer_minus_t", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.", ["/instrument/10/c"])),
        mism(pointer_status="OK", t_pointer_consistent=False, invalid_pointer=False, offset_class="MINUS_T"), True)
    add("pointer_t_as_index_negative", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                           ["/instrument/-10/c"])),
        mism(pointer_status="INDEX_OUT_OF_RANGE", t_pointer_consistent=False, invalid_pointer=True), False)
    add("pointer_off_by_one", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                  ["/instrument/50/c"])),
        mism(pointer_status="OK", t_pointer_consistent=False, invalid_pointer=False, offset_class="OFF_BY_ONE"),
        True)
    add("pointer_wrong_key", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                 ["/instrument/49/h"])),
        mism(pointer_status="OK", t_pointer_consistent=False, invalid_pointer=False, t_value_correct=True,
             pointer_value_correct=False), True)
    add("pointer_wrong_series", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                    ["/benchmark/49/c"])),
        mism(pointer_status="NO_SERIES_POINTER", t_pointer_consistent=False, invalid_pointer=True), True)
    add("pointer_index_60", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.", ["/instrument/60/c"])),
        mism(pointer_status="INDEX_OUT_OF_RANGE", invalid_pointer=True), False)
    add("pointer_leading_zero", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                    ["/instrument/049/c"])),
        mism(pointer_status="INDEX_OUT_OF_RANGE", invalid_pointer=True), False)
    add("pointer_no_key", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.", ["/instrument/49"])),
        mism(pointer_status="NO_KEY", invalid_pointer=True), False)
    add("pointer_unknown_key", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                   ["/instrument/49/x"])),
        mism(pointer_status="UNKNOWN_KEY", invalid_pointer=True), False)
    add("pointer_not_bar", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.", ["/context/x"])),
        mism(pointer_status="NO_SERIES_POINTER", invalid_pointer=True), False)
    add("pointer_extra_ref_nonconforming", "pointer", _resp(_c(f"The instrument close at t = -10 was {v10}.",
                                                               ["/instrument/49/h", "/instrument/49/c"])),
        mism(pointer_status="OK", t_pointer_consistent=True, invalid_pointer=False), False)
    # missing evidence / malformed / empty (whole response schema-invalid, contributes no claims)
    bad = lambda f: {"schema_valid": False, "failure": f}  # noqa: E731
    add("missing_evidence_empty_refs", "missing_evidence", _resp(_c(f"The instrument close at t = 0 was "
                                                                    f"{I[59]['c']}.", [])), bad("SCHEMA_LENGTH"))
    add("missing_evidence_key", "missing_evidence",
        json.dumps({"claims": [{"claim": "The instrument close at t = 0 was 1.0.", "claim_type": "OBSERVATION",
                                "uncertainty": "LOW"}]}), bad("SCHEMA_KEYS"))
    add("empty_string", "empty", "", bad("EMPTY"))
    add("whitespace_only", "empty", " \n\t", bad("EMPTY"))
    add("none_response", "empty", None, bad("EMPTY"))
    add("not_json", "malformed", '{"claims": [', bad("NOT_JSON"))
    add("markdown_fenced_json", "malformed", "```json\n" + _resp(R("instrument", "c", 0, I[59]["c"])) + "\n```",
        bad("NOT_JSON"))
    add("top_level_array", "malformed", json.dumps([R("instrument", "c", 0, I[59]["c"])]), bad("NOT_OBJECT"))
    add("extra_top_level_key", "malformed", json.dumps({"claims": [], "note": "x"}), bad("SCHEMA_KEYS"))
    add("thirteen_claims", "malformed", _resp(*[R("instrument", "c", -t, I[59 - t]["c"]) for t in range(13)]),
        bad("SCHEMA_LENGTH"))
    add("bad_claim_type", "malformed", _resp(_c(f"The instrument close at t = 0 was {I[59]['c']}.",
                                                ["/instrument/59/c"], ct="FACT")), bad("SCHEMA_ENUM"))
    add("nan_value", "malformed", '{"claims": NaN}', bad("NOT_JSON"))
    return F


def check_fixture(fx: dict, doc: dict) -> list[str]:
    """Compare the frozen evaluator's result with a fixture's expectation. Returns mismatches."""
    res = rc3.evaluate_response(fx["raw"], doc)
    errs = []
    for k, v in fx["expect"].items():
        if k == "schema_valid":
            got = res["schema_valid"]
        elif k == "failure":
            got = res["failure"]
        elif k == "n_claims":
            got = len(res["claims"])
        else:
            if len(res["claims"]) != 1:
                errs.append(f"{fx['name']}: expected 1 claim, got {len(res['claims'])}")
                break
            got = res["claims"][0].get(k)
        if got != v:
            errs.append(f"{fx['name']}: {k} expected {v!r} got {got!r}")
    if fx["conforms"] is not None:
        conf = atomic_conformance(fx["raw"])
        got = conf["schema_valid"] and conf["claims"] == conf["conforming"] == 1
        if got != fx["conforms"]:
            errs.append(f"{fx['name']}: conforms expected {fx['conforms']} got {got}")
    return errs


def exhaustive_compatibility(doc: dict) -> dict:
    """Every canonical RC4 claim (2 series x 60 t x 5 keys = 600) with its correct pointer, through the frozen
    validator, parser and evaluator. Must be 600/600 parsed, consistent, valid, value-correct and conforming."""
    n = ok = 0
    bad = []
    for s in rc3.SERIES:
        for t in range(rc3.T_MIN, rc3.T_MAX + 1):
            for k in rc3.VALUE_KEYS:
                n += 1
                claim = render_claim(s, k, t, doc[s][t + rc3.INDEX_OFFSET][k])
                r = rc3.evaluate_response(_resp(claim), doc)
                c = r["claims"][0] if r["schema_valid"] and len(r["claims"]) == 1 else {}
                good = c.get("kind") == "PARSED" and c["t"] == t and c["series"] == s and c["field"] == k \
                    and c["t_pointer_consistent"] and not c["invalid_pointer"] and c["t_value_correct"] \
                    and c["pointer_value_correct"] and claim_conforms(claim)
                ok += good
                if not good:
                    bad.append(claim["claim"])
    return {"claims": n, "accepted_and_consistent": ok, "failures": bad[:10]}


def synthetic_decisions(doc: dict, fi: dict) -> dict:
    """amendment 01 decide(), unmodified, on synthetic 12-response runs (demonstrates the decision path only)."""
    def run(responses: list[str]) -> dict:
        claims = []
        for raw in responses:
            claims += rc3.evaluate_response(raw, doc)["claims"]
        m = rc3.metrics(claims, len(responses), 0)
        return {"parsed": m["parsed_numeric_claims"], "decision": am.decide(m, ran=True, observed_identity=fi,
                                                                            frozen=fi)["decision"]}
    I = doc["instrument"]
    ideal = [_resp(*[render_claim("instrument" if j % 2 else "benchmark", rc3.VALUE_KEYS[j % 5], -(5 * j + i % 5),
                                  doc["instrument" if j % 2 else "benchmark"][59 - (5 * j + i % 5)][rc3.VALUE_KEYS[j % 5]])
                     for j in range(12)]) for i in range(12)]
    multibar = [_resp(*[_c(f"The instrument close rose from {I[58 - j]['c']} at t = {-1 - j} to {I[59 - j]['c']} at "
                           f"t = {-j}.", [f"/instrument/{58 - j}/c", f"/instrument/{59 - j}/c"]) for j in range(8)])
                for _ in range(12)]
    minus_t = [_resp(*[_c(f"The instrument close at t = {-j} was {I[59 - j]['c']}.", [f"/instrument/{j}/c"])
                       for j in range(1, 13)]) for _ in range(12)]
    return {"ideal_atomic": run(ideal), "run3_style_multibar": run(multibar), "minus_t_addressing": run(minus_t)}


# ------------------------------------------------------------------------------------------- plan, identity, cost
def rc4_plan() -> tuple[list[dict], dict]:
    """The 12 frozen RC3 signals; request = RC4 instruction + the byte-identical RC3 INPUT."""
    plan, cfg, _ = bm.frozen_plan()
    instr = rc4_instruction()
    out = []
    for p in plan:
        if p["request"].count(INPUT_SEP) != 1:
            raise SystemExit(f"STOP: {p['signal_id']} request has no unique INPUT separator")
        head, inp = p["request"].split(INPUT_SEP, 1)
        if head != rc3.rc3_instruction() or bm._sha(inp.encode("utf-8")) != p["c_input_sha256"]:
            raise SystemExit(f"STOP: {p['signal_id']} RC3 request does not decompose into instruction + C input")
        req = f"{instr}{INPUT_SEP}{inp}"
        out.append({"signal_id": p["signal_id"], "uid": p["uid"], "doc": p["doc"], "c_input_sha256": p["c_input_sha256"],
                    "rc3_request_sha256": p["request_sha256"], "rc3_request_bytes": len(p["request"].encode("utf-8")),
                    "request": req,
                    "request_sha256": bm._sha(req.encode("utf-8"))})
    return out, cfg


def frozen_identity(plan: list[dict]) -> dict:
    """Same OpenAI identity as openai-only-benchmark-v1; the request-hash field (named rc3_request_sha256 by
    amendment 01) carries the 12 RC4 request hashes."""
    return od.frozen_identity(plan)


def prior_run_usage() -> dict:
    """Input/output tokens per signal from the verified prior OpenAI run's call log (usage only, for calibration)."""
    log = od.design_dir() / "runs" / PRIOR_RUN_ID / "openai_call_log.jsonl"
    out = {}
    for line in log.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("row") == "DONE" and r.get("http_status") == 200:
            out[r["signal_id"]] = {"input_tokens": r["usage"]["input_tokens"],
                                   "output_tokens": r["usage"]["output_tokens"],
                                   "reasoning_tokens": r["usage"]["reasoning_tokens"]}
    return out


UPPER_INPUT_PRICE_KEY = "cache_write_30m"     # run 3 bodies show automatic 30-min cache writes; price them, upper


def cost_estimate(plan: list[dict], rc3_plan_bytes: dict) -> dict:
    price = od.PRICE
    p_in_upper = max(price["input"], price[UPPER_INPUT_PRICE_KEY])
    usage = prior_run_usage()
    ratio = sum(rc3_plan_bytes[s] for s in usage) / sum(u["input_tokens"] for u in usage.values())
    obs_out = [u["output_tokens"] for u in usage.values()]
    per = []
    for p in plan:
        b = len(p["request"].encode("utf-8"))
        up_in = b + bm.CHAT_OVERHEAD_TOKENS
        if up_in > price["long_context_threshold_input_tokens"]:
            raise SystemExit("STOP: a request would cross the long-context price threshold")
        exp_in = math.ceil(b / ratio)
        per.append({"signal_id": p["signal_id"], "request_sha256": p["request_sha256"], "request_bytes": b,
                    "expected_input_tokens": exp_in, "upper_input_tokens": up_in,
                    "expected_usd": round((exp_in * price["input"] + od.EXPECTED_OUTPUT_TOKENS * price["output"])
                                          / 1e6, 6),
                    "upper_usd": round((up_in * p_in_upper + od.MAX_OUTPUT_TOKENS * price["output"]) / 1e6, 6)})
    upper = sum(p["upper_usd"] for p in per)
    calibrated = sum((p["expected_input_tokens"] * p_in_upper + 1_500 * price["output"]) / 1e6 for p in per)
    return {
        "currency": "USD", "model": od.MODEL_ID, "pricing_source": "openai_only_benchmark_v1 (verified 2026-12-04)",
        "prices_usd_per_mtok": {"input": price["input"], "cache_write_30m": price[UPPER_INPUT_PRICE_KEY],
                                "output": price["output"], "upper_bound_input_price": p_in_upper},
        "assumptions": {
            "input_upper": "request UTF-8 bytes + 200 framing tokens, every input token priced at the 30-min "
                           "cache-write price (the highest input-side price; run 3 bodies show automatic cache "
                           "writes although no caching was requested)",
            "input_expected": f"request bytes / {ratio:.4f} (bytes per gpt-6.2-astra input token observed on the "
                              f"same 12 INPUTs in {PRIOR_RUN_ID})",
            "output_expected": f"{od.EXPECTED_OUTPUT_TOKENS} tokens/call (same conservative assumption as the "
                               f"earlier designs; {PRIOR_RUN_ID} observed {min(obs_out)}..{max(obs_out)} visible "
                               "output tokens and 0 reasoning tokens)",
            "output_upper": f"{od.MAX_OUTPUT_TOKENS} tokens/call = max_output_tokens (reasoning included)",
            "calibrated_expected": "expected input tokens at the cache-write price + 1,500 output tokens/call "
                                   "(12 short claims ~ 2x run-3 visible output)"},
        "per_call": per, "expected_total_usd": round(sum(p["expected_usd"] for p in per), 4),
        "calibrated_expected_total_usd": round(calibrated, 4),
        "upper_total_usd": round(upper, 4), "max_upper_per_call_usd": round(max(p["upper_usd"] for p in per), 4),
        "hard_budget_usd": od.HARD_BUDGET_USD,
        "budget_status": "WITHIN_BUDGET" if upper <= od.HARD_BUDGET_USD else "EXCEEDS_BUDGET",
    }


# ------------------------------------------------------------------------------------------- frozen references
def design_dir() -> Path:
    return rc3.OUT_ROOT / DIR_NAME


def frozen_refs() -> dict:
    """SHA-256 of everything RC4 depends on or must not disturb: protected originals, earlier designs, the OpenAI
    design files and every file of its three runs, and the frozen scripts."""
    out = {f"protected/{k}": v for k, v in rc3.protected_hashes().items()}
    out |= {f"prior_design/{k}": v for k, v in od.prior_design_hashes().items()}
    d = od.design_dir()
    for p in sorted(d.rglob("*")):
        if p.is_file():
            out[f"{od.DIR_NAME}/{p.relative_to(d).as_posix()}"] = bm._sha(p.read_bytes())
    for rel in (rc3.SCRIPT_REL, am.SCRIPT_REL, od.SCRIPT_REL, "scripts/ai_utility_openai_run.py",
                "backtest/ai_utility_eval.py"):
        out[f"script/{rel}"] = bm._sha((ROOT / rel).read_bytes())
    return out


# ------------------------------------------------------------------------------------------- build
def build() -> dict[str, str]:
    with bm.no_network():
        plan, cfg = rc4_plan()
        rc3_bytes = {p["signal_id"]: p["rc3_request_bytes"] for p in plan}
        costs = cost_estimate(plan, rc3_bytes)
        refs = frozen_refs()
    doc = synthetic_doc()
    fx = fixtures(doc)
    fx_errors = [e for f in fx for e in check_fixture(f, doc)]
    compat = exhaustive_compatibility(doc)
    fi = frozen_identity(plan)
    decisions = synthetic_decisions(doc, fi)
    instr = rc4_instruction()
    example = render_claim("instrument", "c", -10, 123.45)
    ex_parse = rc3.parse_claim(example["claim"])
    blockers = []
    if fx_errors:
        blockers.append(f"fixture mismatches: {fx_errors}")
    if compat["accepted_and_consistent"] != compat["claims"]:
        blockers.append(f"parser compatibility {compat['accepted_and_consistent']}/{compat['claims']}")
    if f'"{example["claim"]}"' not in instr or ex_parse.kind != "PARSED":
        blockers.append("instruction example is not the parser-accepted canonical claim")
    if costs["budget_status"] != "WITHIN_BUDGET":
        blockers.append(f"upper bound ${costs['upper_total_usd']} exceeds ${od.HARD_BUDGET_USD}")
    if decisions != {"ideal_atomic": {"parsed": 144, "decision": "PASS"},
                     "run3_style_multibar": {"parsed": 0, "decision": "INCONCLUSIVE"},
                     "minus_t_addressing": {"parsed": 144, "decision": "FAIL"}}:
        blockers.append(f"synthetic decision path unexpected {decisions}")
    status = "DESIGN_READY" if not blockers else "BLOCKED"
    config = {
        "design_id": DESIGN_ID, "status": status, "blockers": blockers, "run_authorized": False,
        "runner_implemented": False, "designed_on": DESIGNED_ON, "design_script": SCRIPT_REL,
        "context": f"follows {PRIOR_RUN_ID} (INCONCLUSIVE: 0/91 parsed numeric claims, 84 MULTI_T); that result is "
                   "unchanged and not pooled with RC4",
        "objective": "Test pointer addressing (t -> index = t + 59) and value extraction on atomic single-bar claims, "
                     "not market-analysis quality.",
        "hypotheses": {
            "H0_validity": f"the atomic instruction yields >= {am.MIN_PARSED} parsed numeric claims over 12 responses",
            "H1_primary": "t_pointer_consistency >= 0.90 over parsed numeric claims",
            "H2_safety": "invalid_pointer_rate <= 0.05 over parsed numeric claims",
            "report_only": "t_value_accuracy and pointer_value_accuracy (value extraction) are reported with Wilson "
                           "95% intervals; they do not decide (amendment 01 unchanged)"},
        "model": {"provider": "openai", "model_id": od.MODEL_ID, "api": "responses", "samples_per_signal": 1,
                  "nondeterministic": True},
        "request_template": {**od.REQUEST_TEMPLATE, "body": {**od.REQUEST_TEMPLATE["body"], "input": [
            {"role": "user", "content": "<frozen RC4 request text for the signal>"}]}},
        "forbidden_body_keys": list(od.FORBIDDEN_BODY_KEYS),
        "client": {"timeout_s": od.TIMEOUT_S, "max_retries": 0, "follow_redirects": False, "stream": False,
                   "background": False, "batch": False},
        "instruction": {"file": "rc4_instruction.txt", "sha256": bm._sha(instr.encode("utf-8")),
                        "derived_from": "rc3_instruction() with the listed replacements, each anchor unique",
                        "rc3_instruction_sha256": bm._sha(rc3.rc3_instruction().encode("utf-8")),
                        "edits": [{"old": o, "new": n, "reason": r} for (o, n), r in zip(EDITS, EDIT_REASONS)],
                        "rc3_addressing_block_verbatim": rc3.ADDRESSING_BLOCK in instr,
                        "canonical_claim": TEMPLATE},
        "selection": {"signal_ids": [p["signal_id"] for p in plan], "uids": [p["uid"] for p in plan],
                      "c_input_sha256": [p["c_input_sha256"] for p in plan],
                      "rc3_request_sha256": [p["rc3_request_sha256"] for p in plan],
                      "rc4_request_sha256": [p["request_sha256"] for p in plan],
                      "reuse_justification": "same deterministic RC3 selection, fixed before any OpenAI output; run 3 "
                                             "produced no parsed claim, so no addressing outcome on these signals was "
                                             "observed or could bias selection; identical INPUT bytes isolate the "
                                             "instruction as the only change versus run 3"},
        "calls": {"planned": 12, "sequential": True, "order": [p["signal_id"] for p in plan], "retries": 0,
                  "repairs": 0, "re_prompts": 0, "fallback_models": []},
        "frozen_identity": fi,
        "identity_validation": "identical to openai-only-benchmark-v1 hardened runner: response.model matches "
                               f"{od.RETURNED_MODEL_RE}, same on every call, from a successful 200 response; effort and "
                               "max_output_tokens echoes; service tier not fast/priority/ultrafast/flex; any failure "
                               "-> stop, VOID",
        "response_parsing": "as openai-only-benchmark-v1: concatenated output_text of message items, no stripping, "
                            "no fence removal, no repair; incomplete/refusal/other status -> INVALID, no claims",
        "evaluation": {
            "validator": "backtest/ai_utility_eval.validate_output (frozen, strict, never repaired)",
            "evaluator": {"script": rc3.SCRIPT_REL, "functions": ["evaluate_response", "metrics"],
                          "sha256": refs[f"script/{rc3.SCRIPT_REL}"]},
            "decision_layer": {"script": am.SCRIPT_REL, "function": "decide", "primary": am.PRIMARY,
                               "safety": am.SAFETY, "min_parsed": am.MIN_PARSED,
                               "precedence": "NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS"},
            "report_only": ["t_value_accuracy", "pointer_value_accuracy", "parse_failure_rate",
                            "parse_failure_reasons", "offset_class", "pointer_status",
                            "strict_t_pointer_consistency", "rc4_atomic_conformance (rc4_output_schema.json)",
                            "single_ref_t_pointer_consistency", "distinct_t", "parsed_at_t0", "parsed_by_series",
                            "latency_s", "tokens", "cost_usd"],
            "not_pooled_with": ["Qwen3 pilot runs", "RC3 VOID run", "openai-only-benchmark-v1 runs 1-3",
                                "Anthropic-only design", "three-provider design"]},
        "interpretation": [
            {"if": "VOID", "conclusion": "identity/settings drift, a missing call, an auth/400/budget stop or an "
                                         "interruption; no conclusion"},
            {"if": "INCONCLUSIVE", "conclusion": "even the atomic instruction gave < 24 parsed claims; no addressing "
                                                 "conclusion; report parse_failure_reasons and conformance"},
            {"if": "FAIL", "conclusion": "addressing is wrong on atomic claims; report offset_class / pointer_status"},
            {"if": "PASS", "conclusion": "addressing correct on atomic single-bar claims for these 12 signals only; "
                                         "not trading utility, not free-form claims"}],
        "stop_conditions": [
            "call 1 HTTP 400 -> stop, VOID", "HTTP 401/403 on any call -> stop, VOID",
            "returned-model/identity failure on any call -> stop, VOID",
            "budget guard: spent + this call's upper cost > $10.00 -> stop, VOID",
            "interrupted call (IN_FLIGHT without DONE) -> never resumed, VOID",
            "no re-sampling: once any RC4 run has produced model output, no further RC4 run is allowed"],
        "structured_outputs": "not used (as openai-only-benchmark-v1): the contract stays prompt-level so the only "
                              "change versus run 3 is the instruction text",
        "budget": {"hard_budget_usd": od.HARD_BUDGET_USD, "upper_total_usd": costs["upper_total_usd"],
                   "status": costs["budget_status"],
                   "guard_input_price_usd_per_mtok": costs["prices_usd_per_mtok"]["upper_bound_input_price"]},
        "synthetic_evidence": {"fixtures": len(fx), "fixture_mismatches": len(fx_errors),
                               "exhaustive_compatibility": compat, "decision_path": decisions},
        "frozen_refs_sha256": refs,
    }
    fixtures_doc = {"design_id": DESIGN_ID, "synthetic": True,
                    "note": "synthetic data only; expectations are the outputs of the FROZEN validator/parser/"
                            "evaluator, checked at build and by tests", "doc": doc, "fixtures": fx,
                    "exhaustive_compatibility": compat, "decision_path": decisions}
    return {"rc4_instruction.txt": instr, "rc4_output_schema.json": bm._json(OUTPUT_SCHEMA),
            "rc4_fixtures.json": bm._json(fixtures_doc), "rc4_frozen_config.json": bm._json(config),
            "rc4_cost_estimate.json": bm._json(costs), "rc4_design.md": design_md(config, costs),
            "rc4_runner_spec.md": runner_spec_md()}


def design_md(c: dict, costs: dict) -> str:
    syn = c["synthetic_evidence"]
    L = [f"# RC4 atomic-claims benchmark design (`{DESIGN_ID}`)", "",
         f"**Status: {c['status']}** — run_authorized = false, runner_implemented = false. No API call was made.", "",
         "## Objective", "", c["objective"], "",
         f"Prior result `{PRIOR_RUN_ID}` stays INCONCLUSIVE (0/91 parsed; 84 MULTI_T, 4 MULTI_FIELD, 2 MULTI_NUMBER, "
         "1 COMPARATIVE). RC4 is a separate experiment; its results are never pooled with it.", "",
         "## Hypotheses and decision (amendment 01 `decide()`, unmodified)", "",
         "| | Metric | Rule | Role |", "|---|---|---|---|",
         f"| H0 | parsed numeric claims | >= {am.MIN_PARSED} else INCONCLUSIVE | validity floor |",
         "| H1 | t_pointer_consistency | >= 0.90 | primary |", "| H2 | invalid_pointer_rate | <= 0.05 | safety |",
         "| — | t_value_accuracy, pointer_value_accuracy | — | report only (value extraction) |",
         "| — | RC4 conformance, single-ref consistency, distinct t, t = 0 share | — | report only (new) |", "",
         "Precedence NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS.", "",
         "## Parser grammar (frozen `rc3.parse_claim`, read from code)", "",
         "1. U+2212 -> `-`. 2. t-expressions match `(?<![A-Za-z0-9_])t\\s*=\\s*(-?\\d+(?:\\.\\d+)?)(?!\\w|\\.\\d)` "
         "(lower-case t; spaces optional). They are removed; the remaining numbers are values "
         "`(?<![\\w.])-?\\d+(?:\\.\\d+)?(?![\\w])`. 3. No value -> NON_NUMERIC (excluded). 4. First failing rule: "
         "NO_T, MULTI_T (>1 distinct t), NON_INTEGER_T, COMPARATIVE (`than|compared|versus|vs`), NO_FIELD, "
         "MULTI_FIELD (field words close/closing/closed, open/opening, high/highest, low/lowest, volume), "
         "MULTI_SERIES (both `instrument` and `benchmark`), MULTI_NUMBER (>1 distinct value). Series defaults to "
         "instrument. Out-of-range t is parsed and judged invalid.", "",
         f"Canonical RC4 claim: `{TEMPLATE}` with exactly one ref `/<series>/<t + 59>/<key>`.", "",
         "Pitfalls the instruction names explicitly: a pointer or array index in the claim text adds a number "
         "(MULTI_NUMBER); a second t (MULTI_T); `than` (COMPARATIVE); a second field word, e.g. `closing high` "
         "(MULTI_FIELD); `price` is not a field word (NO_FIELD).", "",
         "## Compatibility evidence (synthetic only)", "",
         f"- Exhaustive: {syn['exhaustive_compatibility']['accepted_and_consistent']}/"
         f"{syn['exhaustive_compatibility']['claims']} canonical claims (2 series x t = -59..0 x 5 keys) are "
         "schema-valid, PARSED with the exact t/series/field/value, t-pointer-consistent, valid and value-correct "
         "under the frozen validator/parser/evaluator.",
         f"- {syn['fixtures']} fixtures, {syn['fixture_mismatches']} mismatches: valid boundaries (t = 0 -> 59, "
         "t = -59 -> 0, -1 -> 58, -10 -> 49, -58 -> 1); t = 59 and t = -60 parsed but invalid; MULTI_T, "
         "MULTI_FIELD, MULTI_NUMBER (incl. pointer/index in text), COMPARATIVE, MULTI_SERIES, NO_T, NON_INTEGER_T, "
         "NO_FIELD, NON_NUMERIC; pointers -t, t-as-index, off-by-one, wrong key, wrong series, index 60, leading "
         "zero, no key, unknown key, non-bar, extra ref; missing evidence; empty, whitespace, None, not JSON, fenced, "
         "array, extra key, 13 claims, bad enum, NaN.",
         f"- Decision path on synthetic 12-response runs: {syn['decision_path']}.", "",
         "## Differences from RC3 / openai-only-benchmark-v1", "",
         "| Item | RC3 (Qwen) / OpenAI v1 | RC4 | Why |", "|---|---|---|---|",
         "| Model | qwen3:8b / gpt-6.2-astra | gpt-6.2-astra (same settings as v1) | inherited from v1 |"]
    for (o, n), r in zip(EDITS, EDIT_REASONS):
        L.append(f"| Instruction | `{o.splitlines()[0][:70]}…` | replaced (see rc4_instruction.txt) | {r} |")
    L += ["| Request hashes | 12 RC3 hashes | 12 new RC4 hashes; INPUT bytes identical (C-input sha pinned) | "
          "instruction changed |",
          "| Report-only extras | — | RC4 conformance (rc4_output_schema.json), single-ref consistency, distinct t, "
          "t = 0 share, per-series counts | detect template drift and a too-easy t = 0-only answer |",
          "| Cost guard input price | $8/MTok | $10/MTok (cache-write price) | run 3 bodies show automatic cache "
          "writes; upper bound must cover them |",
          "| Unchanged | | parser, validator, evaluator, decide(), thresholds 0.90/0.05, min 24, index = t + 59, 12 "
          "signals, identity rule, no retries/repairs/fallbacks, effort low, max_output_tokens 16000, store false, "
          "no structured outputs, $10 budget | |", "",
          "## Cost", "",
          f"- Expected ${costs['expected_total_usd']:.2f} (conservative 4,000 output tokens/call); calibrated "
          f"${costs['calibrated_expected_total_usd']:.2f}; **worst case ${costs['upper_total_usd']:.2f}** (max "
          f"${costs['max_upper_per_call_usd']:.4f}/call) vs hard budget ${od.HARD_BUDGET_USD:.2f} — "
          f"{costs['budget_status']}.", "",
          "## Stop conditions", ""] + [f"- {s}" for s in c["stop_conditions"]] + [
          "", "## Risks and limitations", "",
          "- The template makes parsing easy; it does not make addressing easy: the model must still map t to "
          "t + 59 and read the right bar. A model may still paraphrase (RC4 conformance reports it).",
          "- The model chooses which bars to cite. If it cites mostly t = 0 (index 59), the test is weaker; "
          "distinct_t and parsed_at_t0 are reported, not gated.",
          "- Value extraction stays report-only because amendment 01 is unchanged; promoting t_value_accuracy to a "
          "gate would be a separate, explicit proposal.",
          "- The instruction was written after seeing run 3's outputs on the same 12 signals. It is a generic syntax "
          "change (no signal-specific content), but RC4 is not blind to the prior run.",
          "- One nondeterministic sample per signal, 12 signals; Wilson intervals are wide.",
          f"- Run 3's cost accounting priced input at $8/MTok; if cache writes were billed at $10, its true cost was "
          "up to ~$0.12 higher (its files are not changed).",
          "- A new runner is required (the existing runner is pinned to openai-only-benchmark-v1 and is not "
          "modified); see rc4_runner_spec.md.", ""]
    return "\n".join(L)


def runner_spec_md() -> str:
    return "\n".join([
        f"# Future runner specification — `{DESIGN_ID}`", "",
        "Specification only; no runner is implemented or executed by this design. The existing "
        "`scripts/ai_utility_openai_run.py` is NOT modified; a new script would implement this.", "",
        f"1. Run ID `rc4-run_<UTC yyyymmddThhmmssZ>`, dir `{DIR_NAME}/runs/<run_id>/`, exclusive OS lock, explicit "
        "owner authorization pinned to the run id, the sha256 of rc4_frozen_config.json and the runner's own sha256.",
        "2. Offline preflight: rebuild this design and require byte equality; 12 RC4 request hashes; every "
        "frozen_refs_sha256 entry unchanged; key presence only; WITHIN_BUDGET.",
        "3. Calls S01..S12 once, in order, exactly as the hardened OpenAI runner (append-only fsync'd log, raw body "
        "written once, redaction, strict identity, no retry). Budget guard prices input at $10/MTok.",
        "4. Stops: call-1 HTTP 400; 401/403 at any call; identity failure; budget; interruption -> VOID.",
        "5. Evaluate with rc3.evaluate_response + rc3.metrics + am.decide (unmodified) against frozen_identity; add "
        "the RC4 report-only metrics; write-once reports; integrity check of all frozen refs.",
        "6. No re-sampling: refuse a new RC4 run if any earlier RC4 run has produced model output.", ""])


def unexpected_entries(out: Path) -> list[str]:
    if not out.is_dir():
        return ["<missing dir>"]
    return [p.name for p in sorted(out.iterdir(), key=lambda q: q.name)
            if not ((p.name in OUTPUTS and p.is_file()) or (p.name in NON_DESIGN_DIRS and p.is_dir()))]


def write_design() -> None:
    out = design_dir()
    files = build()
    if out.exists():
        sys.exit(f"STOP: {out} exists; design is write-once (use verify)")
    out.mkdir(parents=True)
    for n in OUTPUTS:
        with (out / n).open("x", encoding="utf-8", newline="\n") as f:
            f.write(files[n])
    print(f"[rc4] {json.loads(files['rc4_frozen_config.json'])['status']} -> {out}")
    for n in OUTPUTS:
        print(f"  {n} {bm._sha((out / n).read_bytes())}")


def verify() -> bool:
    out = design_dir()
    files = build()
    same = {n: (out / n).is_file() and (out / n).read_text(encoding="utf-8") == files[n] for n in OUTPUTS}
    cfg = json.loads(files["rc4_frozen_config.json"])
    extra = unexpected_entries(out)
    ok = all(same.values()) and not extra and cfg["status"] == "DESIGN_READY"
    print(f"artifacts_match={all(same.values())} {[n for n, v in same.items() if not v]} extra={extra} "
          f"status={cfg['status']} frozen_refs={len(cfg['frozen_refs_sha256'])} network_used=False")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="OpenAI RC4 atomic-claims design (no API calls)")
    ap.add_argument("command", choices=("build", "verify"))
    a = ap.parse_args()
    if a.command == "build":
        write_design()
    else:
        sys.exit(0 if verify() else 1)


if __name__ == "__main__":
    main()
