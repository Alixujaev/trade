"""Paid-API model benchmark — DESIGN ONLY (Plan B, owner-approved 2026-12-04). Never calls any API.

Freezes a reproducible, cost-bounded comparison of three paid API candidates on the frozen RC3 12-signal C-arm
material. This module has no network, SDK or model code: `build()` runs inside `no_network()`, which makes every
socket connection raise. Provider facts were verified by hand against official documentation on VERIFIED_ON
(sources recorded per field); they are data here, not live lookups.

    python scripts/ai_utility_api_benchmark_design.py design   # write the design (write-once)
    python scripts/ai_utility_api_benchmark_design.py verify   # rebuild in memory, compare bytes + frozen hashes

Outputs: data/oos_cache/ai_utility_pilot/api_model_benchmark_design_v1/
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import socket
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402

SCRIPT_REL = "scripts/ai_utility_api_benchmark_design.py"
DESIGN_ID = "api-model-benchmark-v1"
DIR_NAME = "api_model_benchmark_design_v1"
VERIFIED_ON = "2026-12-04"
VOID_RUN_ID = "rc3-run_20261204T065712Z"
OUTPUTS = ("api_model_shortlist.md", "provider_verification.json", "benchmark_plan.md",
           "benchmark_frozen_config.json", "cost_estimate.json", "data_privacy_review.md")


# ------------------------------------------------------------------------------------------- no-network guard
class NetworkForbidden(RuntimeError):
    """Raised on any socket connection attempt while in design mode."""


@contextlib.contextmanager
def no_network():
    def _refuse(*_a, **_k):
        raise NetworkForbidden("design mode: network access is forbidden")
    saved = (socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo)
    socket.socket.connect = _refuse
    socket.socket.connect_ex = _refuse
    socket.create_connection = _refuse
    socket.getaddrinfo = _refuse
    try:
        yield
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo = saved


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


run = _load("aurc3_run_bm", "scripts/ai_utility_rc3_run.py")
am, rc3 = run.am, run.rc3


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _json(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def design_dir() -> Path:
    return rc3.OUT_ROOT / DIR_NAME


# ------------------------------------------------------------------------------------------- secrets
KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "google": "GEMINI_API_KEY"}
_KEY_PATTERNS = (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), re.compile(r"sk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{16,}"),
                 re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{16,}"))
REDACTED = "[REDACTED]"


def redact(text: str, env: dict | None = None) -> str:
    """Mask API keys: exact values of the key env vars, then known key shapes. Used on every logged string."""
    env = os.environ if env is None else env
    out = str(text)
    for var in KEY_ENV.values():
        v = env.get(var)
        if v and len(v) >= 8:
            out = out.replace(v, REDACTED)
    for p in _KEY_PATTERNS:
        out = p.sub(lambda m: (m.group(1) if m.groups() and m.group(1) else "") + REDACTED, out)
    return out


def key_status(env: dict | None = None) -> dict:
    """Presence only, never the value."""
    env = os.environ if env is None else env
    return {p: ("SET" if env.get(v) else "MISSING") for p, v in KEY_ENV.items()}


# ------------------------------------------------------------------------------------------- provider facts
A_DOCS = "https://platform.claude.com/docs/en"
O_DOCS = "https://developers.openai.com/api/docs"
G_DOCS = "https://aistudio.google.com/docs"

PROVIDERS: dict = {
    "anthropic": {
        "candidate": "claude-fable-5-2", "display_name": "Claude Fable 5.2", "status": "VERIFIED",
        "api_model_id": "claude-fable-5-2", "endpoint": "POST https://api.anthropic.com/v1/messages",
        "availability": "Listed among the latest models on the Claude API (not 'limited availability'); requires the "
                        "organization/workspace to have 30-day data retention (Covered Model).",
        "pricing_usd_per_mtok": {"input": 8.00, "output": 40.00, "cache_read": 0.20, "cache_write_5m": 10.00,
                                 "batch_input": 4.00, "batch_output": 20.00, "long_context_surcharge": None,
                                 "inference_geo_us_multiplier": 1.1, "output_includes_thinking": True},
        "context_window_tokens": 1_000_000, "max_output_tokens": 128_000,
        "reasoning": "Adaptive thinking is always on and cannot be disabled ({type:'disabled'} and budget_tokens "
                     "return 400). Depth via output_config.effort: low|medium|high|xhigh|max (default high). Raw "
                     "chain of thought never returned; thinking display defaults to 'omitted'.",
        "sampling": "temperature/top_p/top_k removed on this model (400). No seed parameter.",
        "structured_output": "Supported (output_config.format JSON schema); not with customer-managed keys (CMEK).",
        "rate_limits": {"start": {"rpm": 4000, "itpm": 500_000, "otpm": 100_000},
                        "build": {"rpm": 10000, "itpm": 1_500_000, "otpm": 300_000},
                        "scale": {"rpm": 13000, "itpm": 4_000_000, "otpm": 800_000},
                        "note": "New orgs may start in a lower Evaluation tier; monthly spend cap Start $500."},
        "batch": "Message Batches API, 50% off; batch data retained 29 days; not ZDR-eligible.",
        "version_stability": "Every Claude model ID is a pinned snapshot (dateless IDs included). Retirement not "
                             "sooner than 2027-11-09.",
        "data_policy": "API data not used for training without express permission. Covered Model: 30-day retention "
                       "required; Legacy ZDR not available unless authorized. Flagged content may be kept up to 2 "
                       "years.",
        "region": "Uzbekistan is on the supported-regions list (confirm the owner's operating country).",
        "open_items": [],
        "sources": [f"{A_DOCS}/about-claude/models/overview", f"{A_DOCS}/about-claude/pricing",
                    f"{A_DOCS}/api/rate-limits", f"{A_DOCS}/manage-claude/api-and-data-retention",
                    f"{A_DOCS}/api/supported-regions"],
    },
    "openai": {
        "candidate": "gpt-6.2-astra", "display_name": "GPT-6.2 Astra", "status": "VERIFIED_WITH_OPEN_ITEMS",
        "api_model_id": "gpt-6.2-astra", "endpoint": "POST https://api.openai.com/v1/responses",
        "availability": "Model page lists pricing and the Chat Completions, Responses and Batch endpoints; its only "
                        "explicit preview label is for Google Cloud distribution. The page does not use the words "
                        "'generally available'.",
        "pricing_usd_per_mtok": {"input": 8.00, "cached_input": 0.40, "output": 40.00, "cache_write_30m": 10.00,
                                 "long_context_threshold_input_tokens": 272_000, "long_input": 16.00,
                                 "long_output": 60.00, "batch_input": 4.00, "batch_output": 20.00,
                                 "output_includes_reasoning": True},
        "context_window_tokens": 1_050_000, "max_input_tokens": 922_000, "max_output_tokens": 128_000,
        "reasoning": "Reasoning model; reasoning.effort='none' is rejected. Generic values are model-dependent "
                     "(minimal|low|medium|high|xhigh|max); the model page does not list the supported subset or the "
                     "default. Reasoning tokens are billed as output (usage.output_tokens_details.reasoning_tokens).",
        "sampling": "temperature/top_p/seed support not documented on the pages checked: not sent.",
        "structured_output": "Supported.",
        "rate_limits": {"build": {"rpm": 5000, "tpm": 1_000_000}, "launch": {"rpm": 10000, "tpm": 4_000_000},
                        "grow": {"rpm": 15000, "tpm": 40_000_000}},
        "batch": "Batch endpoint supported, 50% of Standard.",
        "version_stability": "No dated snapshot IDs listed on the model page; the bare ID is the only pin available.",
        "data_policy": "API data not used for training unless opted in. Abuse-monitoring logs up to 30 days. "
                       "Responses API application state kept 30 days by default or when store=true; ZDR needs "
                       "prior approval.",
        "region": "Uzbekistan is on the supported countries list (confirm the owner's operating country).",
        "open_items": ["Confirm 'low' is an accepted reasoning.effort for gpt-6.2-astra (only 'none' is documented "
                       "as rejected).",
                       "Confirm whether the Responses API returns exactly 'gpt-6.2-astra' in response.model "
                       "(no snapshot IDs are documented; any other value voids the provider run).",
                       "Confirm the owner's account tier has access to the model."],
        "sources": [f"{O_DOCS}/models/gpt-6.2-astra", f"{O_DOCS}/pricing", f"{O_DOCS}/guides/reasoning",
                    f"{O_DOCS}/guides/your-data", f"{O_DOCS}/supported-countries"],
    },
    "google": {
        "candidate": "gemini-4-argon", "display_name": "Gemini 4 Argon", "status": "BLOCKED",
        "api_model_id": "gemini-4-argon", "endpoint": None,
        "blocked_reason": "Officially DEPRECATED. From 2026-12-15 it is no longer selectable in AI Studio and API "
                          "requests to gemini-4-argon are automatically routed to gemini-4-carbon at Carbon rates. "
                          "The model ID cannot be pinned for a frozen benchmark (identity would silently change), "
                          "and a deprecated model is not a viable replacement candidate. Not substituted.",
        "availability": "Not on the Free tier. Deprecated; shutdown/redirect 2026-12-15.",
        "pricing_usd_per_mtok": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "batch_input": 2.00,
                                 "batch_output": 10.00, "output_includes_thinking": True},
        "context_window_tokens": None, "max_output_tokens": None,
        "reasoning": "Not verified (the model page carries only the deprecation notice).",
        "sampling": "Not verified.", "structured_output": "Not verified.",
        "rate_limits": None, "batch": "Batch price listed.",
        "version_stability": "Deprecated; no stable/snapshot versions listed; redirect to gemini-4-carbon.",
        "data_policy": "Paid Standard/Batch/Flex/Priority: 'Used to improve our products: No'; Contributor tier: "
                       "Yes (must not be used).",
        "region": "Uzbekistan is on the Gemini API available-regions list.",
        "open_items": ["Owner decision: nominate a replacement Google model (it must be verified the same way "
                       "before any freeze), or run the benchmark with two providers."],
        "sources": [f"{G_DOCS}/pricing", f"{G_DOCS}/models", f"{G_DOCS}/deprecations", f"{G_DOCS}/available-regions"],
    },
}
VALID_STATUSES = ("VERIFIED", "VERIFIED_WITH_OPEN_ITEMS", "BLOCKED")
EXECUTABLE = ("VERIFIED", "VERIFIED_WITH_OPEN_ITEMS")

# ------------------------------------------------------------------------------------------- settings profiles
MAX_OUTPUT_TOKENS = 16_000          # per call, visible + reasoning/thinking (both providers count them as output)
SETTINGS: dict = {
    "anthropic": {
        "api": "messages", "model": "claude-fable-5-2", "messages": "one user message = frozen RC3 request text",
        "system": None, "max_tokens": MAX_OUTPUT_TOKENS, "thinking": "omitted (adaptive, always on, cannot be off)",
        "thinking_display": "omitted (default)", "output_config": {"effort": "low"},
        "temperature": None, "top_p": None, "top_k": None, "seed": None, "tools": [], "tool_choice": None,
        "output_config_format": None, "fallbacks": None, "speed": "standard (not fast mode)",
        "inference_geo": "global (default)", "cache_control": None, "batch": False, "stream": False,
        "sdk_max_retries": 0, "timeout_s": 900,
    },
    "openai": {
        "api": "responses", "model": "gpt-6.2-astra", "input": "one user message = frozen RC3 request text",
        "instructions": None, "max_output_tokens": MAX_OUTPUT_TOKENS, "reasoning": {"effort": "low"},
        "temperature": None, "top_p": None, "seed": None, "tools": [], "tool_choice": None,
        "text_format": "text (default; no json_schema in the primary condition)", "store": False,
        "service_tier": "default (not fast/ultrafast/flex)", "background": False, "batch": False, "stream": False,
        "sdk_max_retries": 0, "timeout_s": 900,
    },
    "google": None,
}
REQUIRED_SETTING_KEYS = {"anthropic": ("model", "max_tokens", "output_config", "tools", "fallbacks", "sdk_max_retries"),
                         "openai": ("model", "max_output_tokens", "reasoning", "tools", "store", "sdk_max_retries")}
NOT_COMPARABLE = [
    "Neither model supports greedy/temperature-0 decoding through these APIs (Anthropic: sampling parameters return "
    "400; OpenAI: undocumented, not sent). No seed on either. One call per signal is a single sample, not a "
    "deterministic replay; Qwen3 used temperature 0 + seed.",
    "Both models reason before answering and the reasoning cannot be turned off. 'effort=low' is the nearest common "
    "setting but the two providers' effort scales are not calibrated against each other.",
    "Reasoning/thinking tokens are billed as output on both; Anthropic does not report them separately from "
    "output_tokens, OpenAI reports usage.output_tokens_details.reasoning_tokens.",
    "Tokenizers differ, so the same frozen request has different input token counts per provider.",
]


def validate_settings(provider: str, s: dict | None) -> list[str]:
    """Errors for a settings profile. A profile must pin the exact model and must not enable anything that could
    change identity, add information, retry or give one provider a native-format advantage."""
    if PROVIDERS[provider]["status"] not in EXECUTABLE:
        return [] if s is None else [f"{provider}: BLOCKED provider must have no settings profile"]
    if not isinstance(s, dict):
        return [f"{provider}: settings profile missing"]
    err = [f"{provider}: missing {k}" for k in REQUIRED_SETTING_KEYS[provider] if k not in s]
    if s.get("model") != PROVIDERS[provider]["api_model_id"]:
        err.append(f"{provider}: model {s.get('model')!r} != verified id {PROVIDERS[provider]['api_model_id']!r}")
    if s.get("tools") or s.get("tool_choice"):
        err.append(f"{provider}: tools are forbidden")
    if s.get("sdk_max_retries") != 0:
        err.append(f"{provider}: retries must be 0")
    if s.get("batch") or s.get("stream") not in (False, None):
        err.append(f"{provider}: batch/stream not allowed in the primary condition")
    cap = s.get("max_tokens", s.get("max_output_tokens"))
    if cap != MAX_OUTPUT_TOKENS:
        err.append(f"{provider}: output cap must be {MAX_OUTPUT_TOKENS}")
    if provider == "anthropic":
        if s.get("fallbacks") is not None:
            err.append("anthropic: server-side fallbacks would change model identity")
        if s.get("output_config_format") is not None:
            err.append("anthropic: native structured output not allowed in the primary condition")
        if any(s.get(k) is not None for k in ("temperature", "top_p", "top_k")):
            err.append("anthropic: sampling parameters are rejected by this model")
        if (s.get("output_config") or {}).get("effort") not in ("low", "medium", "high", "xhigh", "max"):
            err.append("anthropic: invalid effort")
    if provider == "openai":
        if s.get("store") is not False:
            err.append("openai: store must be false")
        if (s.get("reasoning") or {}).get("effort") in (None, "none"):
            err.append("openai: reasoning.effort 'none' is rejected by this model")
        if "json_schema" in str(s.get("text_format", "")).split("(")[0]:
            err.append("openai: native structured output not allowed in the primary condition")
    return err


# ------------------------------------------------------------------------------------------- frozen inputs
def frozen_refs() -> dict:
    """Hashes of every frozen artifact the benchmark depends on (read-only)."""
    d = rc3.design_dir()
    a = am.amendment_dir()
    void = run.runs_root() / VOID_RUN_ID
    full = rc3.OUT_ROOT / rc3.RUN_ID
    frozen = rc3.OUT_ROOT / rc3.FROZEN_RUN
    pilot = full / rc3.PILOT_DIR
    files = {
        "frozen_run/inputs.jsonl": frozen / "inputs.jsonl",
        "frozen_run/input_hashes.json": frozen / "input_hashes.json",
        "frozen_run/instruction.txt": frozen / "instruction.txt",
        "rc3/rc3_frozen_config.json": d / "rc3_frozen_config.json",
        "rc3/rc3_instruction.txt": d / "rc3_instruction.txt",
        "rc3/rc3_selection.json": d / "rc3_selection.json",
        "rc3/rc3_evaluation_spec.md": d / "rc3_evaluation_spec.md",
        "rc3/amendment_01/" + am.OUTPUTS[0]: a / am.OUTPUTS[0],
        "rc3/amendment_01/" + am.OUTPUTS[1]: a / am.OUTPUTS[1],
        "rc3_void_run/rc3_evaluation.json": void / "rc3_evaluation.json",
        "rc3_void_run/rc3_integrity_report.json": void / "rc3_integrity_report.json",
        "rc3_void_run/rc3_final_report.md": void / "rc3_final_report.md",
        "rca/rca_summary.json": pilot / "rca_summary.json",
        "rca/rca_report.md": pilot / "rca_report.md",
        "grading/selection.json": pilot / "selection.json",
        "grading/grading_completed.csv": pilot / "grading_completed.csv",
        "scripts/ai_utility_rc3.py": ROOT / rc3.SCRIPT_REL,
        "scripts/ai_utility_rc3_amendment.py": ROOT / am.SCRIPT_REL,
        "backtest/ai_utility_eval.py": ROOT / "backtest" / "ai_utility_eval.py",
    }
    missing = sorted(k for k, p in files.items() if not p.is_file())
    if missing:
        raise SystemExit(f"STOP: missing frozen dependencies {missing}; not recreated")
    return {k: _sha(p.read_bytes()) for k, p in files.items()}


def frozen_plan() -> tuple[list[dict], dict, dict]:
    """The 12 frozen RC3 requests, rebuilt and checked against the frozen config (never regenerated)."""
    checks, plan, cfg, _ = run.static_preflight()
    bad = run.static_ok(checks)
    if bad:
        raise SystemExit(f"STOP: frozen RC3 design check failed {bad}")
    for p in plan:
        if set(p["doc"]) != {"benchmark", "instrument"}:
            raise SystemExit(f"STOP: {p['signal_id']} C payload has unexpected keys {sorted(p['doc'])}")
    return plan, cfg, checks


# ------------------------------------------------------------------------------------------- cost
CHAT_OVERHEAD_TOKENS = 200           # role/template framing, generous
EXPECTED_OUTPUT_TOKENS = 4_000       # visible JSON (~800 on Qwen) + low-effort reasoning (assumption)
CLAUDE_TOKENIZER_FACTOR = 1.30       # Anthropic: newer tokenizer ~30% more tokens than earlier ones
HARD_BUDGET_USD = 30.00              # the whole 36-call benchmark
PROVIDER_CAP_USD = 10.00             # per provider (12 calls)


def cost_usd(input_tokens: int, output_tokens: int, price: dict) -> float:
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must be >= 0")
    pin, pout = price["input"], price["output"]
    thr = price.get("long_context_threshold_input_tokens")
    if thr is not None and input_tokens > thr:
        pin, pout = price["long_input"], price["long_output"]
    return (input_tokens * pin + output_tokens * pout) / 1_000_000


def token_estimates(plan: list[dict]) -> list[dict]:
    """Per request: bytes (byte-level BPE never needs more than one token per UTF-8 byte -> upper bound), Qwen3
    prompt_eval_count where the VOID RC3 run logged it, and an expected count scaled from the Qwen bytes/token
    ratio (x1.3 for Claude's tokenizer)."""
    log = run.runs_root() / VOID_RUN_ID / "rc3_call_log.jsonl"
    qwen = {}
    for x in log.read_text(encoding="utf-8").splitlines():
        r = json.loads(x)
        qwen[r["signal_id"]] = r["meta"].get("prompt_eval_count")
    known = [(len(p["request"].encode("utf-8")), qwen[p["signal_id"]]) for p in plan if qwen.get(p["signal_id"])]
    ratio = sum(b for b, _ in known) / sum(t for _, t in known)          # bytes per Qwen token
    out = []
    for p in plan:
        b = len(p["request"].encode("utf-8"))
        exp = math.ceil(b / ratio) + CHAT_OVERHEAD_TOKENS
        out.append({"signal_id": p["signal_id"], "request_sha256": p["request_sha256"], "request_bytes": b,
                    "qwen3_prompt_tokens_logged": qwen.get(p["signal_id"]),
                    "expected_input_tokens": exp, "expected_input_tokens_claude": math.ceil(exp * CLAUDE_TOKENIZER_FACTOR),
                    "upper_input_tokens": b + CHAT_OVERHEAD_TOKENS})
    return out, ratio


def cost_estimate(plan: list[dict]) -> dict:
    toks, ratio = token_estimates(plan)
    prov = {}
    for name in ("anthropic", "openai", "google"):
        P = PROVIDERS[name]
        price = P["pricing_usd_per_mtok"]
        key = "expected_input_tokens_claude" if name == "anthropic" else "expected_input_tokens"
        exp = sum(cost_usd(t[key], EXPECTED_OUTPUT_TOKENS, price) for t in toks)
        up = sum(cost_usd(t["upper_input_tokens"], MAX_OUTPUT_TOKENS, price) for t in toks)
        prov[name] = {"status": P["status"], "model": P["api_model_id"], "calls": len(toks),
                      "expected_usd": round(exp, 4), "upper_usd": round(up, 4),
                      "upper_per_call_usd": round(max(cost_usd(t["upper_input_tokens"], MAX_OUTPUT_TOKENS, price)
                                                      for t in toks), 4),
                      "provider_cap_usd": PROVIDER_CAP_USD}
    # Reserve for the open third slot (BLOCKED Google): priced at the highest verified rate, not at the deprecated
    # model's rate, so any replacement up to $8/$40 fits without changing the budget.
    worst = max((PROVIDERS[n]["pricing_usd_per_mtok"] for n in ("anthropic", "openai")),
                key=lambda p: (p["output"], p["input"]))
    slot3 = sum(cost_usd(t["upper_input_tokens"], MAX_OUTPUT_TOKENS, worst) for t in toks)
    upper36 = prov["anthropic"]["upper_usd"] + prov["openai"]["upper_usd"] + slot3
    exp_total = prov["anthropic"]["expected_usd"] + prov["openai"]["expected_usd"] + prov["google"]["expected_usd"]
    if upper36 > HARD_BUDGET_USD or max(prov["anthropic"]["upper_usd"], prov["openai"]["upper_usd"], slot3) > \
            PROVIDER_CAP_USD:
        raise SystemExit("STOP: conservative upper estimate exceeds the hard budget")
    return {
        "currency": "USD", "pricing_verified_on": VERIFIED_ON, "billing_mode": "standard synchronous (no batch, "
        "no fast mode, no caching discounts assumed, global routing)",
        "assumptions": {
            "input_tokens_upper": "request UTF-8 bytes + 200 (byte-level BPE upper bound)",
            "input_tokens_expected": f"bytes / {ratio:.4f} (Qwen3 bytes per token on the 5 logged calls) + 200; "
                                     f"x{CLAUDE_TOKENIZER_FACTOR} for Claude",
            "output_tokens_expected": f"{EXPECTED_OUTPUT_TOKENS} per call (visible JSON ~800 on Qwen3 + reasoning; "
                                      "assumption, reasoning length unknown before running)",
            "output_tokens_upper": f"{MAX_OUTPUT_TOKENS} per call = the hard max_tokens/max_output_tokens cap, which "
                                   "includes thinking/reasoning tokens on both providers",
            "thinking_billing": "billed as output tokens on Anthropic, OpenAI and (per its price page) Google",
            "long_context": "all requests far below OpenAI's 272K long-context threshold; Anthropic has none",
        },
        "per_request_tokens": toks, "providers": prov,
        "third_slot_reserve_usd": round(slot3, 4),
        "expected_total_usd_executable_providers": round(prov["anthropic"]["expected_usd"]
                                                         + prov["openai"]["expected_usd"], 4),
        "expected_total_usd_if_google_argon_were_run": round(exp_total, 4),
        "upper_total_usd_36_calls": round(upper36, 4),
        "hard_budget_usd": HARD_BUDGET_USD, "provider_cap_usd": PROVIDER_CAP_USD,
        "budget_guard": "Before every call: spent_so_far(provider) + upper_per_call <= provider cap AND spent_total + "
                        "upper_per_call <= hard budget, using billed usage from earlier responses; otherwise stop "
                        "(no further calls; provider run becomes VOID).",
    }


# ------------------------------------------------------------------------------------------- evaluation (offline)
def resolve_pointer(doc, ptr: str):
    """RFC 6901 resolution into the frozen C payload. Returns (ok, value)."""
    if not isinstance(ptr, str) or not ptr.startswith("/"):
        return False, None
    cur = doc
    for tok in ptr[1:].split("/"):
        tok = tok.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            if not re.fullmatch(r"0|[1-9]\d*", tok) or int(tok) >= len(cur):
                return False, None
            cur = cur[int(tok)]
        elif isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        else:
            return False, None
    return True, cur


def grounding(raw: str | None, doc: dict) -> dict:
    """Evidence grounding: share of evidence refs, and of claims whose refs ALL resolve inside the INPUT."""
    v = ev.validate_output(raw)
    refs = [r for c in v.claims for r in c["evidence_refs"]]
    ok_refs = sum(resolve_pointer(doc, r)[0] for r in refs)
    ok_claims = sum(all(resolve_pointer(doc, r)[0] for r in c["evidence_refs"]) for c in v.claims)
    return {"schema_valid": v.ok, "refs": len(refs), "refs_resolving": ok_refs, "claims": len(v.claims),
            "claims_fully_grounded": ok_claims}


METRICS = ["t_pointer_consistency", "invalid_pointer_rate", "t_value_accuracy", "pointer_value_accuracy",
           "strict_t_pointer_consistency", "parse_failure_rate", "evidence_grounding", "response_validity"]
RECORDED_PER_CALL = ["request_sha256", "requested_model", "returned_model", "settings_sent (redacted)",
                     "request_utc", "response_utc", "latency_s", "http_status", "stop_reason/status",
                     "input_tokens", "output_tokens", "thinking_or_reasoning_tokens (if exposed)",
                     "cached_input_tokens (if any)", "cost_usd (from usage x frozen prices)", "raw_text", "raw_sha256",
                     "error_class", "retries=0"]


# ------------------------------------------------------------------------------------------- build
def build() -> dict[str, str]:
    with no_network():
        refs = frozen_refs()
        plan, cfg, checks = frozen_plan()
        costs = cost_estimate(plan)
    for p in PROVIDERS:
        if PROVIDERS[p]["status"] not in VALID_STATUSES:
            raise SystemExit(f"STOP: bad status for {p}")
        errs = validate_settings(p, SETTINGS[p])
        if errs:
            raise SystemExit(f"STOP: settings invalid {errs}")
    executable = [p for p in ("openai", "anthropic", "google") if PROVIDERS[p]["status"] in EXECUTABLE]
    blocked = [p for p in ("openai", "anthropic", "google") if PROVIDERS[p]["status"] == "BLOCKED"]
    calls = [{"provider": p, "signal_id": x["signal_id"], "uid": x["uid"], "request_sha256": x["request_sha256"],
              "c_input_sha256": x["c_input_sha256"]} for p in ("openai", "anthropic", "google") for x in plan]
    config = {
        "design_id": DESIGN_ID, "status": "DESIGN_FROZEN_NOT_RUN", "run_authorized": False,
        "verified_on": VERIFIED_ON, "design_script": {"path": SCRIPT_REL},
        "source_selection": {"from": "rc3/rc3_selection.json (frozen 12-signal blind-grading selection)",
                             "signal_ids": [x["signal_id"] for x in plan],
                             "uids": [x["uid"] for x in plan]},
        "request": {"text": "frozen RC3 request = RC3 instruction (original + addressing block) + '\\n\\nINPUT:\\n' + "
                            "frozen C payload; byte-identical to the RC3 design; the prompt carries the output "
                            "contract (claims JSON, <=12 claims, <=300 chars, 1-8 JSON-Pointer refs)",
                    "rc3_instruction_sha256": cfg["instruction"]["rc3_sha256"],
                    "rc3_request_sha256": [x["request_sha256"] for x in plan],
                    "c_input_sha256": [x["c_input_sha256"] for x in plan],
                    "excluded": ["original model outputs", "grader scores", "unblinding information",
                                 "D control outputs", "future market data", "anything outside the frozen C payload",
                                 "tools of any kind (web search, market data, code execution)"]},
        "providers": {p: {"status": PROVIDERS[p]["status"], "model": PROVIDERS[p]["api_model_id"],
                          "settings": SETTINGS[p], "api_key_env": KEY_ENV[p]} for p in PROVIDERS},
        "executable_providers": executable, "blocked_providers": blocked,
        "calls": {"planned_total": len(calls), "per_provider": len(plan),
                  "executable_now": sum(c["provider"] in executable for c in calls),
                  "order": "provider by provider (openai, anthropic, google slot), signals S01..S12 in frozen order, "
                           "sequential, one call each", "plan": calls,
                  "retries": 0, "repairs": 0, "re_prompts": 0},
        "conditions": {"primary": "prompt-level output contract only; no native structured output, no tools",
                       "secondary_native_structured_output": "DEFINED_NOT_PLANNED: a separate 12-call-per-provider "
                       "condition with each provider's native JSON schema output; needs its own authorization and "
                       "budget; never pooled with the primary"},
        "identity_rules": {"anthropic": "response.model must equal 'claude-fable-5-2'; no fallback content block and "
                                        "no fallback_message usage iteration; usage.speed standard",
                           "openai": "response.model must equal 'gpt-6.2-astra' exactly (no snapshot IDs are "
                                     "documented); service_tier default",
                           "any_mismatch": "VOID for that provider's whole run"},
        "evaluation": {"evaluator": "frozen RC3 evaluator scripts/ai_utility_rc3.py (sha "
                                    f"{cfg['evaluator']['sha256']}) + amendment 01 metrics; grounding via RFC 6901 "
                                    "resolution against the frozen C payload",
                       "metrics": METRICS, "recorded_per_call": RECORDED_PER_CALL,
                       "per_provider_status": {"VOID": "identity mismatch, settings drift, budget stop, or fewer than "
                                                       "12 completed calls",
                                               "INCONCLUSIVE": f"fewer than {am.MIN_PARSED} parsed numeric claims",
                                               "COMPLETE": "otherwise"},
                       "reference_thresholds_report_only": {"t_pointer_consistency": ">= 0.90",
                                                            "invalid_pointer_rate": "<= 0.05"},
                       "no_selection_rule": "Results are descriptive. No provider is selected automatically; "
                                            "selection is an owner decision after review. Addressing success is "
                                            "not trading utility; human grading and utility evaluation are later, "
                                            "separate stages.",
                       "separation": "Never pooled with the Qwen3 pilot, the RC3 VOID run or each other."},
        "budget": {"hard_budget_usd": HARD_BUDGET_USD, "provider_cap_usd": PROVIDER_CAP_USD,
                   "upper_total_usd_36_calls": costs["upper_total_usd_36_calls"],
                   "guard": costs["budget_guard"]},
        "frozen_refs_sha256": refs,
        "frozen_rc3_preflight": {k: checks[k] for k in run.STATIC_KEYS},
        "protected_sha256": rc3.protected_hashes(),
        "not_comparable": NOT_COMPARABLE,
        "security": {"api_keys": "environment variables only " + str(sorted(KEY_ENV.values())) +
                                 "; never printed, written to files, configs or logs; every logged string passes "
                                 "redact()", "no_account_creation_or_purchase": True},
    }
    verification = {"verified_on": VERIFIED_ON, "method": "official provider documentation only; third-party "
                    "aggregators were seen in search results and NOT used as evidence", "providers": PROVIDERS}
    files = {
        "provider_verification.json": _json(verification),
        "benchmark_frozen_config.json": _json(config),
        "cost_estimate.json": _json(costs),
        "api_model_shortlist.md": shortlist_md(),
        "benchmark_plan.md": plan_md(config, costs),
        "data_privacy_review.md": privacy_md(),
    }
    return files


def _money(x: float) -> str:
    return f"${x:,.2f}"


def shortlist_md() -> str:
    L = [f"# Paid API model shortlist — verified {VERIFIED_ON}", "",
         "Candidates, not winners. Facts from official documentation only (sources in provider_verification.json).",
         "", "| Slot | Candidate | Status | Exact API ID | Input $/MTok | Output $/MTok | Context / max out |",
         "|---|---|---|---|---:|---:|---|"]
    for p in ("openai", "anthropic", "google"):
        P = PROVIDERS[p]
        pr = P["pricing_usd_per_mtok"]
        ctx = f"{P['context_window_tokens']:,} / {P['max_output_tokens']:,}" if P["context_window_tokens"] else "—"
        L.append(f"| {p} | {P['display_name']} | **{P['status']}** | `{P['api_model_id']}` | {pr['input']:.2f} | "
                 f"{pr['output']:.2f} | {ctx} |")
    L += ["", "## Notes", ""]
    for p in ("openai", "anthropic", "google"):
        P = PROVIDERS[p]
        L.append(f"- **{P['display_name']}** — {P.get('blocked_reason') or P['availability']}")
        for o in P["open_items"]:
            L.append(f"  - Open item: {o}")
    L += ["", "No model was substituted for a blocked candidate.", ""]
    return "\n".join(L)


def plan_md(config: dict, costs: dict) -> str:
    c = config["calls"]
    L = [f"# Paid API model benchmark — plan (`{DESIGN_ID}`)", "",
         f"Status **{config['status']}**, run_authorized = false. Nothing in this design calls an API.", "",
         "## Question", "",
         "On the frozen RC3 material (same 12 C-arm signals, same corrected addressing instruction, same output "
         "contract), how do the candidate paid models score on evidence addressing, numeric value accuracy, "
         "grounding and validity, and at what cost and latency? Descriptive comparison only.", "",
         "## Sample and requests", "",
         f"- Signals: {', '.join(config['source_selection']['signal_ids'])} (frozen RC3 selection, re-derived and "
         "hash-checked, not regenerated).",
         "- Request per call: the frozen RC3 request text, byte-identical to the RC3 design (12 SHA-256 hashes "
         "pinned). It contains only the instruction and the frozen C payload (`benchmark`, `instrument` bars).",
         f"- Excluded: {', '.join(config['request']['excluded'])}.", "",
         "## Calls", "",
         f"- Planned: {c['planned_total']} = 3 providers x {c['per_provider']} signals, one call each, sequential, "
         "0 retries / repairs / re-prompts. A failed call is recorded, never repeated.",
         f"- Executable today: {c['executable_now']} (OpenAI, Anthropic). Google slot BLOCKED: "
         "`gemini-4-argon` is deprecated and auto-routes to `gemini-4-carbon` from 2026-12-15. Not substituted; "
         "owner decides on a replacement (which then needs the same verification) or a two-provider run.", "",
         "## Settings (primary condition)", "",
         "| | OpenAI `gpt-6.2-astra` | Anthropic `claude-fable-5-2` |", "|---|---|---|",
         "| API | Responses, one user message | Messages, one user message |",
         f"| Output cap (incl. reasoning) | max_output_tokens {MAX_OUTPUT_TOKENS} | max_tokens {MAX_OUTPUT_TOKENS} |",
         "| Reasoning | reasoning.effort low ('none' rejected) | adaptive thinking always on; effort low |",
         "| Temperature / seed | not sent (undocumented) | not accepted (400) / none |",
         "| Output format | prompt contract only | prompt contract only |",
         "| Tools | none | none |",
         "| Other | store=false, default service tier, no batch | no fallbacks, standard speed, global geo, "
         "no caching, no batch |", "",
         "### Not comparable (recorded, not hidden)", ""]
    L += [f"- {x}" for x in NOT_COMPARABLE]
    L += ["", "## Identity", "",
          f"- OpenAI: {config['identity_rules']['openai']}.", f"- Anthropic: {config['identity_rules']['anthropic']}.",
          "- Any mismatch voids that provider's run.", "",
          "## Evaluation", "",
          f"- Frozen RC3 evaluator + amendment 01 metric definitions: {', '.join(METRICS)}.",
          "- Evidence grounding = share of evidence refs (and of claims with all refs) that resolve inside the "
          "frozen C payload (RFC 6901). Response validity = strict output-contract validation (no repair).",
          f"- Per call also recorded: {', '.join(RECORDED_PER_CALL)}.",
          f"- Per provider: VOID ({config['evaluation']['per_provider_status']['VOID']}); INCONCLUSIVE "
          f"(< {am.MIN_PARSED} parsed numeric claims); otherwise COMPLETE.",
          "- Reference lines (report only): t_pointer_consistency >= 0.90, invalid_pointer_rate <= 0.05.",
          "- No automatic winner. Not pooled with Qwen3 or the RC3 VOID run. Addressing success is not trading "
          "utility; human grading and utility evaluation are separate later stages.", "",
          "## Cost", "",
          f"- Expected (executable providers, 24 calls): {_money(costs['expected_total_usd_executable_providers'])}.",
          f"- Conservative upper, 36 calls (third slot reserved at $8/$40): "
          f"{_money(costs['upper_total_usd_36_calls'])}.",
          f"- **Hard budget {_money(HARD_BUDGET_USD)}** for the benchmark; per provider cap {_money(PROVIDER_CAP_USD)}.",
          f"- Guard: {costs['budget_guard']}", "",
          "## Before any run (separate owner authorization)", "",
          "1. Owner reviews this design and decides the Google slot.",
          "2. Resolve OpenAI open items (effort 'low' accepted; returned model string; account access).",
          "3. Owner supplies keys via environment variables; no account creation or purchase by the agent.",
          "4. A runner is written and reviewed separately; it must re-verify every hash in "
          "benchmark_frozen_config.json before the first call.", ""]
    return "\n".join(L)


def privacy_md() -> str:
    L = [f"# Data privacy review — verified {VERIFIED_ON}", "",
         "What would leave the machine: the frozen RC3 instruction and 12 rebased, anonymised C payloads "
         "(index-rebased prices, rebased volume, relative t; no tickers, dates, account or personal data). Nothing "
         "else (no outputs, grades, unblinding, controls, keys).", "",
         "| Provider | Training on API data | Retention | Notes |", "|---|---|---|---|",
         "| OpenAI | Not used unless opted in | Abuse-monitoring logs up to 30 days; Responses application state "
         "30 days unless store=false | Design sets store=false; ZDR needs approval |",
         "| Anthropic | Not used without express permission | Fable 5.2 is a Covered Model: 30-day retention "
         "required; flagged content up to 2 years | ZDR not available for this model unless authorized |",
         "| Google (BLOCKED) | Paid tiers: not used to improve products; Contributor tier: used | — | Never use the "
         "Contributor tier |", "",
         "## Keys", "",
         f"- Supplied only through environment variables: {', '.join(sorted(KEY_ENV.values()))}.",
         "- Never printed, never written to source, JSON configs or logs; all logged strings pass `redact()` "
         "(exact env values + known key shapes).",
         "- The design reports key presence only as SET/MISSING, and only on demand; it never reads them otherwise.",
         "", "## Account actions", "",
         "- No account creation, no subscription or credit purchase, no API call was made for this design.", ""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def write_design() -> None:
    out = design_dir()
    files = build()
    if out.exists():
        sys.exit(f"STOP: {out} exists; design is write-once (use verify)")
    out.mkdir(parents=True)
    for n in OUTPUTS:
        with (out / n).open("x", encoding="utf-8", newline="\n") as f:
            f.write(files[n])
    print(f"[api-bench] design written to {out}")
    for n in OUTPUTS:
        print(f"  {n} {_sha((out / n).read_bytes())}")


def verify() -> None:
    out = design_dir()
    files = build()
    same = {n: (out / n).is_file() and (out / n).read_text(encoding="utf-8") == files[n] for n in OUTPUTS}
    cfg = json.loads(files["benchmark_frozen_config.json"])
    prot_ok = rc3.protected_hashes() == cfg["protected_sha256"]
    extra = sorted(p.name for p in out.iterdir()) if out.is_dir() else []
    print(f"artifacts_match={all(same.values())} {[n for n, v in same.items() if not v]} protected_ok={prot_ok} "
          f"extra_files={sorted(set(extra) - set(OUTPUTS))}")
    if not (all(same.values()) and prot_ok and set(extra) == set(OUTPUTS)):
        sys.exit(1)


def main() -> None:
    ap = argparse.ArgumentParser(description="paid-API benchmark design (no API calls)")
    ap.add_argument("command", choices=("design", "verify"))
    (write_design if ap.parse_args().command == "design" else verify)()


if __name__ == "__main__":
    main()
