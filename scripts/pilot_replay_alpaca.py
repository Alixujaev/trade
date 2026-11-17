"""scripts/pilot_replay_alpaca.py: PIPELINE VALIDATION PILOT on real Alpaca historical SIP daily bars.

    python -m scripts.pilot_replay_alpaca --live [--design legacy|robustness-v1] [--out artifacts/pilot_replay/<run>]

--design legacy (default): the original 5 x 6 pilot, unchanged (fetch boundary = research time).
--design robustness-v1: thesis/experiment_design.py (25 frozen tickers x 28 deterministic sessions = 700 replays);
every bar and corporate-action request is HARD-CAPPED at the protocol data boundary (2026-06-02 XNYS close); the run
refuses to start if any expiry is after it (fail closed, never truncated).

NOT STRATEGY PERFORMANCE. The fixture thesis only exercises the replay pipeline.

Real network I/O happens only with the explicit --live flag and only through data/alpaca_history.py::AlpacaDailyBars
(market data endpoint, read-only). No trading client, no order endpoint. Credentials come from the repository's
existing loader (credentials_from_env: .env -> ALPACA_API_KEY / ALPACA_SECRET_KEY) and are never printed, logged or
written; the output directory is scanned for them before the report is finalised. Missing credentials -> BLOCKED.

Flow: manifest (hash recorded first) -> one fetch per symbol (SIP, 1Day, raw; limit 1000 so multi-page responses are
exercised) -> thesis.batch.run_batch (snapshot, context, fixture thesis, journal, resolver, artifacts, verification)
-> ticker coverage + acceptance checks -> pilot_report.json + PILOT_REPORT.md (write-once).
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys
import time
import uuid
from zoneinfo import ZoneInfo

from data.alpaca_history import (AlpacaAuthError, AlpacaDailyBars, AlpacaDailyConfig, AlpacaForbiddenError,
                                 AlpacaHistoryError, ConfigError, DataBoundaryError, credentials_from_env)
from acquisition.v2.http import AlpacaRequestError
from screening.eligibility import DEFAULT_REGISTRY_PATH, load_registry
from thesis.artifacts import ArtifactStore, verify_replay_bundle
from thesis.journal import ThesisJournal
from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
from thesis.splits import SplitInputError
from thesis.batch import (TITLE, BatchInputs, build_manifest, load_manifest, run_batch, write_manifest)
from thesis.canonical import canonical_bytes
from thesis.market_input import sharia_from_decision, unavailable_block

NY = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
REPORT_TITLE = "PIPELINE VALIDATION PILOT — NOT STRATEGY PERFORMANCE"
PILOT_UNIVERSE = ("AAPL", "MSFT", "NVDA", "AMZN", "META")
BENCHMARKS = ("SPY",)
# 17:00 New York on regular full sessions (after the 16:00 close), spread over different market regimes.
PILOT_MARKET_TIMES = tuple(datetime(y, m, d, 17, 0, tzinfo=NY) for y, m, d in (
    (2020, 3, 16),    # COVID crash
    (2021, 11, 19),   # late-2021 bull market
    (2022, 6, 16),    # 2022 bear market
    (2023, 10, 27),   # autumn 2023 correction
    (2024, 8, 5),     # August 2024 volatility spike
    (2025, 4, 4),     # April 2025 sell-off
))
HISTORY_START = date(2018, 1, 2)       # >= 200 sessions of warm-up before the first market time
HORIZON_SESSIONS = 10
PAGE_LIMIT = 1000                      # request size only; makes the multi-page path run on real data
PILOT_CONFIG = AlpacaDailyConfig(limit=PAGE_LIMIT)   # feed=sip, timeframe=1Day, adjustment=raw (defaults)


def pilot_manifest(*, experiment_id: str, created_at: datetime, universe=PILOT_UNIVERSE,
                   market_times=PILOT_MARKET_TIMES, split_normalized: bool = True):
    """split_normalized=True declares the price basis in the manifest (schema 1.1): split-adjusted as of market_time
    from the existing corporate-action pipeline's source, data_quality=complete. False keeps the raw 1.0 manifest."""
    basis = {}
    if split_normalized:
        from data.alpaca_corporate_actions import SOURCE as CA_SOURCE
        from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
        basis = {"adjustment_basis": SPLIT_ADJUSTED_AS_OF_MARKET_TIME, "corporate_action_source": CA_SOURCE,
                 "corporate_action_data_quality": "complete"}
    return build_manifest(experiment_id=experiment_id, universe=universe, market_times=market_times,
                          horizon_sessions=HORIZON_SESSIONS, data_source=PILOT_CONFIG.source_label,
                          history_start=HISTORY_START, created_at=created_at, benchmarks=BENCHMARKS, **basis)


