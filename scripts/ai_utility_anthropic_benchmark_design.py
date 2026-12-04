"""Anthropic-only model evaluation — DESIGN ONLY (owner selection 2026-12-04). Never calls any API.

Freezes a 12-call evaluation of `claude-fable-5-2` on the frozen RC3 12-signal C-arm material: same requests
(byte-identical, hash-pinned), same frozen RC3 evaluator and amendment 01 decision layer, unmodified. The only
change versus the RC3 design is the model/provider. Reuses the three-provider design module read-only (no-network
guard, frozen plan and refs, cost function, key redaction); that design and its files are not modified.

    python scripts/ai_utility_anthropic_benchmark_design.py design   # write-once
    python scripts/ai_utility_anthropic_benchmark_design.py verify   # rebuild in memory, compare bytes + hashes

Outputs: data/oos_cache/ai_utility_pilot/anthropic_only_benchmark_v1/
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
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


bm = _load("aubm_anth", "scripts/ai_utility_api_benchmark_design.py")
run, am, rc3 = bm.run, bm.am, bm.rc3

SCRIPT_REL = "scripts/ai_utility_anthropic_benchmark_design.py"
DESIGN_ID = "anthropic-only-benchmark-v1"
DIR_NAME = "anthropic_only_benchmark_v1"
VERIFIED_ON = "2026-12-04"
OUTPUTS = ("anthropic_model_verification.md", "anthropic_benchmark_plan.md", "anthropic_frozen_config.json",
           "anthropic_cost_estimate.json", "anthropic_privacy_review.md", "anthropic_runner_spec.md")

MODEL_ID = "claude-fable-5-2"
API_VERSION = "2026-10-21"
MAX_TOKENS = 16_000
EFFORT = "low"
TIMEOUT_S = 900
HARD_BUDGET_USD = 10.00
EXPECTED_OUTPUT_TOKENS = bm.EXPECTED_OUTPUT_TOKENS
KEY_ENV = "ANTHROPIC_API_KEY"

A = "https://platform.claude.com/docs/en"
SRC = {
    "models": f"{A}/about-claude/models/overview", "pricing": f"{A}/about-claude/pricing",
    "effort": f"{A}/build-with-claude/effort", "thinking": f"{A}/build-with-claude/thinking",
    "versioning": f"{A}/api/versioning", "messages": f"{A}/api/messages",
    "refusals": f"{A}/build-with-claude/refusals-and-fallback", "rate_limits": f"{A}/api/rate-limits",
    "retention": f"{A}/manage-claude/api-and-data-retention", "regions": f"{A}/api/supported-regions",
}

# Each fact: (statement, source key, status). VERIFIED = stated on the official page; PARTIAL = seen only in a
# summarised portion of a very long reference page (used only as "record if present", never relied on).
FACTS = [
    ("Exact API model ID `claude-fable-5-2`; every Claude model ID is a pinned snapshot; retirement not sooner "
     "than 2027-11-09.", "models", "VERIFIED"),
    ("Pricing $8 / MTok input, $40 / MTok output; Batch $4/$20; cache hits $0.20; no long-context surcharge; "
     "inference_geo 'us' = 1.1x (not used).", "pricing", "VERIFIED"),
    ("Context window 1M tokens; max output 128K tokens (synchronous Messages API).", "models", "VERIFIED"),
    ("Effort is `output_config.effort`; valid values low, medium, high, xhigh, max; 'Claude Fable 5.2 supports all "
     "five effort levels'; API default high. Effort affects all tokens incl. thinking; a behavioral signal, not a "
     "strict token budget.", "effort", "VERIFIED"),
    ("Thinking: omitting the field or sending {type:'adaptive'} gives adaptive thinking; `enabled`, "
     "`between_tools` and `disabled` return 400; thinking cannot be turned off; default display 'omitted'.",
     "thinking", "VERIFIED"),
    ("Thinking tokens are billed as output tokens even when not returned, and count toward max_tokens.",
     "thinking", "VERIFIED"),
    ("anthropic-version header: latest 2026-10-21. In 2026-10-21 temperature, top_p and top_k are removed and "
     "return 400 on every model. No seed parameter exists.", "versioning", "VERIFIED"),
    ("stop_reason values include end_turn, max_tokens, refusal, model_context_window_exceeded; usage carries "
     "input/output and cache token counts, service_tier, speed, inference_geo.", "messages", "PARTIAL"),
    ("A separate thinking-token usage field (output_tokens_details.thinking_tokens) is described only in a "
     "summarised part of the reference: recorded if present, never relied on.", "messages", "PARTIAL"),
    ("Refusal = normal response with stop_reason 'refusal'. Pre-output refusals are billed only for categories bio, "
     "frontier_llm, reasoning_extraction; mid-stream refusals bill input + output streamed. Server-side fallback "
     "is a beta enabled by sending `fallbacks` + a beta header; not sent here.", "refusals", "VERIFIED"),
    ("Rate limits for Fable 5.2 (own bucket): Start 4,000 RPM / 500K ITPM / 100K OTPM; new orgs may start in a "
     "lower Evaluation tier; monthly spend cap Start $500.", "rate_limits", "VERIFIED"),
    ("Covered Model: requires 30-day data retention (400 if the org/workspace lacks it); Legacy ZDR not available "
     "unless authorized; retained data never used for training without express permission; flagged content may "
     "be retained up to 2 years.", "retention", "VERIFIED"),
    ("Uzbekistan is on the supported-regions list.", "regions", "VERIFIED"),
]

REQUEST_TEMPLATE = {
    "method": "POST", "url": "https://api.anthropic.com/v1/messages",
    "headers": {"x-api-key": f"<${KEY_ENV}>", "anthropic-version": API_VERSION, "content-type": "application/json"},
    "body": {"model": MODEL_ID, "max_tokens": MAX_TOKENS, "output_config": {"effort": EFFORT},
             "messages": [{"role": "user", "content": "<frozen RC3 request text for the signal>"}]},
}
FORBIDDEN_BODY_KEYS = ("temperature", "top_p", "top_k", "seed", "thinking", "system", "tools", "tool_choice",
                       "fallbacks", "speed", "inference_geo", "cache_control", "stop_sequences", "metadata",
                       "service_tier", "container", "mcp_servers", "thread", "context_management")
FORBIDDEN_OUTPUT_CONFIG_KEYS = ("format", "task_budget")


def validate_request_template(t: dict) -> list[str]:
    """Errors in a request template: exact model, verified effort, no unsupported/identity-changing/extra-info
    parameters, the pinned API version, the frozen output cap."""
    err = []
    body, hdr = t.get("body", {}), t.get("headers", {})
    if body.get("model") != MODEL_ID:
        err.append(f"model must be {MODEL_ID!r}")
    if body.get("max_tokens") != MAX_TOKENS:
        err.append(f"max_tokens must be {MAX_TOKENS}")
    oc = body.get("output_config") or {}
    if oc.get("effort") not in ("low", "medium", "high", "xhigh", "max"):
        err.append("output_config.effort must be a documented level")
    elif oc.get("effort") != EFFORT:
        err.append(f"effort must be the frozen {EFFORT!r}")
    for k in FORBIDDEN_OUTPUT_CONFIG_KEYS:
        if k in oc:
            err.append(f"output_config.{k} is not allowed")
    for k in FORBIDDEN_BODY_KEYS:
        if k in body:
            err.append(f"body.{k} is not allowed")
    if set(body) != {"model", "max_tokens", "output_config", "messages"}:
        err.append(f"unexpected body keys {sorted(set(body) - {'model', 'max_tokens', 'output_config', 'messages'})}")
    msgs = body.get("messages")
    if not (isinstance(msgs, list) and len(msgs) == 1 and msgs[0].get("role") == "user"):
        err.append("exactly one user message")
    if hdr.get("anthropic-version") != API_VERSION:
        err.append(f"anthropic-version must be {API_VERSION}")
    if hdr.get("x-api-key") != f"<${KEY_ENV}>":
        err.append("x-api-key must be a placeholder resolved from the environment at run time")
    if not t.get("url", "").startswith("https://api.anthropic.com/"):
        err.append("first-party Claude API endpoint only")
    return err


# ------------------------------------------------------------------------------------------- identity (amendment 01 shape)
def frozen_identity(plan: list[dict]) -> dict:
    """Same field names as amendment 01's IDENTITY_FIELDS so its unmodified decide() applies."""
    fi = {"model_id": MODEL_ID, "model_digest": None,
          "options": {"max_tokens": MAX_TOKENS, "effort": EFFORT, "anthropic_version": API_VERSION},
          "think": "adaptive (always on; not configurable)", "output_json_schema_sha256": None,
          "n_calls": len(plan), "call_order": [p["signal_id"] for p in plan],
          "rc3_request_sha256": [p["request_sha256"] for p in plan], "retries": 0, "repairs": 0, "re_prompts": 0}
    assert set(fi) == set(am.IDENTITY_FIELDS), "identity fields drifted from amendment 01"
    return fi


