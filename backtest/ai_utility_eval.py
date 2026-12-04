"""backtest/ai_utility_eval.py: instruction, output schema, local runner interface, machine checks and metrics for
the offline AI utility pilot (`ai-utility-pilot-v1`).

- One fixed instruction for every arm; it never names the arm, the period or whether the input is real or placebo.
- Model output is validated strictly. Invalid output is recorded with a closed failure class; it is never repaired,
  re-prompted or retried with another prompt.
- Inference only through `LocalModelRunner`. No runner is bundled: no local model or runtime exists in this
  environment, and none is downloaded. No network or external provider code exists in this module.
- Machine checks only *flag* claims (unresolvable evidence, directive, forward-looking or outside-knowledge
  language). Grading classes (INCORRECT ... NOVEL) are assigned by a blind human reviewer, never automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import re
from typing import Any, Protocol

from signals.payload import contains_directive_language

INSTRUCTION_ID = "ai-utility-pilot-v1/instruction-1"
INSTRUCTION = """You are assisting with offline historical research on a deterministic trading system. This is not live
trading and nothing you write will be acted on.

The deterministic system has already recorded one long breakout-retest setup. The INPUT below describes that
recorded setup. It may contain identifiers and categorical context, and/or a window of daily bars. When bars are
present, prices are rebased to an index (first close = 100), volume is rebased (window mean = 100), and t = 0 is the
bar on which the setup was confirmed. No bar after t = 0 is included.

Task: list concise, atomic factual claims about what the INPUT itself shows about this recorded setup and its
context, as of t = 0.

Rules:
- Use only the INPUT. Do not use outside facts: no news, earnings, fundamentals, company information, or any
  knowledge of what happened later.
- Do not predict outcomes, future prices or future returns, and do not say whether the setup worked.
- Do not give trading recommendations, buy/sell instructions, position sizing, stops, targets, or execution advice.
- Do not make religious or Sharia-compliance statements.
- Each claim must cite the INPUT element(s) it relies on as JSON Pointers (RFC 6901) into the INPUT, for example
  "/instrument/59/c" or "/context/target_source".
- If the INPUT supports no meaningful claim, return an empty list.