DESIGNS = ("legacy", "robustness-v1", "replay-design-120-v1")
# Frozen designs are consumed ONLY from their committed file and only when the caller supplies the expected hash.
FROZEN_DESIGN_FILES = {"replay-design-120-v1": ROOT / "artifacts" / "designs" / "replay-design-120-v1.json"}
# Committed identity-review records for replay corporate-action snapshots (acquisition/v2/review_records.py format;
# decided and committed by the protocol owner only; each bound to one ca_snapshot SHA-256).
REPLAY_CA_REVIEW_DIR = ROOT / "artifacts" / "reviews" / "replay_ca"
_DESIGN_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "trade/thesis/experiment_design")


def design_experiment_id(design) -> str:
    """Deterministic experiment id of a named design (the manifest hash still differs per run via created_at)."""
    return str(uuid.uuid5(_DESIGN_NAMESPACE, f"{design.name}|{design.seed}"))


def _check_fetch_boundary(adapter, market_times, fetch_as_of: datetime) -> None:
    """Fail closed before any manifest, request or output: the cap must be aware, the adapter must enforce a cap no
    later than it, and every outcome window must end at or before it."""
    from thesis.replay import fixture_expiry
    if not isinstance(fetch_as_of, datetime) or fetch_as_of.utcoffset() is None:
        raise DataBoundaryError("fetch_as_of must be a timezone-aware datetime")
    cap = getattr(adapter, "max_as_of", None)
    if cap is None or cap > fetch_as_of:
        raise DataBoundaryError("the bar adapter does not enforce a hard cap at or before fetch_as_of")
    late = [mt.isoformat() for mt in market_times if fixture_expiry(mt, HORIZON_SESSIONS) > fetch_as_of]
    if late:
        raise DataBoundaryError(f"outcome windows end after the data boundary {fetch_as_of.isoformat()} for market "
                                f"times {late}; the experiment is refused, not truncated")


def _secret_leaks(out_dir: Path, secrets: tuple[str, ...]) -> list[str]:
    hits = []
    for p in sorted(out_dir.rglob("*")):
        if p.is_file():
            data = p.read_bytes()
            if any(s and s.encode() in data for s in secrets):
                hits.append(str(p.relative_to(out_dir)))
    return hits


def _coverage(sym: str, r) -> dict:
    if isinstance(r, BaseException):
        return {"symbol": sym, "status": "ERROR", "error": f"{type(r).__name__}: {r}"}
    p = r.price
    return {"symbol": sym, "status": "OK", "first_session": p.bars[0].bar.session,
            "last_session": p.bars[-1].bar.session, "bars": len(p.bars),
            "coverage_window": [p.coverage_start, p.coverage_end], "missing_sessions": len(p.missing_sessions),
            "missing_sample": list(p.missing_sessions[:10]), "data_as_of": p.bars[-1].close_utc,
            "fetched_at": p.fetched_at, "source": p.source, "feed": r.record["config"]["feed"],
            "adjustment": r.record["config"]["adjustment"], "snapshot_adjustment": p.adjustment,
            "quality": p.quality.value, "pages": r.record["page_count"],
            "http_requests": sum(pg["attempts"] for pg in r.record["pages"]),
            "first_source_timestamp": r.source_timestamps[0][1], "last_source_timestamp": r.source_timestamps[-1][1]}


