"""OpenAI-only evaluation design (`openai-only-benchmark-v1`) for `gpt-6.2-astra` — design only, no API calls.

Same scientific question and frozen material as the Anthropic-only design (which is blocked by an account-level
restriction and stays unchanged): the 12 frozen RC3 signals S01..S12, the byte-identical frozen RC3 requests
(RC3 addressing instruction + original C payload), one request per signal, the frozen RC3 evaluator and amendment 01
decide() with unchanged thresholds, and a $10 hard budget. Only the provider/model changes.

Offline and write-once; every build runs inside bm.no_network(). Never reads an API key value.

    python scripts/ai_utility_openai_benchmark_design.py build    # write the 6 files once
    python scripts/ai_utility_openai_benchmark_design.py verify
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


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ab = _load("auab_oai", "scripts/ai_utility_anthropic_benchmark_design.py")   # read-only reuse
bm, run, am, rc3 = ab.bm, ab.run, ab.am, ab.rc3

SCRIPT_REL = "scripts/ai_utility_openai_benchmark_design.py"
DESIGN_ID = "openai-only-benchmark-v1"
DIR_NAME = "openai_only_benchmark_v1"
VERIFIED_ON = "2026-12-04"
OUTPUTS = ("openai_model_verification.md", "openai_benchmark_plan.md", "openai_frozen_config.json",
           "openai_cost_estimate.json", "openai_privacy_review.md", "openai_runner_spec.md")
NON_DESIGN_DIRS = ("runs",)

MODEL_ID = "gpt-6.2-astra"
MAX_OUTPUT_TOKENS = 16_000          # same cap as the Anthropic design; includes reasoning tokens (see FACTS)
EFFORT = "low"
TIMEOUT_S = 900
HARD_BUDGET_USD = 10.00
EXPECTED_OUTPUT_TOKENS = bm.EXPECTED_OUTPUT_TOKENS
KEY_ENV = "OPENAI_API_KEY"
PRICE = bm.PROVIDERS["openai"]["pricing_usd_per_mtok"]
# Pre-registered identity rule (the docs do not state what `response.model` returns): the bare ID, or a dated
# snapshot of exactly this model; the SAME value on every call.
RETURNED_MODEL_RE = r"^gpt-6\.2-astra(-\d{4}-\d{2}-\d{2})?$"

O = "https://developers.openai.com/api/docs"
SRC = {"model": f"{O}/models/gpt-6.2-astra", "reasoning": f"{O}/guides/reasoning", "pricing": f"{O}/pricing",
       "structured": f"{O}/guides/structured-outputs", "background": f"{O}/guides/background",
       "data": f"{O}/guides/your-data", "countries": f"{O}/supported-countries"}

# (fact, source, status). VERIFIED = verbatim on an official page; EXAMPLE_ONLY = shown in official example code
# for this model but not stated as a rule; NOT_STATED = absent from the pages read (handled by a runtime rule);
# CARRIED = verified earlier today in the three-provider design (api_model_benchmark_design_v1).
FACTS = [
    ("Model ID `gpt-6.2-astra`; the only ID listed; no dated snapshots or aliases listed", "model", "VERIFIED"),
    ("Endpoints: Responses `v1/responses` supported (also Chat Completions, Batch)", "model", "VERIFIED"),
    ("Context 1,050,000; max input 922,000; max output 128,000 tokens; knowledge cutoff 2026-05-18", "model",
     "VERIFIED"),
    ("Reasoning model; `reasoning.effort='none'` is rejected (HTTP 400)", "reasoning", "VERIFIED"),
    ("Effort values are model-dependent (none|minimal|low|medium|high|xhigh|max); the model page lists no subset "
     "and no default", "reasoning", "VERIFIED"),
    ("`reasoning: {effort: 'low'}` with `gpt-6.2-astra` appears in the official reasoning-guide example code",
     "reasoning", "EXAMPLE_ONLY"),
    ("`max_output_tokens` limits all generated tokens incl. reasoning and non-visible formatting tokens", "reasoning",
     "VERIFIED"),
    ("OpenAI recommends reserving >= 25,000 tokens for reasoning + output when experimenting", "reasoning",
     "VERIFIED"),
    ("Usage: input_tokens, input_tokens_details.cached_tokens, output_tokens, output_tokens_details."
     "reasoning_tokens, total_tokens", "reasoning", "VERIFIED"),
    ("Reasoning tokens are billed as output tokens; hitting max_output_tokens can cost input + reasoning tokens "
     "with no visible output", "reasoning", "VERIFIED"),
    ("Truncation: status 'incomplete' with incomplete_details.reason 'max_output_tokens'; a content-filter "
     "interruption reason also exists", "reasoning", "VERIFIED"),
    ("Output items: 'reasoning' items and 'message' items whose content holds 'output_text' parts", "reasoning",
     "VERIFIED"),
    ("Refusals: models may refuse; the response carries a refusal instead of normal output", "structured",
     "VERIFIED"),
    ("Structured Outputs are opt-in via text.format json_schema; the default text format is not stated verbatim",
     "structured", "VERIFIED"),
    ("What `response.model` returns (bare ID vs snapshot ID)", "model", "NOT_STATED"),
    ("temperature / top_p / seed support for this model", "model", "NOT_STATED"),
    ("Client request timeouts and billing of interrupted/failed requests", "background", "NOT_STATED"),
    ("Background mode stores response data even with store=false (not used here)", "background", "VERIFIED"),
    ("Standard price per MTok: input $8.00, cached input $0.40, output $40.00; >272K input tokens: input $16, "
     "output $60 for the full request", "pricing", "VERIFIED"),
    ("Fast (formerly Priority) and Ultrafast tiers cost more; data-residency endpoints +10%; none used here",
     "pricing", "VERIFIED"),
    ("Rate limits by usage tier: Build 5,000 RPM / 1M TPM (the lowest listed)", "model", "VERIFIED"),
    ("Usage tier / organisation verification / prepaid-credit requirement for access", "model", "NOT_STATED"),
    ("API data not used for training unless opted in; abuse-monitoring logs up to 30 days; Responses application "
     "state kept 30 days when stored", "data", "CARRIED"),
    ("Uzbekistan is on the supported-countries list", "countries", "CARRIED"),
]
REQUIRED = {0, 1, 3, 6, 8, 9, 10, 11, 18}          # indexes of facts the design cannot run without

REQUEST_TEMPLATE = {
    "method": "POST", "url": "https://api.openai.com/v1/responses",
    "headers": {"authorization": f"Bearer <${KEY_ENV}>", "content-type": "application/json"},
    "body": {"model": MODEL_ID, "input": [{"role": "user", "content": "<frozen RC3 request text for the signal>"}],
             "max_output_tokens": MAX_OUTPUT_TOKENS, "reasoning": {"effort": EFFORT}, "store": False},
}
FORBIDDEN_BODY_KEYS = ("temperature", "top_p", "seed", "tools", "tool_choice", "text", "instructions", "background",
                       "service_tier", "stream", "truncation", "previous_response_id", "conversation", "include",
                       "prompt", "metadata", "parallel_tool_calls", "max_tool_calls", "prompt_cache_key")


def validate_request_template(t: dict) -> list[str]:
    err = []
    b = t.get("body", {})
    if t.get("url") != "https://api.openai.com/v1/responses" or t.get("method") != "POST":
        err.append("endpoint must be POST https://api.openai.com/v1/responses")
    if set(b) != {"model", "input", "max_output_tokens", "reasoning", "store"}:
        err.append(f"body keys must be exactly model,input,max_output_tokens,reasoning,store (got {sorted(b)})")
    for k in FORBIDDEN_BODY_KEYS:
        if k in b:
            err.append(f"forbidden body key {k!r}")
    if b.get("model") != MODEL_ID:
        err.append("model must be exactly gpt-6.2-astra")
    if b.get("reasoning") != {"effort": EFFORT}:
        err.append("reasoning must be exactly {'effort': 'low'}")
    if b.get("max_output_tokens") != MAX_OUTPUT_TOKENS:
        err.append("max_output_tokens must be 16000")
    if b.get("store") is not False:
        err.append("store must be false")
    inp = b.get("input")
    if not (isinstance(inp, list) and len(inp) == 1 and set(inp[0]) == {"role", "content"} and
            inp[0]["role"] == "user"):
        err.append("input must be exactly one user message")
    h = t.get("headers", {})
    if set(h) != {"authorization", "content-type"} or h.get("authorization") != f"Bearer <${KEY_ENV}>":
        err.append("headers must be authorization (placeholder only) and content-type")
    return err


def returned_model_ok(values: list[str]) -> bool:
    """Pre-registered identity rule for `response.model` across all calls."""
    return bool(values) and len(set(values)) == 1 and re.match(RETURNED_MODEL_RE, values[0]) is not None


def frozen_identity(plan: list[dict]) -> dict:
    """Amendment 01 IDENTITY_FIELDS, so its unmodified decide() applies."""
    fi = {"model_id": MODEL_ID, "model_digest": None,
          "options": {"max_output_tokens": MAX_OUTPUT_TOKENS, "reasoning_effort": EFFORT, "store": False,
                      "api": "responses"},
          "think": "reasoning model (effort 'low'; reasoning cannot be disabled)", "output_json_schema_sha256": None,
          "n_calls": len(plan), "call_order": [p["signal_id"] for p in plan],
          "rc3_request_sha256": [p["request_sha256"] for p in plan], "retries": 0, "repairs": 0, "re_prompts": 0}
    assert set(fi) == set(am.IDENTITY_FIELDS), "identity fields drifted from amendment 01"
    return fi


def cost_estimate(plan: list[dict]) -> dict:
    toks, ratio = bm.token_estimates(plan)
    per = []
    for t in toks:
        if t["upper_input_tokens"] > PRICE["long_context_threshold_input_tokens"]:
            raise SystemExit("STOP: a request would cross the long-context price threshold")
        per.append({"signal_id": t["signal_id"], "request_sha256": t["request_sha256"],
                    "expected_input_tokens": t["expected_input_tokens"],
                    "upper_input_tokens": t["upper_input_tokens"],
                    "expected_usd": round(bm.cost_usd(t["expected_input_tokens"], EXPECTED_OUTPUT_TOKENS, PRICE), 6),
                    "upper_usd": round(bm.cost_usd(t["upper_input_tokens"], MAX_OUTPUT_TOKENS, PRICE), 6)})
    upper = sum(p["upper_usd"] for p in per)
    expected = sum(p["expected_usd"] for p in per)
    return {
        "currency": "USD", "model": MODEL_ID, "pricing_verified_on": VERIFIED_ON,
        "prices_usd_per_mtok": {"input": PRICE["input"], "output": PRICE["output"]},
        "billing_mode": "Standard synchronous Responses API; no batch, no background/flex discount windows, no "
                        "Fast/Ultrafast, no data-residency endpoint, no prompt caching",
        "assumptions": {
            "input_upper": "request UTF-8 bytes + 200 framing tokens (cannot exceed one token per byte)",
            "input_expected": f"bytes / {ratio:.4f} (Qwen3 bytes/token, 5 logged calls) + 200",
            "output_expected": f"{EXPECTED_OUTPUT_TOKENS} tokens/call incl. reasoning (assumption)",
            "output_upper": f"{MAX_OUTPUT_TOKENS} tokens/call = max_output_tokens, which includes reasoning",
            "long_context": "every request is far below 272K input tokens, so the short-context price applies",
            "cached_input": "ignored in the upper bound (would only lower cost)",
        },
        "per_call": per, "expected_total_usd": round(expected, 4), "upper_total_usd": round(upper, 4),
        "max_upper_per_call_usd": round(max(p["upper_usd"] for p in per), 4),
        "input_tokens_upper_total": sum(p["upper_input_tokens"] for p in per),
        "hard_budget_usd": HARD_BUDGET_USD,
        "budget_status": "WITHIN_BUDGET" if upper <= HARD_BUDGET_USD else "EXCEEDS_BUDGET",
    }


guard_allows = ab.guard_allows
extra_metrics = ab.extra_metrics


def design_dir() -> Path:
    return rc3.OUT_ROOT / DIR_NAME


def prior_design_hashes() -> dict:
    out = dict(ab.prior_design_hashes())
    d = ab.design_dir()
    missing = [n for n in ab.OUTPUTS if not (d / n).is_file()]
    if missing:
        raise SystemExit(f"STOP: Anthropic design files missing {missing}")
    out |= {f"{ab.DIR_NAME}/{n}": bm._sha((d / n).read_bytes()) for n in ab.OUTPUTS}
    amd = d / "amendment_01"
    if amd.is_dir():
        out |= {f"{ab.DIR_NAME}/amendment_01/{p.name}": bm._sha(p.read_bytes()) for p in sorted(amd.iterdir())}
    return out


def build() -> dict[str, str]:
    with bm.no_network():
        refs = bm.frozen_refs() | prior_design_hashes()
        plan, cfg, checks = bm.frozen_plan()
        costs = cost_estimate(plan)
        protected = rc3.protected_hashes()
    tmpl_err = validate_request_template(REQUEST_TEMPLATE)
    if tmpl_err:
        raise SystemExit(f"STOP: request template invalid {tmpl_err}")
    blockers = []
    if costs["budget_status"] != "WITHIN_BUDGET":
        blockers.append(f"upper bound ${costs['upper_total_usd']} exceeds the ${HARD_BUDGET_USD} budget")
    bad = [FACTS[i][0] for i in sorted(REQUIRED) if FACTS[i][2] != "VERIFIED"]
    if bad:
        blockers.append(f"required facts not verified: {bad}")
    status = "OPENAI_DESIGN_READY" if not blockers else "BLOCKED"
    fi = frozen_identity(plan)
    config = {
        "design_id": DESIGN_ID, "status": status, "blockers": blockers, "run_authorized": False,
        "verified_on": VERIFIED_ON, "design_script": SCRIPT_REL,
        "context": "replaces the Anthropic-only design for execution because the owner's Anthropic account is "
                   "blocked by an account-level restriction; the Anthropic design and its amendment are unchanged",
        "model": {"provider": "openai", "model_id": MODEL_ID, "endpoint": REQUEST_TEMPLATE["url"],
                  "api": "responses", "nondeterministic": True, "samples_per_signal": 1},
        "request_template": REQUEST_TEMPLATE, "forbidden_body_keys": list(FORBIDDEN_BODY_KEYS),
        "client": {"timeout_s": TIMEOUT_S, "max_retries": 0, "follow_redirects": False, "stream": False,
                   "background": False, "batch": False},
        "selection": {"source": "rc3_confirmation_design/rc3_selection.json (frozen, re-derived, hash-checked)",
                      "signal_ids": [p["signal_id"] for p in plan], "uids": [p["uid"] for p in plan],
                      "c_input_sha256": [p["c_input_sha256"] for p in plan],
                      "rc3_request_sha256": [p["request_sha256"] for p in plan],
                      "rc3_instruction_sha256": cfg["instruction"]["rc3_sha256"]},
        "calls": {"planned": 12, "sequential": True, "order": [p["signal_id"] for p in plan], "retries": 0,
                  "repairs": 0, "re_prompts": 0},
        "frozen_identity": fi,
        "identity_validation": {
            "response.model": f"matches {RETURNED_MODEL_RE} and is identical on every call",
            "response.service_tier": "if present, must not be fast/priority/ultrafast/flex",
            "request_echo": "response.reasoning.effort, if present, must equal 'low'; response.max_output_tokens, "
                            "if present, must equal 16000",
            "on_mismatch": "VOID (amendment 01 identity drift)",
            "early_stop": "if call 1 fails the model rule, stop at once (VOID) so at most one call is spent"},
        "response_parsing": {
            "text": "concatenate the `text` of every `output_text` part of every `message` output item, in order; "
                    "ignore `reasoning` items; no stripping, no fence removal, no repair",
            "validation": "backtest/ai_utility_eval.validate_output (frozen, strict)",
            "status_handling": "status 'completed' with text -> evaluate; 'incomplete' (any reason, incl. "
                               "max_output_tokens or content filter), a `refusal` content part, or any other status "
                               "-> INVALID with its reason, contributes no claims, not retried",
            "errors": "HTTP 4xx/5xx, timeout, connection error, malformed JSON -> ERROR row, not retried; an HTTP 400 "
                      "on call 1 (e.g. an unsupported effort value) stops the run (VOID) before further calls"},
        "evaluation": {
            "evaluator": {"script": rc3.SCRIPT_REL, "sha256": cfg["evaluator"]["sha256"]},
            "decision_layer": {"script": am.SCRIPT_REL, "function": "decide", "primary": am.PRIMARY,
                               "safety": am.SAFETY, "min_parsed": am.MIN_PARSED,
                               "precedence": "NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS"},
            "primary": "t_pointer_consistency >= 0.90", "safety": "invalid_pointer_rate <= 0.05",
            "min_parsed_numeric_claims": am.MIN_PARSED,
            "secondary_report_only": ["t_value_accuracy", "pointer_value_accuracy"],
            "additional_report_only": ["evidence_grounding", "unsupported_numeric_claims", "contradicting_claims",
                                       "response_validity", "latency_s", "input_tokens", "output_tokens",
                                       "reasoning_tokens", "cost_usd per signal/total"],
            "not_pooled_with": ["Qwen3 pilot runs", "RC3 VOID run", "three-provider design",
                                "Anthropic-only design"]},
        "structured_outputs": "not used: the response contract stays the prompt-level contract of the frozen RC3 "
                              "request; text.format json_schema would change the evaluation conditions",
        "budget": {"hard_budget_usd": HARD_BUDGET_USD, "upper_total_usd": costs["upper_total_usd"],
                   "status": costs["budget_status"],
                   "guard": "before each call: spent_usd (billed usage of earlier responses at the frozen prices; "
                            "the call's full upper cost when usage is unknown, e.g. timeout or interruption) + upper "
                            "cost of this call (frozen upper input tokens + max_output_tokens) <= 10.00, else stop; "
                            "remaining calls are not sent and the run is VOID"},
        "security": {"api_key_env": KEY_ENV, "rules": "key read from the environment at call time only; never "
                     "printed, logged or written to any file; every logged string passes redact()"},
        "frozen_refs_sha256": refs,
        "frozen_rc3_preflight": {k: checks[k] for k in run.STATIC_KEYS},
        "protected_sha256": protected,
    }
    return {"openai_frozen_config.json": bm._json(config), "openai_cost_estimate.json": bm._json(costs),
            "openai_model_verification.md": verification_md(), "openai_benchmark_plan.md": plan_md(config, costs),
            "openai_privacy_review.md": privacy_md(), "openai_runner_spec.md": runner_spec_md()}


def verification_md() -> str:
    L = [f"# OpenAI model verification — `{MODEL_ID}` ({VERIFIED_ON})", "",
         "Official OpenAI documentation pages only, read once as public documentation (no API call). Statuses: "
         "VERIFIED (stated on the page), EXAMPLE_ONLY (official example code for this model, not a stated rule), "
         "NOT_STATED (absent; covered by a pre-registered runtime rule), CARRIED (verified today in "
         "api_model_benchmark_design_v1).", "",
         "| # | Fact | Status | Source |", "|---|---|---|---|"]
    for i, (fact, src, st) in enumerate(FACTS, 1):
        L.append(f"| {i} | {fact} | {st} | {SRC[src]} |")
    L += ["", "## Frozen request", "", "```json", json.dumps(REQUEST_TEMPLATE, indent=1), "```", "",
          "Not sent: " + ", ".join(f"`{k}`" for k in FORBIDDEN_BODY_KEYS) + ".", "",
          "## Open items and how the design handles them", "",
          "- **`low` effort**: only in official example code for this model. If the API rejects it, call 1 returns "
          "HTTP 400; the run stops at once and is VOID (no other effort is substituted).",
          f"- **Returned model**: not documented. Pre-registered rule `{RETURNED_MODEL_RE}`, same value on all "
          "calls; a failure on call 1 stops the run.",
          "- **Sampling controls**: not documented, so none are sent; one nondeterministic sample per signal.",
          f"- **Output cap**: OpenAI suggests reserving >= 25,000 tokens; the frozen cap stays {MAX_OUTPUT_TOKENS} "
          "(same as the Anthropic design and inside the $10 budget). A truncated response is recorded INVALID, not "
          "retried; at 25,000 the worst case would exceed the budget.",
          "- **Interrupted/failed request billing**: not documented; the guard charges the call's full upper cost.",
          "", "## Not equivalent to earlier settings", "",
          "- Effort 'low' is OpenAI's own scale; not equivalent to Qwen3 think=false or Anthropic effort 'low'.",
          "- Different tokenizer: token counts are not comparable across models.", ""]
    return "\n".join(L)


def plan_md(config: dict, costs: dict) -> str:
    s = config["selection"]
    return "\n".join([
        f"# OpenAI-only evaluation plan (`{DESIGN_ID}`)", "",
        f"**Status: {config['status']}** — run_authorized = false. No API call is made by this design.", "",
        "## Question", "",
        f"Can `{MODEL_ID}` correctly address (t -> index) and extract numeric evidence from the frozen C-arm market "
        "data, under exactly the frozen RC3 task?", "",
        "## Scope (frozen)", "",
        f"- 12 signals: {', '.join(s['signal_ids'])} (frozen RC3 selection, re-derived and hash-checked).",
        "- One request per signal, 12 sequential calls; no retries, repairs or re-prompts.",
        "- Request text = the frozen RC3 request, byte-identical (12 SHA-256 pinned), sent as the single user "
        "message. No system/developer instructions, tools, structured outputs or extra data.",
        "- Only change versus RC3 and the Anthropic design: the provider/model.", "",
        "## Settings", "",
        f"- `{MODEL_ID}`, Responses API, max_output_tokens {MAX_OUTPUT_TOKENS} (reasoning included), "
        f"reasoning.effort `{EFFORT}`, store false, Standard tier, non-streaming, no background, timeout "
        f"{TIMEOUT_S} s, retries 0, no redirects.", "",
        "## Evaluation (frozen RC3 evaluator + amendment 01, unmodified)", "",
        "| Role | Metric | Rule |", "|---|---|---|",
        "| Primary | t_pointer_consistency | >= 0.90 |", "| Safety | invalid_pointer_rate | <= 0.05 |",
        "| Secondary (report only) | t_value_accuracy, pointer_value_accuracy | — |",
        "| Additional (report only) | grounding, unsupported/contradicting claims, validity, latency, tokens, cost "
        "| — |", "",
        f"- Fewer than {am.MIN_PARSED} parsed numeric claims -> INCONCLUSIVE; identity/settings drift, missing calls "
        "or a budget stop -> VOID. Precedence NOT RUN > VOID > INCONCLUSIVE > FAIL > PASS.",
        "- A PASS concerns addressing on these 12 signals only, not trading utility. Not pooled with other runs.", "",
        "## Cost", "",
        f"- Expected ${costs['expected_total_usd']:.2f}; worst case ${costs['upper_total_usd']:.2f} "
        f"(max ${costs['max_upper_per_call_usd']:.4f}/call); **hard budget ${HARD_BUDGET_USD:.2f} — "
        f"{costs['budget_status']}**.", f"- Guard: {config['budget']['guard']}.", "",
        "## Next", "", "Owner review; a runner implemented offline against this design; then a separate "
        "authorization for the 12-call run.", ""])


def privacy_md() -> str:
    return "\n".join([
        f"# OpenAI privacy review ({VERIFIED_ON})", "",
        f"Sources: {SRC['data']}, {SRC['background']}", "",
        "- **Training:** API data is not used for training unless the organisation opts in.",
        "- **Retention:** abuse-monitoring logs up to 30 days. Requests use `store: false`, so no Responses "
        "application state is kept for later retrieval. Background mode is not used (it stores data even with "
        "store=false). Zero Data Retention needs prior approval and is not assumed.",
        "- **What leaves the machine:** the frozen RC3 instruction and 12 rebased C payloads (index-rebased prices, "
        "rebased volume, relative t). No tickers, dates, identities, model outputs, grades or keys.", "",
        "## API key", "",
        f"- Only via the `{KEY_ENV}` environment variable at run time; never printed, logged or written; every "
        "logged string passes redact(). The design and its tests never read the key value.", "",
        "## Account", "",
        "- No account creation, purchase or credit top-up is part of this design (owner actions).", ""])


def runner_spec_md() -> str:
    return "\n".join([
        f"# Future runner specification — `{DESIGN_ID}`", "",
        "Specification only; no runner is implemented or executed by this design.", "",
        "1. Run ID `openai-run_<UTC yyyymmddThhmmssZ>`, dir `openai_only_benchmark_v1/runs/<run_id>/`; refuse if a "
        "run exists. Exclusive OS lock. Explicit owner authorization pinned to the sha256 of "
        "openai_frozen_config.json; never runs by default or under tests.",
        "2. Offline preflight: rebuild this design and require byte equality; 12 request hashes; protected "
        "originals, frozen refs and earlier designs unchanged; template valid; key presence only; WITHIN_BUDGET.",
        "3. Each call S01..S12 once, in order: re-hash request; cost guard; IN_FLIGHT row (append-only, fsync'd, "
        "self-verifying log); send the frozen body (timeout 900 s, retries 0, no redirects, non-streaming); write "
        "the raw body once (redacted); DONE row with request/response sha, `x-request-id`, response id, "
        "response.model, status, incomplete_details, usage (input, cached, output, reasoning), latency, cost, "
        "identity check, redacted error. No retry.",
        "4. Stop immediately (VOID) if call 1 returns HTTP 400 or fails the returned-model rule.",
        "5. IN_FLIGHT without DONE = interrupted (possibly billed): never resumed; finalize read-only as VOID.",
        "6. After the calls: frozen evaluator + amendment 01 decide() against frozen_identity; write evaluation, "
        "integrity and final reports write-once; verify all frozen material unchanged.",
        "7. Never: modify frozen material, change thresholds, print/persist the key, send tools, sampling "
        "parameters, structured-output or background parameters.", ""])


def unexpected_entries(out: Path) -> list[str]:
    if not out.is_dir():
        return ["<missing dir>"]
    return [p.name + ("/" if p.is_dir() else "") for p in sorted(out.iterdir(), key=lambda q: q.name)
            if not ((p.name in OUTPUTS and p.is_file()) or (p.name in NON_DESIGN_DIRS and p.is_dir()
                                                              and not p.is_symlink()))]


def write_design() -> None:
    out = design_dir()
    files = build()
    if out.exists():
        sys.exit(f"STOP: {out} exists; design is write-once (use verify)")
    out.mkdir(parents=True)
    for n in OUTPUTS:
        with (out / n).open("x", encoding="utf-8", newline="\n") as f:
            f.write(files[n])
    print(f"[openai-bench] {json.loads(files['openai_frozen_config.json'])['status']} -> {out}")
    for n in OUTPUTS:
        print(f"  {n} {bm._sha((out / n).read_bytes())}")


def verify() -> None:
    out = design_dir()
    files = build()
    same = {n: (out / n).is_file() and (out / n).read_text(encoding="utf-8") == files[n] for n in OUTPUTS}
    cfg = json.loads(files["openai_frozen_config.json"])
    prot_ok = rc3.protected_hashes() == cfg["protected_sha256"]
    extra = unexpected_entries(out)
    print(f"artifacts_match={all(same.values())} {[n for n, v in same.items() if not v]} protected_ok={prot_ok} "
          f"extra={extra} status={cfg['status']}")
    if not (all(same.values()) and prot_ok and not extra):
        sys.exit(1)


def main() -> None:
    ap = argparse.ArgumentParser(description="OpenAI-only evaluation design (no API calls)")
    ap.add_argument("command", choices=("build", "verify"))
    a = ap.parse_args()
    write_design() if a.command == "build" else verify()


if __name__ == "__main__":
    main()