# ------------------------------------------------------------------------------------------- extra evaluation (pure)
_NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")


def claim_support(cr: dict, raw_claim: dict, doc: dict) -> dict:
    """Addressing vs extraction, per numeric claim.
    contradiction: parsed, primary pointer valid with the claimed key, but the cited value != the stated value.
    unsupported:   no cited, resolving pointer holds any number stated in the claim."""
    nums = [float(x) for x in _NUM_RE.findall(cr["claim"])]
    cited_vals = [v for ok, v in (bm.resolve_pointer(doc, r) for r in raw_claim["evidence_refs"])
                  if ok and isinstance(v, (int, float)) and not isinstance(v, bool)]
    supported = any(abs(n - v) <= 1e-9 for n in nums for v in cited_vals)
    contradiction = (cr["kind"] == "PARSED" and cr["pointer_status"] == "OK" and cr["pointer_key"] == cr["field"]
                     and not cr["pointer_value_correct"])
    return {"supported": supported, "contradiction": contradiction}


def extra_metrics(raw: str | None, doc: dict) -> dict:
    """Additional, report-only metrics for one response (frozen evaluator untouched)."""
    v = ev.validate_output(raw)
    res = rc3.evaluate_response(raw, doc)
    g = bm.grounding(raw, doc)
    numeric = [(cr, c) for cr, c in zip(res["claims"], v.claims) if cr["kind"] != "NON_NUMERIC"]
    sup = [claim_support(cr, c, doc) for cr, c in numeric]
    return {"response_valid": v.ok, "schema_failure": v.failure, **g,
            "numeric_claims": len(numeric), "unsupported_numeric_claims": sum(not s["supported"] for s in sup),
            "contradicting_claims": sum(s["contradiction"] for s in sup)}


