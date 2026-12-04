"""PROPOSED amendment 01 to the Anthropic-only benchmark: transport = httpx instead of the Anthropic SDK.

Offline, write-once. It changes NO frozen value (model, effort, max_tokens, anthropic-version, request bodies,
budget, evaluator, thresholds). It documents one deviation from anthropic_runner_spec.md ("SDK max_retries=0") and
stays PROPOSED until the owner approves it explicitly at run time with
`--approve-transport-amendment <sha256 of anthropic_amendment_01_transport.json>`. Nothing here approves it.

    python scripts/ai_utility_anthropic_amendment_01.py write     # once
    python scripts/ai_utility_anthropic_amendment_01.py verify
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ar = _load("auar_am01", "scripts/ai_utility_anthropic_run.py")
ab, bm = ar.ab, ar.bm

SCRIPT_REL = "scripts/ai_utility_anthropic_amendment_01.py"
AMENDMENT_ID = "anthropic-only-benchmark-v1/amendment-01-transport"
STATUS = "PROPOSED_REQUIRES_OWNER_APPROVAL"
MD_NAME = "anthropic_amendment_01_transport.md"
OUTPUTS = (ar.AMENDMENT_JSON, MD_NAME)

# The exact files the amendment is written against; any change to them voids the amendment (runner checks this).
PINNED = (ar.SCRIPT_REL, ab.SCRIPT_REL, bm.SCRIPT_REL, *(f"design/{n}" for n in ab.OUTPUTS))


def amendment_dir() -> Path:
    return ab.design_dir() / ar.AMENDMENT_DIR


def httpx_version() -> str:
    import httpx
    return httpx.__version__


def sdk_available() -> bool:
    return importlib.util.find_spec("anthropic") is not None


def build() -> dict[str, str]:
    with bm.no_network():
        cfg = json.loads(ar.config_path().read_text(encoding="utf-8"))
        pins = {rel: bm._sha(ar.pin_path(rel).read_bytes()) for rel in PINNED}
        a = {
            "amendment_id": AMENDMENT_ID, "status": STATUS, "owner_approval": None,
            "approval_mechanism": "run --authorized-by-owner --config-sha256 <sha256 of anthropic_frozen_config.json> "
                                  "--approve-transport-amendment <sha256 of this file>; never a default",
            "amends": "anthropic_runner_spec.md, 'Each call' step 4: 'SDK max_retries=0'",
            "deviation": "requests are sent with httpx (raw HTTPS POST to the frozen URL) instead of the official "
                         "`anthropic` Python SDK",
            "reason": {"anthropic_sdk_importable_in_venv": sdk_available(),
                       "installing_requires_network": True,
                       "network_and_installs_prohibited_in_offline_phase": True,
                       "httpx_installed_version": httpx_version()},
            "unchanged": {"model": cfg["request_template"]["body"]["model"],
                          "max_tokens": cfg["request_template"]["body"]["max_tokens"],
                          "output_config": cfg["request_template"]["body"]["output_config"],
                          "anthropic_version": cfg["request_template"]["headers"]["anthropic-version"],
                          "url": cfg["request_template"]["url"],
                          "rc3_request_sha256": cfg["selection"]["rc3_request_sha256"],
                          "hard_budget_usd": cfg["budget"]["hard_budget_usd"],
                          "timeout_s": cfg["client"]["timeout_s"], "stream": cfg["client"]["stream"],
                          "frozen_identity": cfg["frozen_identity"],
                          "frozen_config_sha256": bm._sha(ar.config_path().read_bytes())},
            "transport_behaviour": {
                "retries": "0 (httpx.HTTPTransport(retries=0); httpx has no request-level retry)",
                "redirects": "not followed",
                "timeout_s": cfg["client"]["timeout_s"], "streaming": False,
                "body": "the frozen body serialised once; its sha256 is logged in the IN_FLIGHT row",
                "headers_sent": "the three frozen headers (key value read from ANTHROPIC_API_KEY at call time) plus "
                                "httpx transport defaults: host, accept, accept-encoding, connection, user-agent, "
                                "content-length",
                "response": "raw body persisted once (redacted), parsed strictly by the runner without repair"},
            "differences_from_sdk": [
                "no SDK-added headers (SDK user-agent and x-stainless-* telemetry headers) — neither is part of the "
                "frozen request",
                "SDK exception classes are replaced by the runner's own classification: HTTP status + API error "
                "type, Timeout, ConnectionError, MALFORMED_RESPONSE",
                "response objects are plain JSON, not SDK models; usage and stop_reason fields are read by name",
                "SDK default retries (non-zero) are not a risk because no SDK is used",
            ],
            "effect_on_results": "none intended: model, settings, request bytes, evaluator, decision rule and budget "
                                 "are identical; only the client library differs",
            "alternatives": [
                {"option": "approve this amendment", "consequence": "run with httpx as implemented and tested"},
                {"option": "reject; use the SDK", "consequence": "owner installs a pinned `anthropic` version on the "
                 "run machine (network needed), and an SDK transport plus offline tests must be added and reviewed "
                 "before authorization; that is new work, not part of this amendment"},
                {"option": "defer", "consequence": "benchmark stays unauthorized"}],
            "applies_to_sha256": pins,
            "generator": SCRIPT_REL,
        }
    md = "\n".join([
        "# Proposed amendment 01 — transport (httpx instead of the Anthropic SDK)", "",
        f"**Status: {STATUS}.** Owner approval: none. This document approves nothing.", "",
        "## What changes", "",
        "`anthropic_runner_spec.md` says requests go through the official SDK with `max_retries=0`. The SDK is not "
        "installed in the venv and installing it needs network access, which the offline phase forbids. The runner "
        "therefore sends the frozen request with `httpx` (retries 0, no redirects, timeout "
        f"{cfg['client']['timeout_s']} s, non-streaming).", "",
        "## What does not change", "",
        f"- model `{a['unchanged']['model']}`, max_tokens {a['unchanged']['max_tokens']}, effort "
        f"`{a['unchanged']['output_config']['effort']}`, anthropic-version `{a['unchanged']['anthropic_version']}`",
        "- the 12 request bodies (frozen hashes), the evaluator, amendment-01 decision rule and thresholds",
        f"- the ${a['unchanged']['hard_budget_usd']:.2f} hard budget and the per-call guard; no retries, repairs or "
        "re-prompts", "",
        "## Differences from the SDK", "",
        *[f"- {d}" for d in a["differences_from_sdk"]], "",
        "## Owner decision", "",
        *[f"- **{x['option']}** — {x['consequence']}" for x in a["alternatives"]], "",
        "To approve, pass `--approve-transport-amendment <sha256 of anthropic_amendment_01_transport.json>` together "
        "with the run authorization. The amendment is pinned to the exact runner, design scripts and design files "
        "listed in `applies_to_sha256`; if any of them changes, the runner refuses it.", ""])
    return {ar.AMENDMENT_JSON: bm._json(a), MD_NAME: md}


def write() -> None:
    d = amendment_dir()
    files = build()
    if d.exists():
        raise SystemExit(f"STOP: {d} exists; the amendment is write-once")
    d.mkdir()
    for n in OUTPUTS:
        with (d / n).open("x", encoding="utf-8", newline="\n") as f:
            f.write(files[n])
        print(f"  {n} {bm._sha((d / n).read_bytes())}")


def verify() -> bool:
    d = amendment_dir()
    on_disk = json.loads((d / ar.AMENDMENT_JSON).read_text(encoding="utf-8"))
    files = build()
    # The reason block reflects the environment at write time; everything else must rebuild byte-equal.
    rebuilt = json.loads(files[ar.AMENDMENT_JSON])
    rebuilt["reason"] = on_disk["reason"]
    same_json = (bm._json(rebuilt) == (d / ar.AMENDMENT_JSON).read_text(encoding="utf-8")
                 and (d / MD_NAME).read_text(encoding="utf-8") == files[MD_NAME])
    pins_ok, bad = ar.amendment_pins_ok()
    extra = sorted(set(p.name for p in d.iterdir()) - set(OUTPUTS))
    ok = same_json and pins_ok and not extra and on_disk["status"] == STATUS and on_disk["owner_approval"] is None
    print(f"amendment_matches={same_json} pins_ok={pins_ok} {bad} extra={extra} status={on_disk['status']} "
          f"sha256={bm._sha((d / ar.AMENDMENT_JSON).read_bytes())}")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Proposed Anthropic amendment 01 (offline)")
    ap.add_argument("command", choices=("write", "verify"))
    a = ap.parse_args()
    if a.command == "write":
        write()
    else:
        sys.exit(0 if verify() else 1)


if __name__ == "__main__":
    main()
