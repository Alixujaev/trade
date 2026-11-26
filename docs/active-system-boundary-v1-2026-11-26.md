# Active System Boundary v1 (2026-11-26)

> Owner decisions and the repository map that separates the active product from research and legacy code.
> Documentation only: no code, spec, artifact, parameter or data was changed by this record.
> Frozen contracts in `docs/specs/` take precedence over this file.

## 1. Owner decisions (recorded 2026-11-26)

| ID | Topic | Decision |
|---|---|---|
| D1 | Telegram bot / SMC scanner | **ARCHIVE.** The scanner is a parallel signal path, not the canonical Breakout-Retest execution path. It is not an active signal source. A future notification/operator layer may be rebuilt around canonical execution records (`execution/`) |
| D2 | Live universe and Sharia | **The 25 symbols are a CANDIDATE UNIVERSE ONLY** (an evidence identity, not automatically tradable). Boundary: candidate universe → Akinda / Sharia eligibility → `COMPLIANT` subset → Breakout-Retest. UNKNOWN, DRAFT-methodology and stale evidence are never tradable. The registry is owner-controlled; verdicts come only from verified Akinda evidence through an explicit owner update. The repository provides the schema and validation only |
| D3 | Live market data | **Canonical foundation: `acquisition/v2/bars_client.py` + `acquisition/v2/http.py`** (Alpaca SIP, 1Day, `adjustment=all`, deterministic HTTP/retry), because it matches the evidence semantics. Not implemented yet. Still open: readiness delay (LX-09), history window (OIM-04), the live adjustment-policy contract (OIM-03), runtime orchestration |
| D8 | Research archive strategy | **HYBRID A + C.** Frozen or cited paths stay where they are; hash-pinned files are never moved; frozen research contracts are not rewritten; historical research is labelled via this index and the README; only clearly unpinned legacy files may be moved later; bulk datasets stay external; Git keeps canonical evidence, specifications, manifests and reproducibility metadata |

Status of the other boundary items (not new owner decisions):

| ID | Topic | Status |
|---|---|---|
| D4 | Live risk / portfolio | Future NEW module (§5). Owner inputs still open: OIM-06 equity/cash source, LX-03 sizing reference price, OIM-05/LX-13 whole-share rounding, LX-11 pending orders vs limits |
| D5 | IBKR | Broker selected and mechanism frozen (`docs/specs/breakout-retest-live-execution-broker-policy-v1.json`). Adapter not implemented; LX-07, LX-08, LX-12.x, LX-14 open |
| D6 | V2-MOM paper runner (`paper/`) | Kept unchanged until the `fwd-gate2` seal (2026-12-09 16:15 America/New_York); archive only after that boundary |
| D7 | ORB | Historical. No formal gate; "Ready for the next ORB test: no" (`docs/strategy-evidence-inventory-2026-10-17.md:61`). Archive candidate |

## 2. Frozen boundary (never move or edit)

- The 14 `FROZEN_FILES` (`scripts/breakout_retest_baseline.py:50-55`, reused by `backtest/oos_protocol.py`): their paths and
  LF hashes are pinned in the baseline run config and the frozen OOS protocol:
  `strategy/breakout_retest.py`, `strategy/trend.py`, `strategy/types.py`, `backtest/portfolio.py`,
  `backtest/engine.py`, `backtest/metrics.py`, `config/settings.py`, `levels/support_resistance.py`,
  `levels/types.py`, `indicators/volume.py`, `indicators/ema.py`, `smc/signal.py`, `smc/types.py`, `smc/zones.py`.
- `docs/specs/*` (hash-pinned by `tests/test_breakout_retest_spec_v1.py` and `tests/test_live_execution_specs_v1.py`).
- `artifacts/designs/*` and the `FROZEN_ARTIFACT_PATHS` checked by `tests/test_breakout_retest_spec_v1.py`.
- `tests/conftest.py` `FROZEN_DIRS`: `data/cache/`, `artifacts/day08/`, `artifacts/day08b/`.
- Artifact folders read by tests (e.g. `artifacts/orb`, `day08b`, `day15`, `day25b`, `day26b`, `reviews`,
  `breakout_retest_baseline`); `scripts/research_data/vaults/*.json` (binary per `.gitattributes`).
- `backtest/v2/forward.py` (`lf_sha256`) and `thesis/canonical.py`: the hash functions behind the pins.
- `paper/` and `.github/workflows/paper-trading.yml` until after the V2-MOM seal (D6).
- Line references cited by frozen specs, e.g. `docs/multi-computer-continuation.md:103`.