# ------------------------------------------------------------------------------------------- cost
def cost_estimate(plan: list[dict]) -> dict:
    price = bm.PROVIDERS["anthropic"]["pricing_usd_per_mtok"]
    toks, ratio = bm.token_estimates(plan)
    per = []
    for t in toks:
        per.append({"signal_id": t["signal_id"], "request_sha256": t["request_sha256"],
                    "expected_input_tokens": t["expected_input_tokens_claude"],
                    "upper_input_tokens": t["upper_input_tokens"],
                    "expected_usd": round(bm.cost_usd(t["expected_input_tokens_claude"], EXPECTED_OUTPUT_TOKENS,
                                                      price), 6),
                    "upper_usd": round(bm.cost_usd(t["upper_input_tokens"], MAX_TOKENS, price), 6)})
    upper = sum(p["upper_usd"] for p in per)
    expected = sum(p["expected_usd"] for p in per)
    status = "WITHIN_BUDGET" if upper <= HARD_BUDGET_USD else "EXCEEDS_BUDGET"
    return {
        "currency": "USD", "model": MODEL_ID, "pricing_verified_on": VERIFIED_ON,
        "prices_usd_per_mtok": {"input": price["input"], "output": price["output"]},
        "billing_mode": "standard synchronous Messages API; no batch, no fast mode, no caching, global geo (1.0x)",
        "assumptions": {
            "input_upper": "request UTF-8 bytes + 200 framing tokens (byte-level tokenizer upper bound)",
            "input_expected": f"bytes / {ratio:.4f} (Qwen3 bytes/token, 5 logged calls) + 200, x1.3 for the "
                              "Claude 4.7+ tokenizer",
            "output_expected": f"{EXPECTED_OUTPUT_TOKENS} tokens/call incl. thinking (assumption)",
            "output_upper": f"{MAX_TOKENS} tokens/call = max_tokens, which includes thinking tokens",
            "thinking_billing": "billed as output tokens, even though thinking text is omitted",
            "additional_charges": "none: no tools (no web search fees), no code execution, no batch, no data "
                                  "residency multiplier, no fallback requests; billed refusals are charged like "
                                  "normal requests and are inside the upper bound",
        },
        "per_call": per, "expected_total_usd": round(expected, 4), "upper_total_usd": round(upper, 4),
        "max_upper_per_call_usd": round(max(p["upper_usd"] for p in per), 4),
        "hard_budget_usd": HARD_BUDGET_USD, "budget_status": status,
    }


