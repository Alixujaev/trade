"""backtest/oos_protocol.py: frozen historical blind-OOS protocol `breakout-retest-oos-v1` (definition only).

This module DEFINES the out-of-sample experiment for the existing V1 breakout-retest baseline. It never reads market
data, never runs the strategy and never produces a result. It only:
- builds the protocol spec from the repository's canonical sources (baseline runner constants, `config.settings`,
  `config.day_universe`, the pinned baseline run's config, the XNYS calendar);
- hashes it (SHA-256 of the canonical JSON, `thesis.canonical`, the same convention as
  `thesis/frozen_design.py`), writes it once, verifies it;
- refuses execution (`assert_executable`) until a separate, explicit governance approval record exists that matches
  the protocol hash and resolves every listed conflict, and not before the sealed forward capture time.

Sources: baseline spec `docs/breakout-retest-baseline-spec-2026-11-19.md` (strategy, execution, costs, §8 minimum
trades), next-open spec `docs/next-open-entry-experiment-spec-2026-11-20.md` §7 (0.05 R threshold), research
protocol v2 (`artifacts/day16/research-protocol-v2.md`), `acquisition/v2/contract.py` (forward window, fwd-gate2,
exposed sessions), and the 2026-11-22 OOS provenance audit (reported in-session; no repository file).
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess

import exchange_calendars
import pandas as pd

from backtest.v2.forward import lf_sha256
import config.settings as S
from config.day_universe import FROZEN_DAY_UNIVERSE
from thesis.canonical import canonical_bytes

ROOT = Path(__file__).resolve().parent.parent
_bspec = importlib.util.spec_from_file_location("breakout_retest_baseline", ROOT / "scripts" / "breakout_retest_baseline.py")
_brb = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(_brb)

EXPERIMENT_ID = "breakout-retest-oos-v1"
PROTOCOL_VERSION = "1.0"
SCHEMA_VERSION = "breakout-retest-oos-protocol/1"
FROZEN_FILES: tuple[str, ...] = _brb.FROZEN_FILES      # canonical list, reused (not redefined)
PARAMETERS: tuple[str, ...] = _brb.PARAMETERS          # canonical list, reused (not redefined)
BASELINE_RUN_DIR = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
GOVERNANCE_PENDING = "PENDING_GOVERNANCE_APPROVAL"
EXECUTION_BLOCKED = "OOS_EXECUTION_BLOCKED_PENDING_GOVERNANCE_APPROVAL"
EARLIEST_ACQUISITION = pd.Timestamp("2026-12-09 16:15", tz="America/New_York")
THRESHOLD_MEAN_NET_R = 0.05
MIN_CLOSED_TRADES = 30
FROZEN_PROTOCOL_HASH = "96a89af28d271f253d0c0e52fe9fe1b9e168b701177493fc0a7a1ec7a389ba7d"  # artifacts/designs/breakout-retest-oos-v1.json


class OOSProtocolError(ValueError):
    pass


class OOSExecutionBlocked(RuntimeError):
    pass


# ---------------------------------------------------------------- hashing / IO

def protocol_hash(spec: dict) -> str:
    return hashlib.sha256(canonical_bytes({k: v for k, v in spec.items() if k != "protocol_hash"})).hexdigest()


def frozen_bytes(spec: dict) -> bytes:
    return canonical_bytes(spec)


def _canon(obj):
    return json.loads(canonical_bytes(obj))


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def _sessions(start: str, end: str) -> list[str]:
    cal = exchange_calendars.get_calendar("XNYS")
    return [d.date().isoformat() for d in cal.sessions_in_range(start, end)]


# ---------------------------------------------------------------- spec

def generate() -> dict:
    """The complete protocol spec (with protocol_hash). Reads only repository code/config/pins and the calendar."""
    base_cfg = json.loads((BASELINE_RUN_DIR / "config.json").read_text(encoding="utf-8"))
    frozen_lf = {p: lf_sha256(ROOT / p) for p in FROZEN_FILES}
    if frozen_lf != base_cfg["frozen_files_sha256_lf"]:
        raise OOSProtocolError("strategy/engine files differ from the pinned baseline run; refuse to freeze")
    params = _canon({p: getattr(S, p) for p in PARAMETERS})
    if params != _canon(base_cfg["parameters"]):
        raise OOSProtocolError("parameters differ from the pinned baseline run; refuse to freeze")
    tickers = list(FROZEN_DAY_UNIVERSE)
    if tickers != base_cfg["universe"]:
        raise OOSProtocolError("universe differs from the pinned baseline run; refuse to freeze")
    window = _sessions("2026-10-08", "2026-11-22")
    formation = _sessions("2025-01-02", "2026-10-07")
    conflicts = [
        {"id": "forward_window_v2", "ref": "acquisition/v2/contract.py:111 (FORWARD_WINDOW); "
         "artifacts/day16/research-protocol-v2.md:158-169", "window": ["2026-10-08", "2027-01-07"],
         "rule": "research protocol v2 forward OOS window; no data dated after the freeze commit may be acquired or "
                 "inspected before the forward period has ended"},
        {"id": "fwd_gate2_seal", "ref": "acquisition/v2/contract.py:124 (fwd-gate2); "
         "artifacts/day26d/protocol-v2.2-amendment.md; artifacts/day27/protocol-v2.3-amendment.md",
         "window": ["2026-10-12", "2026-12-09"],
         "rule": "V2-MOM fwd-gate2 sealed; earliest capture 2026-12-09 16:15 America/New_York"},
        {"id": "exposed_sessions_day26c", "ref": "acquisition/v2/contract.py:126 (EXPOSED_SESSIONS); "
         "artifacts/day26c/day26c-forward-data-incident.md", "sessions": ["2026-10-08", "2026-10-09"],
         "rule": "sessions exposed in the DAY-26C incident (quarantined, never parsed); excluded from fwd-gate2. "
                 "They are inside this candidate window: governance must decide"},
        {"id": "day22_lockdown", "ref": "artifacts/day22/day22-protocol-owner-signoff-and-forward-oos-lockdown.md"
         ":138-157", "rule": "no forward market data acquired into the research cache; no forward-guided new "
                             "strategy variants; possible cross-family comparison with V2-MOM (same universe)"},
    ]
    spec = {
        "schema_version": SCHEMA_VERSION,
        "experiment_id": EXPERIMENT_ID,
        "protocol_version": PROTOCOL_VERSION,
        "name": "Historical blind OOS for the V1 breakout-retest baseline",
        "purpose": "Does the frozen baseline keep a positive NET expectancy on sessions after the research boundary "
                   "that were never used in its development? Definition only; no result is contained here.",
        "frozen_before_results": True,
        "execution_status": EXECUTION_BLOCKED,
        "governance": {
            "status": GOVERNANCE_PENDING,
            "conflicts": conflicts,
            "earliest_acquisition": "2026-12-09T16:15:00 America/New_York",
            "approval_record": {
                "path": "artifacts/designs/breakout-retest-oos-v1.approval.json (separate file; never edits this "
                        "protocol)",
                "required_fields": ["experiment_id", "protocol_hash", "decision", "approved_by", "approved_utc",
                                    "resolves"],
                "decision_value": "APPROVED",
                "resolves_must_include": sorted(c["id"] for c in conflicts),
            },
            "if_window_must_change": "a new protocol version with a new hash; this version is then never run",
        },
        "strategy": {
            "module": "strategy.breakout_retest",
            "function": "generate_breakout_retest_signals",
            "call": "generate_breakout_retest_signals on each df with repository defaults (require_trend=True), on each "
                    "ticker's full frame (formation history + window), exactly as scripts/breakout_retest_baseline.py",
            "git_sha_last_change": _git("log", "-1", "--format=%H", "--", *FROZEN_FILES),
            "baseline_run_git_commit": base_cfg["git_commit"],
            "baseline_run": "artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z",
            "baseline_spec": {"path": base_cfg["spec"]["path"], "sha256_lf": base_cfg["spec"]["sha256_lf"]},
            "frozen_files_sha256_lf": frozen_lf,
            "parameters": params,
            "parameter_hash": hashlib.sha256(canonical_bytes(params)).hexdigest(),
            "entry_rule": "close above a confirmed resistance zone with volume >= VOLUME_BREAKOUT_RATIO x MA, own trend "
                          "BULLISH; retest within RETEST_TOLERANCE_ATR_MULT x ATR in <= RETEST_MAX_BARS bars; "
                          "confirmation in <= CONFIRMATION_MAX_BARS bars (baseline spec §1/§3)",
            "stop_rule": "zone bottom - BREAKOUT_SL_ATR_MULT x ATR(ATR_PERIOD) (BREAKOUT_STOP_MODE)",
            "target_rule": "nearest resistance if R:R >= MIN_BREAKOUT_RR, else entry + BREAKOUT_TP_R_MULTIPLE x R",
        },
        "universe": {
            "source": "config.day_universe.FROZEN_DAY_UNIVERSE (= baseline config.json universe)",
            "tickers": tickers,
            "n": len(tickers),
            "hash": hashlib.sha256(canonical_bytes(tickers)).hexdigest(),
            "regime_symbol": "SPY (regime label and context only; not traded)",
            "order": "as listed; portfolio entry priority on the same session is (entry_ts, symbol)",
        },
        "temporal": {
            "training_boundary": "2026-06-02",
            "calendar": f"XNYS (exchange_calendars {exchange_calendars.__version__})",
            "provenance_segments": [
                {"id": "contaminated", "start": "2026-06-03", "end": "2026-09-04",
                 "basis": "legacy exit study (experiments/20260904_*.json, end 2026-09-03) and strategy development "
                          "commits 29dc03e..9b2c68f (2026-09-03..05)"},
                {"id": "unknown_provenance", "start": "2026-09-08", "end": "2026-10-07",
                 "basis": "live V1 scanner/bot use not recorded; research protocol v2 'Excluded' segment"},
            ],
            "candidate_oos_window": {
                "calendar_start": "2026-10-08", "calendar_end": "2026-11-22",
                "first_session": window[0], "last_session": window[-1], "n_sessions": len(window),
                "sessions": window,
            },
            "formation_history": {
                "first_session": formation[0], "last_session": formation[-1], "n_sessions": len(formation),
                "role": "signal formation / indicator warmup only; never evaluated; no entry before the window. "
                        "Range start = protocol v2 Stage F range start (acquisition/v2/contract.py:110)",
            },
            "entries": "signals whose entry_ts is a window session (backtest.baseline_data.segment_symbol_data)",
            "end_of_window": "frames truncated at the last window session close; open positions exit at that close "
                             "(end_of_data), as in the baseline segments",
            "fresh_start": "flat, 100,000 initial capital at the first window session",
        },
        "data": {
            "provider": "Alpaca market data v2, /v2/stocks/bars, timeframe 1Day, feed sip "
                        "(acquisition.v2.contract.DailyBarsConfig)",
            "series": "bars_all, as used by the baseline (backtest/baseline_data.py)",
            "snapshot": "one manifest-verified protocol-v2 snapshot (acquisition.v2.reevaluate.verify_snapshot) covering "
                        "2025-01-02 .. last window session for the 25 tickers + SPY; its manifest SHA-256 is pinned in "
                        "the run config before any strategy call",
            "loader_rules": "backtest.baseline_data.frame_from_snapshot_bars: refuse missing columns, non-UTC or "
                            "unsorted/duplicate index, NaN OHLCV, sessions after the boundary; never repair",
            "corporate_actions": "as embedded in the snapshot's bars_all series (baseline convention); corporate-action "
                                 "files recorded with the snapshot",
            "timezone": "UTC index; sessions per XNYS",
            "missing_data": "any ticker or session missing -> INVALID (fail closed); no forward-fill of bars",
            "duplicates": "INVALID",
            "symbol_mapping": "snapshot identity file; a ticker change or delisting -> INVALID (no substitution)",
            "acquisition_preconditions": "only after governance approval and not before "
                                         "2026-12-09T16:15 America/New_York",
        },
        "execution": {
            "signal_bar": "confirmation bar k",
            "fill": "signal_bar_close",
            "stop": "fills at the stop level, including gaps (baseline convention)",
            "target": "fills at the target level",
            "same_bar_stop_and_target": "stop_wins",
            "gap_diagnostic": "gap-through stops re-priced at the open reported descriptively (baseline metric)",
            "portfolio_config": "backtest.portfolio.PortfolioConfig defaults (exit_mode=fixed)",
            "sizing": "1% of realized equity / (entry - stop), equity cap, cash shrink; no leverage",
            "constraints": "max 10 concurrent positions, max 10% open risk, one position per symbol (exit-session lock)",
            "costs": {"NET": {"commission_pct": 0.0005, "slippage_pct": 0.0005},
                      "GROSS": {"commission_pct": 0.0, "slippage_pct": 0.0}},
        },
        "excluded_arms": ["next-open entry (next-open-v1) is a separate experiment and is not part of this protocol"],
        "metrics": {
            "primary": {"name": "mean_net_r", "cost_case": "NET",
                        "definition": "arithmetic mean over closed NET trades of pnl / (shares x (entry - stop)) "
                                      "(backtest.baseline_report.build_trade_frame net_r; metrics.net_r.mean_r)",
                        "aggregation": "all closed trades of all tickers in the window, one portfolio run"},
            "ci": {"method": "backtest.baseline_report.r_stats percentile bootstrap of the mean", "n_boot": 10000,
                   "seed": EXPERIMENT_ID, "role": "descriptive_only"},
            "secondary_descriptive": ["n_closed_trades", "mean_gross_r", "median_net_r", "net_win_rate",
                                      "profit_factor_r", "total_net_r", "max_drawdown_pct", "skipped_by_reason",
                                      "gap_through_stops", "exits_by_reason"],
            "treatments": {
                "degenerate_setup": "skipped by the engine; counted, never traded",
                "zero_trade_tickers": "kept in the universe; no exclusion",
                "ambiguous_same_bar": "stop_wins (existing rule)",
                "insufficient_trades": "INCONCLUSIVE (acceptance rule 2)",
                "missing_or_invalid_data": "INVALID",
            },
        },
        "acceptance": {
            "threshold_mean_net_r": THRESHOLD_MEAN_NET_R,
            "min_closed_trades": MIN_CLOSED_TRADES,
            "threshold_sources": [
                "docs/next-open-entry-experiment-spec-2026-11-20.md §7 (PASS iff mean net R > 0.05 R)",
                "docs/breakout-retest-baseline-report-2026-11-19.md §4/§6 (0.05 R edge-survival criterion)",
                "docs/breakout-retest-baseline-spec-2026-11-19.md §8 (fewer than 30 closed trades -> not classifiable)",
            ],
            "rules": [
                {"label": "INVALID", "if": "any integrity check fails (snapshot manifest, frozen file hashes, "
                                           "parameters, universe, window, network block, deterministic replay, "
                                           "baseline reconciliation)"},
                {"label": "INCONCLUSIVE", "if": "closed NET trades < 30"},
                {"label": "PASS", "if": "mean net R > 0.05"},
                {"label": "FAIL", "if": "mean net R <= 0.05"},
            ],
            "ci_role": "descriptive_only",
            "not_used": "buy-and-hold, CAGR, win rate and comparison with P1/P2 never enter the decision",
        },
        "pre_registered_power_note": {
            "source_segments": ["P1", "P2"],
            "expected_closed_trades_P1_rate": 214 / 1762 * len(window),
            "expected_closed_trades_P2_rate": 142 / 856 * len(window),
            "most_likely_label": "INCONCLUSIVE",
            "note": "pre-boundary trade rates (baseline P1 214/1762 sessions, P2 142/856) imply about 4-5 closed "
                    "trades in 32 sessions, far below the existing 30-trade minimum; recorded before any OOS data",
        },
        "anti_p_hacking": [
            "no change to strategy code or parameters (frozen file hashes and parameter hash enforced)",
            "no change to the universe or its order (universe hash)",
            "no change to entry, stop, target or exit rules",
            "no change to execution (fill, same-bar rule, gaps) and no switch to next-open",
            "no change to costs",
            "no change to the primary metric or its definition",
            "no change to the 0.05 R threshold or the 30-trade minimum",
            "no change to the window or exclusion of any session or ticker after acquisition",
            "the protocol is run exactly once; no rerun after seeing results",
            "any change after OOS data acquisition is a new experiment with a new id; this one is then reported as is",
            "no OOS data acquired or inspected before governance approval and the earliest acquisition time",
        ],
        "reproducibility": {
            "protocol_hash": "SHA-256 of canonical JSON (thesis.canonical) without protocol_hash",
            "run_config_must_record": ["protocol_hash", "git HEAD", "snapshot manifest SHA-256",
                                       "frozen_files_sha256_lf", "parameter_hash", "universe hash"],
            "determinism": "two in-process passes byte-identical; sockets blocked during the run",
        },
        "limitations": [
            "survivorship / hindsight universe: 25 present-day US mega/large caps chosen in 2026 (not point-in-time)",
            "short window: 32 sessions; most likely INCONCLUSIVE under the existing 30-trade minimum",
            "signal-close fill is optimistic (baseline weakness 1); next-open is not part of this protocol",
            "formation history includes contaminated (2026-06-03..09-04) and unknown-provenance (09-08..10-07) "
            "sessions, used for indicators only",
            "2026-10-08/09 were exposed in the DAY-26C incident (unparsed, quarantined); governance must rule",
            "overlap with the sealed V2-MOM forward window and the same universe",
            "daily bars only; intra-bar order unknown (stop-first)",
        ],
    }
    spec = _canon(spec)
    spec["protocol_hash"] = protocol_hash(spec)
    return spec


def write_frozen(path: Path | str) -> dict:
    spec = generate()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "xb") as f:                               # write-once
        f.write(frozen_bytes(spec))
    return spec


def verify_frozen(path: Path | str, expected_hash: str) -> dict:
    raw = Path(path).read_bytes()
    spec = json.loads(raw.decode("utf-8"))
    if canonical_bytes(spec) != raw:
        raise OOSProtocolError("protocol file is not in canonical form (modified)")
    h = protocol_hash(spec)
    if spec.get("protocol_hash") != h:
        raise OOSProtocolError(f"embedded protocol_hash {spec.get('protocol_hash')} != content hash {h} (tampered)")
    if h != expected_hash:
        raise OOSProtocolError(f"protocol hash {h} differs from the pinned {expected_hash}")
    return spec


# ---------------------------------------------------------------- execution guard and decision

def assert_executable(spec: dict, approval_path: Path | str, *, now: datetime, root: Path = ROOT,
                      pinned_hash: str | None = None) -> bool:
    """Raise OOSExecutionBlocked unless every precondition holds. Never acquires or reads market data."""
    pinned = FROZEN_PROTOCOL_HASH if pinned_hash is None else pinned_hash
    if spec.get("protocol_hash") != protocol_hash(spec) or spec["protocol_hash"] != pinned:
        raise OOSExecutionBlocked("protocol hash does not match the pinned frozen protocol")
    p = Path(approval_path)
    if not p.is_file():
        raise OOSExecutionBlocked(f"governance approval record missing: {p}")
    rec = json.loads(p.read_text(encoding="utf-8"))
    if rec.get("experiment_id") != spec["experiment_id"]:
        raise OOSExecutionBlocked("approval experiment_id does not match")
    if rec.get("protocol_hash") != spec["protocol_hash"]:
        raise OOSExecutionBlocked("approval protocol_hash does not match")
    if rec.get("decision") != "APPROVED":
        raise OOSExecutionBlocked("governance decision is not APPROVED")
    missing = set(spec["governance"]["approval_record"]["resolves_must_include"]) - set(rec.get("resolves", []))
    if missing:
        raise OOSExecutionBlocked(f"unresolved governance conflicts: {sorted(missing)}")
    if pd.Timestamp(now) < EARLIEST_ACQUISITION:
        raise OOSExecutionBlocked("before the earliest acquisition time 2026-12-09 16:15 America/New_York")
    current = {f: lf_sha256(Path(root) / f) for f in spec["strategy"]["frozen_files_sha256_lf"]}
    if current != spec["strategy"]["frozen_files_sha256_lf"]:
        raise OOSExecutionBlocked("a frozen file differs from the protocol")
    return True


def decide(*, n_closed_trades: int, mean_net_r: float | None, integrity_ok: bool) -> str:
    """Frozen acceptance order: INVALID -> INCONCLUSIVE -> PASS -> FAIL."""
    if integrity_ok is not True:
        return "INVALID"
    if n_closed_trades < MIN_CLOSED_TRADES or mean_net_r is None:
        return "INCONCLUSIVE"
    return "PASS" if mean_net_r > THRESHOLD_MEAN_NET_R else "FAIL"