Consequence: live settings must not be added to `config/settings.py`, and live risk logic must not be extracted by
editing `backtest/portfolio.py`.

## 3. Repository map

### ACTIVE PRODUCT
| Path | Role |
|---|---|
| `strategy/breakout_retest.py`, `strategy/trend.py`, `strategy/types.py` | Canonical strategy (`generate_breakout_retest_signals`) |
| `smc/signal.py`, `smc/types.py`, `smc/zones.py`, `smc/structure.py`, `smc/market_structure.py` | Strategy dependencies (imported by `strategy.breakout_retest`) |
| `levels/support_resistance.py`, `levels/types.py`, `indicators/atr.py`, `indicators/ema.py`, `indicators/volume.py` | Strategy dependencies |
| `screening/eligibility.py`, `config/sharia_eligibility.csv` | Fail-closed Sharia gate; registry currently empty |
| `signals/payload.py` (`compute_signal_id`) | Signal identity formula reused by `execution/identity.py` |
| `execution/` | Execution Core v1 (identity, state machine, store, commit points, broker port, fake broker) |

### ACTIVE SUPPORT
| Path | Role |
|---|---|
| `config/settings.py`, `config/day_universe.py` | Frozen parameters; candidate-universe identity (D2) |
| `backtest/portfolio.py`, `backtest/engine.py`, `backtest/metrics.py` | Reference for the canonical risk rules (frozen; read, never edit) |
| `backtest/v2/forward.py`, `thesis/canonical.py` | Hash scheme |
| `acquisition/v2/bars_client.py`, `acquisition/v2/http.py` (+ `contract`, `sessions`, `ca_client`) | Market-data foundation (D3) |
| `acquisition/akinda/*` | Sharia evidence tooling (D2) |
| `docs/specs/*` | Canonical contracts |

### FUTURE PRODUCT (not implemented)
Sharia registry content (owner + Akinda), live daily-bar provider (D3), live risk gate (§5), runtime orchestrator,
IBKR adapter, reconciliation, IBKR paper trading, small real-money validation.

### RESEARCH / HISTORICAL EVIDENCE (kept in place; not active runtime)
| Area | Paths | Status |
|---|---|---|
| Breakout-Retest evidence | `backtest/baseline_data.py`, `baseline_report.py`, `oos_protocol.py`, `regime_forward_protocol.py`; `scripts/breakout_retest_baseline.py`, `freeze_oos_protocol.py`, `freeze_regime_forward_protocol.py`; `scripts/research_data/`; `artifacts/designs`, `artifacts/breakout_retest_baseline` | Evidence for the strategy spec; OOS / forward PAUSED |
| Breakout-Retest diagnostics | `backtest/concentration_robustness.py`, `loss_clustering*.py`, `portfolio_constraint.py`, `regime_dependence.py`, `next_open*.py` + scripts, docs, artifacts | CLOSED; cited by the strategy spec |
| Protocol-v2 data pipeline | `acquisition/` (except the D3 foundation), `backtest/v2/*`, `thesis/*` | Evidence infrastructure |
| V2-MOM / V2-STR research and paper runner | `backtest/v2/*`, `scripts/day25*`, `day26*`, `day29*`, `day30*`, `v2mom_concentration_audit.py`; `paper/`, `.github/workflows/paper-trading.yml` | Sealed until 2026-12-09 16:15 ET (D6) |
| Replay research | `thesis/replay*`, `market_input*`, `batch`, `sample_design`, `splits`; `scripts/pilot_replay_alpaca.py`, `analyze_replay_experiment.py`, `freeze_replay_design.py`, `analyze_date_clusters.py`, `sample_design_feasibility.py`; `data/alpaca_history.py`, `data/alpaca_corporate_actions.py` | HISTORICAL; bulk data external (`docs/external-artifacts/pilot_replay-manifest.csv`) |