def guard_allows(spent_usd: float, next_upper_usd: float, budget: float = HARD_BUDGET_USD) -> bool:
    """Pre-call cost guard: a call is sent only if even its worst case keeps total spend within the budget."""
    if spent_usd < 0 or next_upper_usd < 0:
        raise ValueError("costs must be >= 0")
    return spent_usd + next_upper_usd <= budget + 1e-12


# ------------------------------------------------------------------------------------------- build
def design_dir() -> Path:
    return rc3.OUT_ROOT / DIR_NAME


def prior_design_hashes() -> dict:
    d = bm.design_dir()
    missing = [n for n in bm.OUTPUTS if not (d / n).is_file()]
    if missing:
        raise SystemExit(f"STOP: three-provider design files missing {missing}")
    return {f"{bm.DIR_NAME}/{n}": bm._sha((d / n).read_bytes()) for n in bm.OUTPUTS} | \
        {bm.SCRIPT_REL: bm._sha((ROOT / bm.SCRIPT_REL).read_bytes())}


def build() -> dict[str, str]:
    with bm.no_network():
        refs = bm.frozen_refs() | prior_design_hashes()
        plan, cfg, checks = bm.frozen_plan()
        costs = cost_estimate(plan)
    tmpl_err = validate_request_template(REQUEST_TEMPLATE)
    if tmpl_err:
        raise SystemExit(f"STOP: request template invalid {tmpl_err}")
    blockers = []
    if costs["budget_status"] != "WITHIN_BUDGET":
        blockers.append(f"conservative upper bound ${costs['upper_total_usd']} exceeds the ${HARD_BUDGET_USD} "
                        "budget; budget not raised (owner decision)")
    unverified = [f for f in FACTS if f[2] not in ("VERIFIED", "PARTIAL")]
    if unverified:
        blockers.append(f"unverified required facts {unverified}")
    status = "DESIGN_BLOCKED" if blockers else "DESIGN_READY"
    fi = frozen_identity(plan)
    config = {
        "design_id": DESIGN_ID, "status": status, "blockers": blockers, "run_authorized": False,
        "verified_on": VERIFIED_ON, "design_script": SCRIPT_REL,
        "model": {"provider": "anthropic", "model_id": MODEL_ID, "endpoint": REQUEST_TEMPLATE["url"],
                  "api_version": API_VERSION, "nondeterministic": True,
                  "samples_per_signal": 1},
        "request_template": REQUEST_TEMPLATE,
        "forbidden_body_keys": list(FORBIDDEN_BODY_KEYS),
        "client": {"timeout_s": TIMEOUT_S, "sdk_max_retries": 0, "stream": False, "batch": False},
        "selection": {"source": "rc3_confirmation_design/rc3_selection.json (frozen, re-derived, hash-checked)",
                      "signal_ids": [p["signal_id"] for p in plan], "uids": [p["uid"] for p in plan],
                      "c_input_sha256": [p["c_input_sha256"] for p in plan],
                      "rc3_request_sha256": [p["request_sha256"] for p in plan],
                      "rc3_instruction_sha256": cfg["instruction"]["rc3_sha256"]},
        "calls": {"planned": 12, "sequential": True, "order": [p["signal_id"] for p in plan], "retries": 0,
                  "repairs": 0, "re_prompts": 0},
        "frozen_identity": fi,
        "identity_validation": {"response.model": f"must equal {MODEL_ID!r} exactly",
                                "content": "no 'fallback' block", "usage.speed": "standard if present",
                                "usage.service_tier": "standard if present",
                                "usage.iterations": "no 'fallback_message' entry if present",
                                "on_mismatch": "VOID (amendment 01 identity drift)"},
        "response_parsing": {"text": "concatenate `text` content blocks in order; ignore `thinking` blocks (empty, "
                                     "display omitted); no stripping, no fence removal, no repair",
                             "validation": "backtest/ai_utility_eval.validate_output (frozen, strict)",
                             "stop_reason_handling": "end_turn -> evaluate; max_tokens/refusal/other -> recorded "
                                                     "as INVALID with its stop_reason, contributes no claims, not "
                                                     "retried"},
        "evaluation": {
            "evaluator": {"script": rc3.SCRIPT_REL, "sha256": cfg["evaluator"]["sha256"]},
            "decision_layer": {"script": am.SCRIPT_REL, "function": "decide", "primary": am.PRIMARY,
                               "safety": am.SAFETY, "min_parsed": am.MIN_PARSED,
                               "precedence": "NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS"},
            "primary": "t_pointer_consistency", "safety": "invalid_pointer_rate",
            "secondary_report_only": ["t_value_accuracy", "pointer_value_accuracy"],
            "diagnostics": ["parse_failure_rate", "strict_t_pointer_consistency", "per_signal_metrics",
                            "offset_class", "pointer_status"],
            "additional_report_only": ["evidence_grounding (refs and fully grounded claims, RFC 6901)",
                                       "unsupported_numeric_claims", "contradicting_claims", "response_validity",
                                       "latency_s", "input_tokens", "output_tokens",
                                       "thinking_tokens (only if reported separately)", "cost_usd per signal/total"],
            "separation": "addressing (t_pointer_consistency, invalid_pointer_rate) is reported apart from numeric "
                          "extraction (t_value_accuracy, pointer_value_accuracy, contradictions); a PASS is about "
                          "addressing only and is not evidence of trading utility",
            "not_pooled_with": ["Qwen3 pilot runs", "RC3 VOID run", "three-provider design"],
        },
        "budget": {"hard_budget_usd": HARD_BUDGET_USD, "upper_total_usd": costs["upper_total_usd"],
                   "status": costs["budget_status"],
                   "guard": "before each call: spent_usd (from billed usage of earlier responses at the frozen "
                            "prices) + upper cost of this call (its frozen upper input tokens + max_tokens) <= "
                            "budget, else stop; remaining calls are not sent and the run is VOID"},
        "security": {"api_key_env": KEY_ENV, "rules": "key read from the environment at call time only; never "
                     "printed, logged, or written to any file; all logged strings pass redact()"},
        "frozen_refs_sha256": refs,
        "frozen_rc3_preflight": {k: checks[k] for k in run.STATIC_KEYS},
        "protected_sha256": rc3.protected_hashes(),
    }
    return {
        "anthropic_frozen_config.json": bm._json(config),
        "anthropic_cost_estimate.json": bm._json(costs),
        "anthropic_model_verification.md": verification_md(),
        "anthropic_benchmark_plan.md": plan_md(config, costs),
        "anthropic_privacy_review.md": privacy_md(),
        "anthropic_runner_spec.md": runner_spec_md(config),
    }