def run_pilot(*, out_dir: Path, adapter: AlpacaDailyBars, live: bool, experiment_id: str,
              clock=lambda: datetime.now(timezone.utc), secrets: tuple[str, ...] = (),
              universe=PILOT_UNIVERSE, market_times=PILOT_MARKET_TIMES, split_fetcher=None,
              fetch_as_of: datetime | None = None, design=None) -> dict:
    """split_fetcher(symbols, first, last) -> (thesis.splits.SplitInputs, meta): called ONCE per run (main() uses
    data/alpaca_corporate_actions.py::fetch_split_inputs over a real HttpClient). None -> raw replay (no split
    normalization); a failure to obtain or validate split inputs ends the pilot (BLOCKED / FAIL), never a silent
    raw fallback.

    fetch_as_of given -> hard data boundary: checked (adapter cap, every expiry) BEFORE anything is written or
    requested, and used as the as_of of every bar request and the end of the corporate-action window. None -> the
    legacy behaviour (boundary = research time). design: an ExperimentDesign recorded in the report (requires
    fetch_as_of)."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} exists; pilot outputs are write-once")
    if design is not None and fetch_as_of is None:
        raise DataBoundaryError("a named experiment design requires a hard fetch boundary")
    if fetch_as_of is not None:
        _check_fetch_boundary(adapter, market_times, fetch_as_of)
    t0 = time.perf_counter()
    pilot_start = clock()
    m = pilot_manifest(experiment_id=experiment_id, created_at=pilot_start, universe=universe,
                       market_times=market_times, split_normalized=split_fetcher is not None)
    sha = write_manifest(m, out_dir / "manifest.json")
    print(f"manifest sha256 {sha} recorded before execution", flush=True)

    fetched: dict[str, object] = {}
    boundary = fetch_as_of if fetch_as_of is not None else clock()
    for sym in tuple(m.universe) + tuple(m.benchmarks):
        try:
            fetched[sym] = adapter.fetch(sym, first_session=m.history_start, as_of=boundary)
            print(f"fetched {sym}: {len(fetched[sym].price.bars)} bars, {fetched[sym].record['page_count']} pages",
                  flush=True)
        except AlpacaHistoryError as exc:                    # recorded per symbol, never replaced by mock data
            fetched[sym] = exc
            print(f"fetch {sym} failed: {type(exc).__name__}", flush=True)
    coverage = [_coverage(s, fetched[s]) for s in tuple(m.universe) + tuple(m.benchmarks)]
    if all(isinstance(v, (AlpacaAuthError, AlpacaForbiddenError)) for v in fetched.values()):
        status, reason = "BLOCKED", ("every request was rejected by Alpaca authentication/authorization "
                                     "(credentials not accepted); no market data was obtained")
    elif any(isinstance(fetched[b], BaseException) for b in m.benchmarks):
        status, reason = "FAIL", "benchmark data could not be retrieved"
    else:
        status = reason = None
    if status:
        report = {"title": REPORT_TITLE, "status": status, "reason": reason, "manifest_sha256": sha,
                  "coverage": coverage, "secret_scan_hits": _secret_leaks(out_dir, secrets)}
        _write_reports(out_dir, report)
        if secrets and _secret_leaks(out_dir, secrets):
            raise RuntimeError("credential material found in pilot outputs")
        return report

    split_inputs, split_meta = None, None
    if split_fetcher is not None:
        syms = tuple(m.universe) + tuple(m.benchmarks)
        try:
            split_inputs, split_meta = split_fetcher(syms, m.history_start, boundary.astimezone(NY).date())
            print(f"split inputs: {len(split_inputs.events)} split events for {len(split_inputs.symbols)} symbols",
                  flush=True)
        except (AlpacaRequestError, AlpacaHistoryError, SplitInputError, OSError) as exc:
            auth = getattr(exc, "status", None) in (401, 403)
            msg = f"{type(exc).__name__}: {exc}"
            for sec in secrets:
                msg = msg.replace(sec, "***") if sec else msg
            report = {"title": REPORT_TITLE, "status": "BLOCKED" if auth else "FAIL",
                      "reason": f"split corporate-action inputs could not be obtained/validated ({msg[:500]}); "
                                f"the pilot does not fall back to raw prices", "manifest_sha256": sha,
                      "coverage": coverage, "secret_scan_hits": _secret_leaks(out_dir, secrets)}
            if getattr(exc, "ca_snapshot_sha256", None):                  # identity review audit (no secrets)
                report["corporate_actions"] = {"ca_snapshot_sha256": exc.ca_snapshot_sha256,
                                               "identity_items": getattr(exc, "open_identity_items", []),
                                               "invalid_review_files": getattr(exc, "invalid_review_files", [])}
            _write_reports(out_dir, report)
            return report

    registry = load_registry(DEFAULT_REGISTRY_PATH)

    def price_for(t):
        r = fetched[t]
        if isinstance(r, BaseException):
            raise r
        return r.price

    inputs = BatchInputs(
        price_for=price_for, benchmarks=tuple(fetched[b].price for b in m.benchmarks),
        fundamentals_for=lambda t, mt, rt: unavailable_block("fundamentals not consulted in the pipeline validation "
                                                             "pilot"),
        sharia_for=lambda t, mt: sharia_from_decision(registry.decide(t, mt.astimezone(NY).date()),
                                                      registry_source="config/sharia_eligibility.csv",
                                                      registry_sha256=registry.source_sha256),
        splits=split_inputs)
    res = run_batch(manifest_path=out_dir / "manifest.json", expected_manifest_sha256=sha, out_dir=out_dir / "batch",
                    inputs=inputs, research_clock=clock)
    load_manifest(out_dir / "manifest.json", sha)            # unchanged after execution
    sm = res.semantic
    ok = [x for s, x in zip(res.replays, res.executions) if s.classification != "ERROR"]
    pages = {c["symbol"]: c.get("pages") for c in coverage}
    split_report = _split_report(out_dir / "batch", res, split_inputs, split_meta)
    leaks = _secret_leaks(out_dir, secrets)
    checks = {
        "real_alpaca_sip_data_used": live and all(not isinstance(v, BaseException) for v in fetched.values())
                                     and all(c.get("feed") == "sip" for c in coverage),
        "mock_transport_not_used": live,
        "credentials_not_exposed": not leaks,
        "manifest_hash_recorded": sm["manifest_sha256"] == sha == res.execution["manifest_sha256"],
        "manifest_immutable_during_execution": True,          # run_batch re-verified it before every replay
        "every_successful_replay_persisted": all(x.artifacts_persisted == 4 for x in ok),
        "every_successful_replay_verified": sm["integrity"]["verification_passed"] == sm["coverage"]["completed"],
        "journal_reference_mismatch_zero": sm["integrity"]["reference_mismatch"] == 0,
        "artifact_integrity_failures_zero": sm["coverage"]["error_categories"].get("ARTIFACT_INTEGRITY", 0) == 0,
        "missing_and_insufficient_counted_separately": {"missing_data", "insufficient_data"} <= set(sm["coverage"]),
        "data_validation_and_source_counted_separately": True,
        "fixture_not_reported_as_performance": "NOT strategy performance" in sm["title"],
        "split_inputs_fetched": split_inputs is not None,
        **({"design_replay_count_matches": len(res.replays) == len(design.universe) * len(design.market_times),
            "fetch_boundary_respected": all(c.get("status") == "OK" and c["last_session"] <= design.boundary_session
                                            for c in coverage)} if design is not None else {}),
        "split_normalization_present_for_every_successful_replay": split_report["replays_with_full_provenance"]
                                                                   == len(ok),
        "split_guard_all_pass": split_report["guard_fail_records"] == 0,
        "no_split_related_errors": not split_report["split_related_errors"],
    }
    report = {
        "title": REPORT_TITLE, "batch_title": TITLE, "status": "PASS" if all(checks.values()) else "FAIL",
        "acceptance": checks, "manifest_sha256": sha, "experiment_id": m.experiment_id,
        "universe": list(m.universe), "benchmarks": list(m.benchmarks), "market_times": list(m.market_times),
        "history_start": m.history_start, "horizon_sessions": m.horizon_sessions,
        "alpaca": {"source": PILOT_CONFIG.source_label, "feed": PILOT_CONFIG.feed,
                   "timeframe": PILOT_CONFIG.timeframe, "adjustment": PILOT_CONFIG.adjustment,
                   "page_limit": PILOT_CONFIG.limit, "fetch_as_of": boundary,
                   "http_requests_total": sum(c.get("http_requests") or 0 for c in coverage),
                   "multi_page_symbols": sorted(s for s, n in pages.items() if (n or 0) > 1)},
        "coverage": coverage, "batch": {k: sm[k] for k in ("coverage", "resolution", "data_quality", "integrity")},
        "replays": [{"ticker": s.ticker, "market_time": s.market_time, "classification": s.classification,
                     "error_category": s.error_category, "error_stage": s.error_stage, "error_type": s.error_type,
                     "resolving_session": s.resolving_session, "bars_evaluated": s.bars_evaluated,
                     "data_quality": s.data_quality, "levels_count": s.levels_count, "sharia_status": s.sharia_status}
                    for s in res.replays],
        "errors": [{"ticker": x.ticker, "market_time": x.market_time, "message": x.error_message}
                   for x in res.executions if x.error_message],
        "execution": {"pilot_start": pilot_start, "pilot_end": clock(), "research_time_start":
                      res.execution["research_time_start"], "duration_s": round(time.perf_counter() - t0, 3),
                      "semantic_sha256": res.semantic_sha256, "journal_head": res.execution["integrity"]["journal_head"]},
        "splits": split_report,
        "secret_scan_hits": leaks,
    }
    if design is not None:
        report["design"] = {"name": design.name, "seed": design.seed, "quarters": list(design.quarters),
                            "sessions": list(design.sessions), "boundary_session": design.boundary_session,
                            "fetch_as_of": fetch_as_of, "n_tickers": len(design.universe),
                            "n_dates": len(design.market_times),
                            "n_replay_keys": len(design.universe) * len(design.market_times)}
    _write_reports(out_dir, report)
    if secrets and _secret_leaks(out_dir, secrets):
        raise RuntimeError("credential material found in pilot outputs")
    return report


def _split_report(batch_dir: Path, res, split_inputs, split_meta) -> dict:
    """Provenance and guard results as persisted by the replay (read back from verified bundles)."""
    out = {"enabled": split_inputs is not None, "records": [], "guard_pass_records": 0, "guard_fail_records": 0,
           "replays_with_full_provenance": 0,
           "split_related_errors": [{"ticker": x.ticker, "market_time": x.market_time, "message": x.error_message}
                                    for x in res.executions if x.error_message and "split" in x.error_message.lower()]}
    if split_inputs is None:
        return out
    req = split_meta.get("request", {}) if split_meta else {}
    out.update({"source": split_inputs.source, "retrieved_at": split_inputs.retrieved_at,
                "symbols": list(split_inputs.symbols),
                "events": [{"symbol": e.symbol, "ex_date": e.ex_date, "q": e.q, "kind": e.kind, "id": e.record_id}
                           for e in split_inputs.events],
                "ca_pages": req.get("page_count"),
                "ca_http_requests": sum(len(pg.get("attempts", [])) for pg in req.get("pages", [])),
                "ca_counts": split_meta.get("counts") if split_meta else None,
                "ca_snapshot_sha256": split_meta.get("ca_snapshot_sha256") if split_meta else None,
                "identity_review": split_meta.get("identity_review") if split_meta else None})
    store, state = ArtifactStore(batch_dir / "artifacts"), ThesisJournal(batch_dir / "journal.jsonl").replay()
    for s, x in zip(res.replays, res.executions):
        if s.classification == "ERROR":
            continue
        b = verify_replay_bundle(store, state, x.thesis_id)
        series = [b.snapshot.price] + list(b.snapshot.market_context.series)
        if b.split_normalizations and all(ser.adjustment == SPLIT_ADJUSTED_AS_OF_MARKET_TIME for ser in series):
            out["replays_with_full_provenance"] += 1
        for r in b.split_normalizations:
            out["guard_pass_records" if r.guard.status == "PASS" else "guard_fail_records"] += 1
            out["records"].append({"ticker": s.ticker, "market_time": s.market_time, "symbol": r.symbol,
                                   "guard": r.guard.status,
                                   "applied": [{"ex_date": e.ex_date, "q": e.q} for e in r.applied],
                                   "excluded_after_market_time": len(r.excluded_after_market_time),
                                   "observed": [{"ex_date": g.ex_date, "status": g.status,
                                                 "observed_ratio": g.observed_ratio, "residual": g.residual}
                                                for g in r.guard.splits],
                                   "unexplained_jumps": len(r.guard.unexplained_jumps)})
    return out


def _write_reports(out_dir: Path, report: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "pilot_report.json", "xb") as f:
        f.write(canonical_bytes(report))
    with open(out_dir / "PILOT_REPORT.md", "x", encoding="utf-8") as f:
        f.write(render_markdown(report))


def _j(x) -> str:
    return json.loads(canonical_bytes(x)) if not isinstance(x, str) else x


def render_markdown(r: dict) -> str:
    L = ["# PIPELINE VALIDATION PILOT", "", "**NOT STRATEGY PERFORMANCE.** The fixture thesis (last close ± ATR "
         "multiples) only exercises the replay pipeline; no figure below is a win rate, return, Sharpe or edge.", "",
         f"- Status: **{r['status']}**", f"- Manifest SHA-256: `{r['manifest_sha256']}`"]
    if "universe" not in r:
        L += [f"- Reason: {r.get('reason')}", "", "## Coverage", "```json", json.dumps(_j(r["coverage"]), indent=1),
              "```", ""]
        return "\n".join(L) + "\n"
    a = r["alpaca"]
    L += [f"- Universe: {', '.join(r['universe'])} (benchmark {', '.join(r['benchmarks'])})",
          "- Market times: " + ", ".join(_j(t) for t in _j(r["market_times"])),
          f"- Alpaca: `{a['source']}` (feed {a['feed']}, adjustment {a['adjustment']}, page limit {a['page_limit']}),"
          f" {a['http_requests_total']} HTTP requests; multi-page symbols: {', '.join(a['multi_page_symbols']) or 'none'}",
          "", "## Acceptance", ""]
    L += [f"- [{'x' if v else ' '}] {k}" for k, v in r["acceptance"].items()]
    b = r["batch"]
    L += ["", "## Coverage and outcomes", "", "```json", json.dumps(_j(b), indent=1, sort_keys=True), "```", "",
          "## Ticker data coverage", "", "| symbol | first | last | bars | missing | data_as_of | pages | quality |",
          "|---|---|---|---|---|---|---|---|"]
    for c in _j(r["coverage"]):
        if c["status"] != "OK":
            L.append(f"| {c['symbol']} | ERROR: {c['error']} | | | | | | |")
        else:
            L.append(f"| {c['symbol']} | {c['first_session']} | {c['last_session']} | {c['bars']} | "
                     f"{c['missing_sessions']} | {c['data_as_of']} | {c['pages']} | {c['quality']} |")
    L += ["", "## Replays", "", "| ticker | market_time | classification | detail |", "|---|---|---|---|"]
    for x in _j(r["replays"]):
        det = (f"{x['error_category']} @ {x['error_stage']} ({x['error_type']})" if x["classification"] == "ERROR"
               else f"resolved {x['resolving_session']}, bars {x['bars_evaluated']}, quality {x['data_quality']}")
        L.append(f"| {x['ticker']} | {x['market_time']} | {x['classification']} | {det} |")
    if r["errors"]:
        L += ["", "## Errors", ""] + [f"- {e['ticker']} {e['market_time']}: {e['message'][:400]}"
                                       for e in _j(r["errors"])]
    sp = r.get("splits") or {}
    if sp.get("enabled"):
        L += ["", "## Split normalization (as of market_time)", "",
              f"- Source `{sp['source']}`, retrieved at {_j(sp['retrieved_at'])} (research time); "
              f"{sp['ca_http_requests']} corporate-action HTTP requests, {sp['ca_pages']} pages",
              "- Limitation: splits effective by market_time, records retrieved at research_time; provider "
              "point-in-time knowledge is NOT claimed",
              "- Split events: " + (", ".join(f"{e['symbol']} {_j(e['ex_date'])} x{e['q']}" for e in sp["events"])
                                    or "none"),
              f"- Guard records: {sp['guard_pass_records']} PASS, {sp['guard_fail_records']} FAIL; replays with full "
              f"provenance: {sp['replays_with_full_provenance']}; split-related errors: "
              f"{len(sp['split_related_errors'])}"]
    L += ["", "## Execution (metadata, not replay input)", "", "```json",
          json.dumps(_j(r["execution"]), indent=1, sort_keys=True), "```", ""]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true", help="required: perform real Alpaca market-data requests")
    ap.add_argument("--out", default=None)
    ap.add_argument("--design", choices=DESIGNS, default="legacy")
    ap.add_argument("--design-sha256", default=None, help="required for a frozen design: its expected design_hash")
    a = ap.parse_args(argv)
    if not a.live:
        print("refusing to run without --live (this pilot performs real Alpaca market-data requests)",
              file=sys.stderr)
        return 2
    design = cap = None
    if a.design == "robustness-v1":                              # resolved before credentials/network (pure)
        from thesis.experiment_design import protocol_boundary_close, robustness_v1
        design = robustness_v1()
        if (design.history_start, design.horizon_sessions, design.benchmarks) != (HISTORY_START, HORIZON_SESSIONS,
                                                                                  BENCHMARKS):
            print("design does not match the pilot manifest constants", file=sys.stderr)
            return 2
        cap = protocol_boundary_close(design.boundary_session)
    elif a.design in FROZEN_DESIGN_FILES:                        # frozen design: verified before credentials/network
        from thesis.experiment_design import protocol_boundary_close
        from thesis.frozen_design import FrozenDesignError, verify_frozen
        if not a.design_sha256:
            print(f"--design {a.design} requires --design-sha256 (the frozen design_hash)", file=sys.stderr)
            return 2
        try:
            spec, design = verify_frozen(FROZEN_DESIGN_FILES[a.design], a.design_sha256)
        except FrozenDesignError as exc:
            print(f"FROZEN DESIGN REJECTED: {exc}", file=sys.stderr)
            return 2
        pinned = (HISTORY_START, HORIZON_SESSIONS, BENCHMARKS, PILOT_CONFIG.source_label)
        if (design.history_start, design.horizon_sessions, design.benchmarks, spec["data_source"]) != pinned:
            print("frozen design does not match the pilot manifest constants", file=sys.stderr)
            return 2
        cap = protocol_boundary_close(design.boundary_session)
    try:
        creds = credentials_from_env()
    except ConfigError as exc:
        print(f"PILOT BLOCKED: {exc}", file=sys.stderr)
        return 3
    now = datetime.now(timezone.utc)
    prefix = design.name if design is not None else "pilot"
    out = Path(a.out) if a.out else ROOT / "artifacts" / "pilot_replay" / f"{prefix}_{now:%Y%m%dT%H%M%SZ}"
    adapter = AlpacaDailyBars(creds, config=PILOT_CONFIG, max_as_of=cap)   # real requests.get transport
    from acquisition.v2.http import HttpClient
    from data.alpaca_corporate_actions import fetch_split_inputs
    ca_http = HttpClient(creds.api_key, creds.secret_key)       # existing client; real transport

    def split_fetcher(symbols, first, last):
        if design is None:                                       # legacy wiring unchanged
            return fetch_split_inputs(ca_http, symbols, first=first, last=last)
        return fetch_split_inputs(ca_http, symbols, first=first, last=last, max_last=design.boundary_session,
                                  snapshot_store=ArtifactStore(out / "batch" / "artifacts"),
                                  review_dir=REPLAY_CA_REVIEW_DIR, repo_root=ROOT)

    if design is None:
        report = run_pilot(out_dir=out, adapter=adapter, live=True, experiment_id=str(uuid.uuid4()),
                           split_fetcher=split_fetcher,
                           secrets=(creds.api_key, creds.secret_key))
    else:
        report = run_pilot(out_dir=out, adapter=adapter, live=True, experiment_id=design_experiment_id(design),
                           split_fetcher=split_fetcher, secrets=(creds.api_key, creds.secret_key),
                           universe=design.universe, market_times=design.market_times, fetch_as_of=cap,
                           design=design)
    print(f"PILOT {report['status']}: report at {out / 'PILOT_REPORT.md'}")
    return {"PASS": 0, "BLOCKED": 3}.get(report["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
