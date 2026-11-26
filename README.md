# trade

A Breakout-Retest based, Sharia-screened, long-only US equity trading system, built step by step towards IBKR paper
trading and then small real-money validation. The repository also holds the research that produced the strategy;
that research is kept for evidence and reproducibility but is **not** part of the active runtime.

The full repository map and the owner decisions behind it: [`docs/active-system-boundary-v1-2026-11-26.md`](docs/active-system-boundary-v1-2026-11-26.md).

## 1. Current product

The canonical strategy is `strategy/breakout_retest.py::generate_breakout_retest_signals`, specified by
[`docs/specs/breakout-retest-strategy-v1.json`](docs/specs/breakout-retest-strategy-v1.json) (canonical) and its
Markdown companion. Live execution is governed by three frozen contracts in `docs/specs/`:
the execution boundary (OIM-01), the order policy (LX-01: one market-on-open BUY for the D+1 opening auction) and the
IBKR broker policy (LX-12: `MKT` + `OPG`, `outsideRth=false`, whole shares).

## 2. Current status

| Area | Status |
|---|---|
| Strategy | `CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION` |
| OOS / forward testing | `PAUSED` (owner instruction, 2026-11-24) |
| Live trading | `NOT_READY` |
| IBKR | Selected; adapter **not implemented** |
| Sharia | Fail-closed gate; registry `config/sharia_eligibility.csv` **currently empty**, so no symbol is tradable |
| AI | Not implemented |

## 3. Active architecture

```text
Candidate Universe        config/day_universe.py (25 symbols = candidates only, not automatically tradable)
    ↓
Sharia                    screening/eligibility.py + config/sharia_eligibility.csv (only valid COMPLIANT passes)
    ↓
Market Data               FUTURE provider on acquisition/v2/bars_client.py + http.py (Alpaca SIP, 1Day, adjustment=all)
    ↓
Breakout-Retest           strategy/breakout_retest.py (+ smc/, levels/, indicators/, strategy/trend.py, strategy/types.py)
    ↓
Signal Identity           signals/payload.py::compute_signal_id → execution/identity.py
    ↓
Risk                      FUTURE live risk gate (new module; rules from the strategy spec)
    ↓
Execution Core            execution/ (state machine, non-expiring store, commit points A/B/C, broker port)
    ↓
IBKR                      FUTURE adapter implementing execution/broker.py::BrokerPort
```

Nothing connects these layers at runtime yet.

## 4. Frozen boundary

These files are pinned by path and content hash (`FROZEN_FILES` in `scripts/breakout_retest_baseline.py`, reused by
`backtest/oos_protocol.py`). **Do not move or edit them**; doing so invalidates the baseline evidence and the frozen
OOS protocol:

- strategy core: `strategy/breakout_retest.py`, `strategy/trend.py`, `strategy/types.py`;
- frozen backtest files: `backtest/portfolio.py`, `backtest/engine.py`, `backtest/metrics.py`;
- `config/settings.py`;
- levels: `levels/support_resistance.py`, `levels/types.py`;
- indicators: `indicators/volume.py`, `indicators/ema.py`;
- pinned SMC files: `smc/signal.py`, `smc/types.py`, `smc/zones.py`.

Also frozen: `docs/specs/*` (hash-pinned by tests), `artifacts/designs/*`, the artifact folders listed in
`tests/test_breakout_retest_spec_v1.py` and `tests/conftest.py`, and the vault manifests under
`scripts/research_data/vaults/`. A change to any frozen contract needs a new, separately dated version.

## 5. Research

Most of `backtest/`, `acquisition/`, `thesis/`, `scripts/`, `artifacts/`, `experiments/`, `reports/`, `paper/`,
`paper_orb/`, `strategy/day/`, `telegram_bot/` and the scanner modules are research or legacy. They stay in place
because frozen specs and tests cite their paths and hashes; they are labelled, not moved. Closed or historical:
day-trading research, ORB, PEAD, RSI(2), SW-F, SW-A, protocol v1.1, exit-research v0, replay research, the old SMC
scanner / Telegram bot, and the V2-MOM paper runner (`paper/`, sealed until 2026-12-09 16:15 America/New_York; archived
only after that). Large datasets live outside Git; restore instructions are in
[`docs/multi-computer-continuation.md`](docs/multi-computer-continuation.md).

## 6. Future work (remaining blockers)

1. Sharia registry: owner-controlled entries from verified Akinda evidence.
2. Live market-data provider (readiness delay, history window, adjustment-policy contract).
3. Live risk module (equity/cash source, sizing reference price, whole-share rounding, pending orders vs limits).
4. Runtime orchestrator (session → Sharia → strategy → risk → execution).
5. IBKR adapter (interface, order-id mapping, cutoff/routing guard).
6. Reconciliation with the broker after restarts and timeouts.
7. IBKR paper trading.
8. Later: small real-money validation.

## Tests

```
.venv/Scripts/python -m pytest tests/test_breakout_retest_spec_v1.py tests/test_live_execution_specs_v1.py tests/test_execution_core_v1.py
```

Network access is blocked in tests (`tests/conftest.py`). Some research tests need the restored protocol-v2 vault
(see `docs/multi-computer-continuation.md`).