def verification_md() -> str:
    L = [f"# Anthropic model verification — `{MODEL_ID}` ({VERIFIED_ON})", "",
         "Official Anthropic documentation only. PARTIAL = seen only in a summarised part of a very long reference "
         "page; such facts are recorded if present at run time and never relied on.", "",
         "| # | Fact | Status | Source |", "|---|---|---|---|"]
    for i, (fact, src, st) in enumerate(FACTS, 1):
        L.append(f"| {i} | {fact} | {st} | {SRC[src]} |")
    L += ["", "## Frozen request", "", "```json", json.dumps(REQUEST_TEMPLATE, indent=1), "```", "",
          "Not sent: " + ", ".join(f"`{k}`" for k in FORBIDDEN_BODY_KEYS) + ". `thinking` is omitted because "
          "adaptive thinking is the only accepted mode (omitting it is equivalent).", "",
          "## Not equivalent to earlier settings", "",
          "- Nondeterministic: no temperature or seed exists for this model; each signal is evaluated on ONE sample.",
          "- Thinking is always on; effort 'low' is Anthropic's own scale and is not equivalent to Qwen3 think=false "
          "or to any OpenAI reasoning effort.",
          "- Different tokenizer from Qwen3: token counts are not comparable across models.", ""]
    return "\n".join(L)