### LEGACY / ARCHIVE CANDIDATE (closed; evidence kept)
| Area | Paths | Status |
|---|---|---|
| Day-trading research (DAY-04..12) | `strategy/day/*`; in `backtest/`: day_engine, day_types, execution, session_gate, stock_in_play, time_window, frequency_cap, dynamic_stop*, volatility_stop, breakeven_05, exit_decomposition, failure_analysis, index_regime, multi_symbol, multi_types; `scripts/backtest_day_*`, `analyze_day_*`, `benchmark_day_engine.py`, `rebaseline_day15h.py`; `signals/day_scanner.py` | CLOSED |
| ORB | `strategy/day/orb*.py`, `backtest/orb_engine.py`, `orb_snapshot_input.py`, `paper_orb/`, `data/earnings.py`, `config/earnings_calendar*.csv`, `scripts/backtest_orb.py`, `artifacts/orb` | CLOSED (D7) |
| PEAD | `backtest/pead_price.py`, `acquisition/edgar/*`, `scripts/count_item202_events.py`, `docs/pead-*` | FAIL (2026-11-15) |
| RSI(2) | `backtest/rsi2.py`, `artifacts/rsi2`, `docs/rsi2-backtest-report-2026-11-15.md` | FAIL |
| SW-F | `backtest/swf.py`, `artifacts/swf`, `docs/sw-f-backtest-report-2026-11-15.md` | FAIL |
| SW-A | `docs/sw-a-*` | NOT ADOPTED (superseded by PEAD) |
| Protocol v1.1 research | `acquisition/v1_1/*`, `data/v11_research_loader.py`, `backtest/v11_rebaseline.py` | SUPERSEDED by protocol v2 |
| Exit research v0 | `experiments/`, `reports/`, `scripts/exit_research.py`, `exit_comparison.py`, `rr_filter_comparison.py`, `backtest_matrix.py`, `bear_market_test.py`, `zone_diagnostic.py`, `backtest_breakout_retest.py`, `backtest_portfolio.py`, `run_backtest.py` | SUPERSEDED by the frozen baseline |
| Old scanner / Telegram (D1) | `telegram_bot/`, `signals/scanner.py`, `signals/dedup.py`, `scripts/tactical_scan.py`, `scan.py`, `core_monitor.py`, `build_tactical_watchlist.py`, `journal_cli.py`, `list_experiments.py`, `plot_structure.py`, `journal/`, `risk/rules.py`, `config/watchlist.py`, `data/hlal_holdings.csv`, `data/factory.py`, `provider.py`, `alpaca_provider.py` (IEX), `yfinance_provider.py` | ARCHIVE by D1: labelled, not moved (not an active signal source) |

Archive caveat: `tests/test_sharia_eligibility.py` imports `config.core_watchlist` and `config.tactical_watchlist`,
so those two must stay until that test is adjusted. Physically moving any of the code above also moves or breaks its
tests; under D8 nothing pinned moves.

## 4. Removed in cleanup Phase A (2026-11-26)

- `main.py`: data-layer demo entry point; no importers, no tests, no deploy configuration references it.
- Git-ignored, regenerable outputs (not repository evidence per `docs/strategy-evidence-inventory-2026-10-17.md:34-36`):
  `backtest_results.csv`, `breakout_retest_results.csv`, `portfolio_backtest_results.csv`, `chart.png`, `.pytest_cache/`.
- `smc-scanner/` and `.superpowers/` were not present; nothing to remove.

## 5. Future runtime boundary (FUTURE; not implemented)

```text
Strategy (generate_breakout_retest_signals, frozen)
    ↓
TradeIntent (symbol, session D, signal / stop / target price)
    ↓
LiveRiskGate (NEW module; must not move or edit backtest/portfolio.py)
    ↓
ApprovedOrderIntent (whole-share quantity) | SIGNAL_NOT_ADMITTED (frozen skip reason)
    ↓
ExecutionCore (execution/core.py)
    ↓
BrokerPort (execution/broker.py)
    ↓
IBKR adapter
```

The live gate reimplements the canonical rules from the strategy spec (`position_sizing`, `portfolio_constraints`,
`risk_limits`) and is tested against `backtest.portfolio._plan_entry`. Backtest-only details (fractional shares,
slippage/commission as fill prices, mark-to-market timeline, `initial_capital`, ATR risk model, exit models) are not
copied. No new risk values are introduced.

## 6. Stale text deferred to the next cleanup phase (not changed here)

| File | Stale statement | Reason deferred |
|---|---|---|
| `risk/rules.py:1-6` | Trades are placed "on another platform (TradingView paper)" | Archived module (D1); code file |
| `signals/payload.py:16-19` | "Not a trading robot, decision support" | Active identity module; docstring is enforced by `tests/test_payload.py::test_payload_no_directive_language` |
| `scripts/scan.py` header | "Not a trading robot ... no edge found" | Archived (D1) |
| `data/provider.py:14` | "tomorrow Alpaca/IBKR" (as a data provider) | Archived (D1); IBKR is execution only |
| `paper/README.md` | "paper trading" = V2-MOM virtual ledger | Kept unchanged until the seal (D6) |
| Order policy RF-07; boundary spec §1 | "no broker selected"; "no order model" | Frozen specs; superseded by the broker policy and `execution/` |