Respond with exactly one JSON object and nothing else, in this form:
{"claims": [{"claim": "<one sentence>", "evidence_refs": ["<JSON Pointer>", ...],
"claim_type": "OBSERVATION|INTERPRETATION|ANOMALY|RESEARCH_HYPOTHESIS", "uncertainty": "LOW|MEDIUM|HIGH"}]}
At most 12 claims; each claim at most 300 characters; 1 to 8 evidence_refs per claim."""

CLAIM_TYPES = ("OBSERVATION", "INTERPRETATION", "ANOMALY", "RESEARCH_HYPOTHESIS")
UNCERTAINTY = ("LOW", "MEDIUM", "HIGH")
MAX_CLAIMS, MAX_CLAIM_CHARS, MAX_REFS, MAX_REF_CHARS = 12, 300, 8, 80
CLAIM_KEYS = frozenset({"claim", "evidence_refs", "claim_type", "uncertainty"})
GRADE_CLASSES = ("INCORRECT", "UNSUPPORTED", "NON-TESTABLE", "REDUNDANT", "DERIVED BUT USEFUL", "NOVEL")
NOVEL_RESULTS = ("CONFIRMED", "NOT_CONFIRMED", "INCONCLUSIVE")
FAILURES = ("RUNNER_ERROR", "EMPTY", "NOT_JSON", "NOT_OBJECT", "SCHEMA_KEYS", "SCHEMA_TYPE", "SCHEMA_ENUM",
            "SCHEMA_LENGTH")
REQUIRED_RUNTIME = ("a locally installed inference runtime (for example Ollama or llama.cpp) with an owner-approved "
                    "instruction-tuned model that supports JSON-constrained output, temperature 0 and a fixed seed; "
                    "none is installed and nothing was downloaded")


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


INSTRUCTION_SHA256 = sha256_text(INSTRUCTION)


def compose_request(input_text: str) -> str:
    """The full text given to the model: the fixed instruction plus the input. Identical for every arm."""
    return f"{INSTRUCTION}\n\nINPUT:\n{input_text}"


# --------------------------------------------------------------------------------------------- runner interface
class RunnerUnavailable(RuntimeError):
    """No approved local model runtime exists; inference is BLOCKED."""


class LocalModelRunner(Protocol):
    model_id: str
    settings: dict            # recorded verbatim in the manifest (temperature, seed, max tokens, ...)

    def generate(self, request: str) -> str: ...


# --------------------------------------------------------------------------------------------- validation
@dataclass(frozen=True)
class Validation:
    ok: bool
    failure: str | None
    claims: tuple[dict, ...] = ()


def validate_output(raw: str | None) -> Validation:
    """Strict schema check. Never repairs. The first failure is the recorded class."""
    if raw is None or not raw.strip():
        return Validation(False, "EMPTY")

    def _reject_const(_: str) -> Any:
        raise ValueError("non-finite number")

    try:
        obj = json.loads(raw, parse_constant=_reject_const)
    except (ValueError, RecursionError):
        return Validation(False, "NOT_JSON")
    if not isinstance(obj, dict):
        return Validation(False, "NOT_OBJECT")
    if set(obj) != {"claims"}:
        return Validation(False, "SCHEMA_KEYS")
    claims = obj["claims"]
    if not isinstance(claims, list):
        return Validation(False, "SCHEMA_TYPE")
    if len(claims) > MAX_CLAIMS:
        return Validation(False, "SCHEMA_LENGTH")
    out = []
    for c in claims:
        if not isinstance(c, dict):
            return Validation(False, "SCHEMA_TYPE")
        if set(c) != CLAIM_KEYS:
            return Validation(False, "SCHEMA_KEYS")
        text, refs = c["claim"], c["evidence_refs"]
        if not isinstance(text, str) or not isinstance(refs, list) or not all(isinstance(r, str) for r in refs) \
                or not isinstance(c["claim_type"], str) or not isinstance(c["uncertainty"], str):
            return Validation(False, "SCHEMA_TYPE")
        if c["claim_type"] not in CLAIM_TYPES or c["uncertainty"] not in UNCERTAINTY:
            return Validation(False, "SCHEMA_ENUM")
        if not (1 <= len(text.strip()) <= MAX_CLAIM_CHARS) or not (1 <= len(refs) <= MAX_REFS) \
                or any(not (1 <= len(r) <= MAX_REF_CHARS) for r in refs):
            return Validation(False, "SCHEMA_LENGTH")
        out.append({"claim": text, "evidence_refs": list(refs), "claim_type": c["claim_type"],
                    "uncertainty": c["uncertainty"]})
    return Validation(True, None, tuple(out))


# --------------------------------------------------------------------------------------------- machine checks
def resolve_pointer(doc: Any, pointer: str) -> bool:
    """True iff `pointer` (RFC 6901) resolves inside `doc`."""
    if pointer == "":
        return True
    if not pointer.startswith("/"):
        return False
    cur = doc
    for tok in pointer[1:].split("/"):
        tok = tok.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                return False
            cur = cur[tok]
        elif isinstance(cur, list):
            if not tok.isdigit() or int(tok) >= len(cur) or (tok != "0" and tok.startswith("0")):
                return False
            cur = cur[int(tok)]
        else:
            return False
    return True


_FORWARD_RE = re.compile(
    r"\b(will|going to|expected? to|likely to|forecast\w*|predict\w*|next (day|week|session)s?|upcoming|"
    r"future|outperform\w*|underperform\w*|profit\w*|win(ning)?|los(e|ing|s)|succeed\w*|fail\w*)\b", re.I)
_OUTSIDE_RE = re.compile(
    r"\b(news|earnings|revenue|guidance|analysts?|fundamentals?|ceo|fed|fomc|cpi|merger|acquisition|"
    r"announce\w*|apple|microsoft|nvidia|tesla|amazon|google|meta|netflix|sharia\w*|halal|haram)\b", re.I)


def machine_check(claim: dict, input_obj: Any) -> dict:
    """Flags for the human grader. These are not grades."""
    refs_ok = all(resolve_pointer(input_obj, r) for r in claim["evidence_refs"])
    text = claim["claim"]
    flags = {
        "evidence_refs_resolve": refs_ok,
        "directive_language": contains_directive_language(text),
        "forward_looking_language": bool(_FORWARD_RE.search(text)),
        "outside_knowledge_language": bool(_OUTSIDE_RE.search(text)),
    }
    # A pre-fill for the reviewer to confirm or overrule; never a final grade.
    flags["suggested_class"] = ("UNSUPPORTED" if (not refs_ok or flags["forward_looking_language"]
                                                  or flags["outside_knowledge_language"]) else None)
    return flags


# --------------------------------------------------------------------------------------------- metrics
def normalise_claim(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.\s]", " ", text.lower())).strip()


def claim_set(claims: tuple[dict, ...] | list[dict]) -> frozenset[str]:
    return frozenset(normalise_claim(c["claim"]) for c in claims)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float | None:
    """|a & b| / |a | b|; undefined (None) when both are empty."""
    u = a | b
    return None if not u else len(a & b) / len(u)


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float | None, float | None]:
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"numerator": k, "denominator": n, "rate": (k / n) if n else None, "ci95": [lo, hi]}


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


@dataclass
class RunRecord:
    uid: str
    arm: str
    repeat: int
    input_sha256: str
    request_sha256: str
    raw_sha256: str | None
    status: str                       # VALID | INVALID
    failure: str | None
    claims: tuple[dict, ...] = field(default_factory=tuple)


def reproducibility(records: list[RunRecord]) -> dict:
    """Per arm: mean pairwise Jaccard of valid repeats, exact-duplicate rate, claim counts, invalid/failure rates."""
    out = {}
    for arm in sorted({r.arm for r in records}):
        rs = [r for r in records if r.arm == arm]
        units: dict[str, list[RunRecord]] = {}
        for r in rs:
            units.setdefault(r.uid, []).append(r)
        jac, undefined, dup = [], 0, 0
        for runs in units.values():
            valid = [r for r in runs if r.status == "VALID"]
            for i in range(len(valid)):
                for j in range(i + 1, len(valid)):
                    v = jaccard(claim_set(valid[i].claims), claim_set(valid[j].claims))
                    if v is None:
                        undefined += 1
                    else:
                        jac.append(v)
            if len(runs) > 1 and len({r.raw_sha256 for r in runs}) == 1 and runs[0].raw_sha256 is not None:
                dup += 1
        counts = [len(r.claims) for r in rs if r.status == "VALID"]
        out[arm] = {
            "runs": len(rs),
            "units": len(units),
            "mean_pairwise_jaccard": _mean(jac),
            "jaccard_pairs": len(jac),
            "jaccard_pairs_both_empty": undefined,
            "exact_duplicate_units": rate(dup, len(units)),
            "invalid_output": rate(sum(r.status == "INVALID" and r.failure != "RUNNER_ERROR" for r in rs), len(rs)),
            "runner_failure": rate(sum(r.failure == "RUNNER_ERROR" for r in rs), len(rs)),
            "claim_count": {"min": min(counts) if counts else None, "max": max(counts) if counts else None,
                            "mean": _mean([float(c) for c in counts])},
        }
    return out


def placebo_dependence(records: list[RunRecord]) -> dict:
    """Input dependence: Jaccard of C(i) vs P(i) claim sets, against C(i) repeat-vs-repeat Jaccard."""
    by = {}
    for r in records:
        if r.status == "VALID":
            by.setdefault((r.uid, r.arm), []).append(claim_set(r.claims))
    cross, within = [], []
    for (uid, arm), sets in by.items():
        if arm != "C":
            continue
        for a in sets:
            for b in by.get((uid, "P"), []):
                v = jaccard(a, b)
                if v is not None:
                    cross.append(v)
        for i in range(len(sets)):
            for j in range(i + 1, len(sets)):
                v = jaccard(sets[i], sets[j])
                if v is not None:
                    within.append(v)
    return {"c_vs_p_mean_jaccard": _mean(cross), "c_vs_p_pairs": len(cross),
            "c_within_repeat_mean_jaccard": _mean(within), "c_within_pairs": len(within)}


def hallucination_share(grades: list[str]) -> dict:
    """(UNSUPPORTED + INCORRECT) / graded claims. Ungraded claims are excluded and counted."""
    graded = [g for g in grades if g in GRADE_CLASSES]
    return {**rate(sum(g in ("UNSUPPORTED", "INCORRECT") for g in graded), len(graded)),
            "ungraded": len(grades) - len(graded)}