def plan_md(config: dict, costs: dict) -> str:
    s = config["selection"]
    L = [f"# Anthropic-only evaluation plan (`{DESIGN_ID}`)", "",
         f"**Status: {config['status']}** — run_authorized = false. No API call is made by this design.", "",
         "## Question", "",
         f"Can `{MODEL_ID}` correctly address (t -> index) and extract numeric evidence from the frozen C-arm "
         "market data, under exactly the frozen RC3 task?", "",
         "## Scope (frozen)", "",
         f"- 12 signals: {', '.join(s['signal_ids'])} — the frozen RC3 selection (re-derived and hash-checked).",
         "- One request per signal, 12 calls, sequential; no retries, repairs or re-prompts.",
         "- Request = the frozen RC3 request, byte-identical (12 SHA-256 pinned): RC3 corrected addressing "
         "instruction + original C payload. Original task semantics, 12-claim limit, evidence requirements and "
         "output schema (stated in the prompt) unchanged. No tools, no new data.",
         "- Only change versus RC3: the model/provider.", "",
         "## Settings", "",
         f"- Model `{MODEL_ID}`, Messages API, anthropic-version `{API_VERSION}`, max_tokens {MAX_TOKENS} "
         f"(thinking included), output_config.effort `{EFFORT}`, thinking omitted (adaptive, always on), no "
         f"temperature/top_p/top_k/seed (rejected or nonexistent), no fallbacks, standard speed, global geo, "
         f"no caching, client timeout {TIMEOUT_S}s, SDK retries 0.",
         "- Nondeterministic, one sample per signal. Effort 'low' is not equivalent to Qwen3 or OpenAI settings.", "",
         "## Evaluation (frozen RC3 evaluator + amendment 01, unmodified)", "",
         "| Role | Metric | Rule |", "|---|---|---|",
         "| Primary | t_pointer_consistency | >= 0.90 |", "| Safety | invalid_pointer_rate | <= 0.05 |",
         "| Secondary (report only) | t_value_accuracy, pointer_value_accuracy | — |",
         "| Diagnostics | parse_failure_rate, strict consistency, per-signal metrics, offset classes | — |",
         "| Additional (report only) | evidence grounding, unsupported numeric claims, claim/evidence "
         "contradictions, response validity, latency, tokens, cost per signal and total | — |", "",
         f"- Fewer than {am.MIN_PARSED} parsed numeric claims -> INCONCLUSIVE; identity or settings drift, "
         "missing calls or a budget stop -> VOID. Precedence NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS.",
         "- Addressing (primary/safety) is reported separately from numeric extraction (secondary, "
         "contradictions). A PASS means correct addressing on these 12 signals only — not trading utility.",
         "- Not pooled with Qwen3, the RC3 VOID run, or the three-provider design. Human grading and utility "
         "evaluation are separate later stages.", "",
         "## Cost", "",
         f"- Expected: ${costs['expected_total_usd']:.2f}; conservative upper: ${costs['upper_total_usd']:.2f} "
         f"(max ${costs['max_upper_per_call_usd']:.4f}/call); **hard budget ${HARD_BUDGET_USD:.2f} — "
         f"{costs['budget_status']}**.",
         f"- Guard: {config['budget']['guard']}.", "",
         "## Next", "", "Owner review, then a separate authorization for the 12-call run.", ""]
    return "\n".join(L)


def privacy_md() -> str:
    return "\n".join([
        f"# Anthropic privacy and retention review ({VERIFIED_ON})", "",
        "Source: " + SRC["retention"], "",
        "- **Training:** retained data is never used for model training without the customer's express permission.",
        "- **Retention:** Claude Fable 5.2 is a Covered Model and requires 30-day data retention; requests from an "
        "org/workspace without it return 400. Legacy zero data retention is not available for it unless expressly "
        "authorized by Anthropic.",
        "- **Flagged content:** regardless of arrangement, data flagged by trust-and-safety systems or required by "
        "law may be retained; flagged inputs and outputs up to 2 years.",
        "- **Features used:** plain Messages API only. Not used: Batch API (29-day storage), Files API, code "
        "execution, web tools, message threads, Managed Agents.",
        "- **What leaves the machine:** the frozen RC3 instruction and 12 rebased C payloads (index-rebased "
        "prices, rebased volume, relative t). No tickers, dates, identities, model outputs, grades or keys.", "",
        "## API key", "",
        f"- Supplied only via the `{KEY_ENV}` environment variable at run time.",
        "- Never printed, never written to source, configs, logs or reports; every logged string passes redact().",
        "- The design and its tests never read the key value.", "",
        "## Account", "",
        "- No account creation, purchase or credit top-up was done or is part of this design. Note: the Claude API "
        "has no free tier (minimum credit purchase $5) — an owner action outside this design.", ""])


def runner_spec_md(config: dict) -> str:
    return "\n".join([
        f"# Future runner specification — `{DESIGN_ID}`", "",
        "Specification only. No runner is implemented or executed by this design. A runner needs a separate, "
        "reviewed change and the owner's explicit authorization.", "",
        "## Start", "",
        "1. Run ID `anthropic-run_<UTC yyyymmddThhmmssZ>`; output dir `anthropic_only_benchmark_v1/runs/<run_id>/`; "
        "refuse if `runs/` already holds a run (authorization covers one run).",
        "2. Take an exclusive OS-enforced run lock (same mechanism as the RC3 runner, "
        "`ai_utility_pilot_full.runner_locks`); refuse if held.",
        "3. Preflight (no network until all pass): rebuild this design in memory and require byte equality with "
        "the six files; re-derive the 12 frozen requests and require the 12 pinned SHA-256; protected originals "
        "and frozen refs unchanged; request template passes validation; key present in the environment "
        "(presence only); budget status WITHIN_BUDGET.", "",
        "## Each call (S01..S12, in order, once)", "",
        "1. Re-hash the request; abort if it differs from the frozen hash.",
        "2. Cost guard: `spent_usd + upper_usd(call) <= 10.00`, else stop; remaining calls are not sent.",
        "3. Write an `IN_FLIGHT` marker row (call index, signal, request hash, UTC) to the append-only, fsync'd, "
        "self-verifying call log before sending.",
        "4. Send exactly the frozen template body; SDK `max_retries=0`, timeout 900 s, non-streaming.",
        "5. On any response or error: write the raw response text once (exclusive create) to "
        "`raw_responses/<signal>.txt`, then a `DONE` row with: request/response SHA-256, request-id, returned "
        "model, stop_reason, usage (input, output, cache, service_tier, speed, thinking tokens if present), "
        "latency, cost at frozen prices, identity check, error class/message (redacted). No retry.", "",
        "## Interruption", "",
        "- An `IN_FLIGHT` row without its `DONE` row = interrupted call (possibly billed). The runner never resumes, "
        "retries or re-sends it; the run is VOID and is finalized read-only, as RC3's VOID run was.", "",
        "## After 12 calls", "",
        "- Evaluate offline with the frozen evaluator and amendment 01 `decide()` against `frozen_identity` in "
        "`anthropic_frozen_config.json`; write evaluation, integrity report and final report write-once; verify "
        "that frozen inputs, previous runs and both earlier designs are byte-unchanged.", "",
        "## Never", "",
        "- Modify frozen inputs, earlier runs or designs; change thresholds after seeing results; print or persist "
        "the API key; send tools, temperature, seed, fallbacks or structured-output parameters.", ""])


def write_design() -> None:
    out = design_dir()
    files = build()
    if out.exists():
        sys.exit(f"STOP: {out} exists; design is write-once (use verify)")
    out.mkdir(parents=True)
    for n in OUTPUTS:
        with (out / n).open("x", encoding="utf-8", newline="\n") as f:
            f.write(files[n])
    cfg = json.loads(files["anthropic_frozen_config.json"])
    print(f"[anthropic-bench] {cfg['status']} -> {out}")
    for n in OUTPUTS:
        print(f"  {n} {bm._sha((out / n).read_bytes())}")


# Entries that may exist next to the six design files without being part of the design. Exact names, directories
# only: `runs/` holds runtime output of the runner (anthropic_runner_spec.md: anthropic_only_benchmark_v1/runs/),
# `amendment_01/` holds the versioned amendment, which is verified by its own script. Anything else is flagged.
NON_DESIGN_DIRS = ("runs", "amendment_01")


def unexpected_entries(out: Path) -> list[str]:
    """Entries of the design dir that are neither design files nor an allowed non-design directory."""
    if not out.is_dir():
        return ["<missing dir>"]
    bad = []
    for p in sorted(out.iterdir(), key=lambda q: q.name):
        if p.name in OUTPUTS and p.is_file():
            continue
        if p.name in NON_DESIGN_DIRS and p.is_dir() and not p.is_symlink():
            continue
        bad.append(p.name + ("/" if p.is_dir() else ""))
    return bad


def verify() -> None:
    out = design_dir()
    files = build()
    same = {n: (out / n).is_file() and (out / n).read_text(encoding="utf-8") == files[n] for n in OUTPUTS}
    cfg = json.loads(files["anthropic_frozen_config.json"])
    prot_ok = rc3.protected_hashes() == cfg["protected_sha256"]
    extra = unexpected_entries(out)
    print(f"artifacts_match={all(same.values())} {[n for n, v in same.items() if not v]} protected_ok={prot_ok} "
          f"extra={extra} status={cfg['status']}")
    if not (all(same.values()) and prot_ok and not extra):
        sys.exit(1)


def main() -> None:
    ap = argparse.ArgumentParser(description="Anthropic-only evaluation design (no API calls)")
    ap.add_argument("command", choices=("design", "verify"))
    (write_design if ap.parse_args().command == "design" else verify)()


if __name__ == "__main__":
    main()
