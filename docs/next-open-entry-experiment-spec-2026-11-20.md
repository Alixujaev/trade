# V1 breakout-retest: next-open entry experiment, frozen definition (2026-11-20)

> **Status: FROZEN BEFORE ANY RUN.** No next-open backtest has been run when this document is committed.
> Its LF-normalised SHA-256 is recorded in every run's `config.json`. Any later change is a new, separately
> dated document; this one is never edited after the run. Experiment ID: **`next-open-v1`**.
>
> **Pre-run amendment A1 (2026-11-20, still before any run, owner-requested):** §4 stop/target source made
> exact; `no_next_session` reported as sample attrition (§3 N2, §7); cash constraint split into resized vs
> skipped (§7). No rule, threshold or frozen item changed. The run records the hash of this amended text.

## 1. Purpose and the one change

The baseline (`docs/breakout-retest-baseline-spec-2026-11-19.md`, run `baseline-v1_20261119T203338Z`,
classification KEEP_FOR_ITERATION) fills every entry at the **close of the confirmation bar**, the same bar that
produces the signal. That fill is not obtainable in practice: the signal is only known once that close prints.

**The one change:** the entry fills at the **open of the next trading session** of the same ticker instead of at
the confirmation bar's close. Everything else is the baseline, unchanged.

Question answered: does the baseline's positive expectancy survive an obtainable entry price?
This is not optimization. A FAIL does not reject the strategy; a PASS does not authorize tuning.

## 2. Frozen (identical to the baseline; the baseline spec is the authority)

| Item | Value |
|---|---|
| Signal | `strategy.breakout_retest.generate_breakout_retest_signals`, all defaults, generated on each snapshot's full series (baseline spec §3). The confirmation bar remains the signal bar. |
| Stop level | the signal's `stop_price` field as emitted by the unchanged strategy (zone bottom − 1.0 × ATR at the confirmation bar), copied unchanged |
| Target level | the signal's `target_price` field as emitted by the unchanged strategy (nearest resistance with R:R ≥ 1.5 measured from `C`, else `C + 2.0 × (C − S)`), copied unchanged; `target_source` (`resistance`/`fallback`) recorded |
| Exit engine | `backtest.engine._simulate_fixed_exit`: stop checked before target on every bar (stop wins when both are hit), stop fills at the stop level, target at the target level, open positions exit `end_of_data` at the segment's last close |
| Portfolio | `backtest.portfolio.simulate_portfolio`, `PortfolioConfig` defaults: 100,000 initial capital, 1% risk per trade, max 10 positions, max 10% open risk, existing cash rule, one position per symbol, entries processed before exits each session, entry priority `(entry_ts, symbol)` |
| Costs | GROSS (0/0) and NET: 5 bps commission + 5 bps adverse slippage per side (`BREAKOUT_COMMISSION_PCT`, `BREAKOUT_SLIPPAGE_PCT`); no spread model |
| Data | pinned `bars_all` snapshots `stage_r_20261007T093410Z` (P1) and `stage_h_20261008T100604Z` (P2), verified against the baseline pins; nothing after 2026-06-02 |
| Universe | the 25 tickers of `config.day_universe.FROZEN_DAY_UNIVERSE`, no exclusions |
| Segments | P1 signals 2016-01-04 .. 2022-12-30; P2 signals 2023-01-03 .. 2026-06-02; each a fresh 100,000 portfolio |
| Benchmarks | equal-weight buy-and-hold of the 25 tickers plus SPY (`make_buy_hold_benchmarks`), context only |
| Metrics code | `backtest.baseline_report` (same definitions, same bootstrap seed `breakout-retest-baseline-v1`) |

Not modified by this experiment: `strategy/`, `backtest/engine.py`, `backtest/portfolio.py`, `backtest/exits.py`,
`backtest/metrics.py`, `backtest/baseline_data.py`, `backtest/baseline_report.py`,
`scripts/breakout_retest_baseline.py`, `config/`, `smc/`, `levels/`, `indicators/`, every snapshot, and
`artifacts/breakout_retest_baseline/`.

## 3. Next-open rule (deterministic)

Notation, per signal: `k` = position of the confirmation bar in the ticker's own segment frame; `C` = close[k]
(the baseline entry); `S` = stop level; `T` = target level; `O` = open[k+1].

- **N1 Next session.** The next session is row `k+1` of the **same ticker's frame**, the actual chronological
  data sequence (weekends, holidays and any missing session are skipped by the data itself, never by a
  calendar). No calendar arithmetic is used.
- **N2 Segment membership by signal date.** A signal belongs to the segment that contains its confirmation
  bar, exactly as in the baseline; each segment's signal set is identical to the baseline's. The fill bar must
  exist in the **same segment frame**. If `k` is the frame's last row, the signal is dropped with reason
  `no_next_session` (P1's frame ends 2022-12-30 and P2's ends 2026-06-02; no bar from another segment or
  after the boundary is ever used). These drops are **sample attrition**, not a trading outcome: they are
  reported on their own line (§7), never merged with gap drops (N3/N4) or portfolio skips.
- **N3 Open at or below stop.** If `O ≤ S`, no trade; reason `open_at_or_below_stop`. No synthetic fill.
- **N4 Open at or above target.** If `O ≥ T`, no trade; reason `open_at_or_above_target`. No synthetic fill.
- **N5 Fill.** Otherwise (`S < O < T`) the trade enters at `O` on bar `k+1`:
  `entry_ts = index[k+1]`, `entry_index_pos = k+1`, `entry_price = O`; stop `S` and target `T` unchanged.
  The confirmation close `C` is never used as an entry price.
- **N6 Entry-bar exits.** Bar `k+1` is evaluated for stop and target with its full high/low range, using the
  engine's rule (low ≤ S → stop at S; else high ≥ T → target at T; stop wins when both are hit). Because
  `S < O < T`, any such hit is reached intrabar from the open, never through a gap. A same-bar exit is a valid,
  closed trade.
- **N7 Later bars.** Bars `k+2 …` follow the engine unchanged, including its existing convention of filling
  a gapped-through stop at the stop level and a gapped-through target at the target level (§10 limitation;
  measured by the existing fill-realism diagnostic).
- **N8 No re-gating.** The strategy's `MIN_BREAKOUT_RR` gate (1.5) is applied once at signal time by the
  unchanged strategy and is **not** re-applied at the fill.
- **N9 Entry classification.** Every signal gets exactly one class:
  `no_next_session`, `open_at_or_below_stop`, `open_at_or_above_target`, or, for fills,
  `gap_up` (`C < O`), `flat` (`O = C`), `gap_down` (`O < C`). The five gap cases of the brief map to:
  open above target → N4; open below stop → N3; between entry and target → `gap_up`; between stop and
  entry → `gap_down`; normal → `flat`/any fill. Dropped signals never reach the portfolio and are counted
  separately from portfolio skips (`max_positions`, `portfolio_risk_cap`, `insufficient_capital`, …).

## 4. Target and R relationship (explicit)

- **Source of S and T (exact):** `S` and `T` are the `stop_price` and `target_price` fields of the `TradeSetup`
  that `generate_breakout_retest_signals` emits for the confirmation bar `k`. The strategy computes them with
  `C = close[k]` as its reference entry (`strategy/breakout_retest.py::_build_setup`): `S` = zone bottom −
  1.0 × ATR[k]; `T` = the bottom of the nearest resistance zone above if `(T − C)/(C − S) ≥ 1.5`, else
  `C + 2.0 × (C − S)`. The adapter copies both floats unchanged (`dataclasses.replace` touches only
  `entry_ts`, `entry_index_pos`, `entry_price`); nothing recomputes them from `O`, and `target_source` is
  carried through. A test asserts `S` and `T` of every transformed setup equal the original signal's.
- **R is measured from the new entry:** risk per share = `O − S`;
  realized R = `(exit − O) / (O − S)`; net R = pnl / (shares × (O − S)). These are the engine's own definitions.
- Consequently the planned reward:risk at the fill, `(T − O)/(O − S)`, differs from the signal-time value
  `(T − C)/(C − S)`: lower after a gap up, higher after a gap down. A "2R fallback" target is 2R from `C`, not
  from `O`. Both planned values are written per trade; only the fill-time R enters the metrics and the decision.
- Sizing (engine `_plan_entry`, unchanged; fractional shares): shares = `1% × realized equity / (O − S)`, capped so
  notional ≤ realized equity; skipped if open risk would exceed 10% of realized equity or 10 positions are open;
  shrunk to free cash when notional exceeds it (skipped `insufficient_capital` only when that leaves ≈0 shares).
  Costs apply to `O` (entry) and to the exit price.

## 5. Implementation boundary

The engine already supports this through its existing extension point `PortfolioConfig.exit_model`; no engine,
portfolio or strategy file changes.

- `backtest/next_open.py` (new): `to_next_open(symbol_data) -> (SymbolData, records)` applies N1–N9 to an
  already-segmented `SymbolData` and returns the transformed setups (via `dataclasses.replace` on
  `TradeSetup`: `entry_ts`, `entry_index_pos`, `entry_price` only) plus one record per signal
  (symbol, signal_ts, signal_close, fill_ts, fill_open, stop, target, target_source, class,
  planned R:R at signal and at fill). `NextOpenFixedExit` (an `ExitModel`) calls the unchanged
  `_simulate_fixed_exit` on a copy of the setup whose `entry_index_pos` is `k` (so its scan starts at `k+1`,
  N6) and whose `entry_price` is `O`, and returns an `ExitResult`.
- `scripts/next_open_experiment.py` (new): runner. Reuses `load_segment`, `segment_symbol_data`, the
  baseline's `COSTS`, and the `baseline_report` functions; `PortfolioConfig(commission_pct, slippage_pct,
  exit_model=NextOpenFixedExit())`, every other field default.
- `tests/test_next_open_experiment.py` (new).
- If any part of this cannot be done without changing a frozen file, the work stops and the limitation is
  reported (brief stop conditions); the engine is never changed broadly.

## 6. Outputs

`artifacts/next_open_experiment/<run_id>/`:
per segment × cost: `trades.csv` (baseline columns plus `signal_ts`, `signal_close`, `entry_class`,
`planned_rr_signal`, `planned_rr_fill`), `equity.csv`, `skipped.csv`, `metrics.json`;
per segment: `entry_transform.csv` (one row per baseline signal, N9 class);
`baseline_check.json` (§8 check 1); `comparison.json`; `config.json` (spec hash, commit, frozen-file hashes,
snapshot hashes, parameters, decision inputs); `report.md`.
Interpreted report: `docs/next-open-entry-experiment-report-<run date>.md`, sections fixed in §11.

## 7. Comparison metrics and decision rule

Per segment (P1, P2, never pooled), baseline vs experiment, from the NET case unless labelled GROSS:
trade count; win rate; mean gross R; mean net R; bootstrap 95% CI of mean net R; profit factor; total return;
CAGR; max drawdown; longest losing streak; sessions underwater (longest drawdown duration); total cost in R
(Σ gross R − Σ net R); portfolio skips by reason; **cash constraint as two separate counts:**
(a) `cash_resized` = entries opened but shrunk to free cash (shares below
`min(1% × E / (O − S), E / O)` by more than 1e-9 relative, `E` = realized equity at entry), with their total
shortfall in planned risk dollars; (b) `cash_skipped` = `insufficient_capital` skips;
**sample attrition** = `no_next_session` count and share of the segment's baseline signals, listed by
ticker and signal date;
N9 classes (gap-related entries, drops by reason); same-bar ambiguous exits (stop and target both inside the
exit bar's range); end-of-data exits.

**Decision rule (frozen; the threshold is not changed after seeing results):**

- **PASS** iff mean net R (NET case, `metrics.net_r.mean_r`) **> 0.05 R in both P1 and P2**.
- **FAIL** if it is **≤ 0.05 R in either** segment. A bad result is a valid result.
- **INVALID EXPERIMENT** only if: the spec is not deterministic as implemented, data is missing or fails
  verification, any §8 integrity check fails, or contamination (data after 2026-06-02, a modified frozen
  file, a modified baseline artifact) is found.

## 8. Integrity checks (all must pass, else INVALID)

1. **Baseline reproduced:** the unchanged baseline path (`scripts/breakout_retest_baseline.run_segment`) is
   re-run in the same process; its `metrics.json` and `trades.csv` per segment × cost equal the committed
   `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/` files (LF-normalised).
2. Strategy version, default parameters, the 25-ticker universe, P1/P2 ranges and snapshot manifest hashes equal
   the baseline `config.json` values.
3. Frozen files (the baseline `FROZEN_FILES` plus `backtest/exits.py`, `backtest/baseline_data.py`,
   `backtest/baseline_report.py`, `scripts/breakout_retest_baseline.py`) are byte-identical (LF) to the commit
   that adds this spec, and clean in the working tree; baseline artifacts unchanged.
4. No bar after 2026-06-02 is loaded (loader refusal) and no fill or exit timestamp lies outside its segment.
5. Signal set equals the baseline's per ticker and segment (count and `signal_ts`).
6. Every trade maps to exactly one signal record; every trade's `entry_price` = open of its `entry_ts` bar;
   no trade's `entry_ts` equals its `signal_ts`; no fill at `signal_close` unless `entry_class = flat`.
7. Deterministic replay: two runs give byte-identical `trades.csv` and `metrics.json`.
8. Existing reconciliation (`baseline_report.reconcile`) is all-true for every segment × cost.

## 9. Tests (focused; the full suite is never run, per project policy)

`tests/test_next_open_experiment.py`, offline, synthetic frames plus a local snapshot read where present:

1. next-session selection = row k+1 of the ticker's frame;
2. weekend/holiday boundary: a Friday signal fills Monday; a pre-holiday signal fills the next data row;
3. normal next-open entry (entry_ts, entry_index_pos, entry_price = open[k+1]);
4. open ≥ target → dropped `open_at_or_above_target`, no trade;
5. open ≤ stop → dropped `open_at_or_below_stop`, no trade;
6. gap through stop on a later bar: exit at the stop level per engine (N7), recorded by the diagnostic;
7. gap through target on a later bar: exit at the target level per engine (N7);
8. R from the new entry: r = (exit − O)/(O − S) on a hand-computed case, ≠ the value from C;
9. sizing from the new entry/stop: shares = 1% equity/(O − S) on a hand-computed case;
10. costs: NET pnl matches hand-computed 5+5 bps on O and exit;
11. cash constraint: an entry whose notional at O exceeds free cash is shrunk to free cash (planned risk
    recomputed from O − S), and is skipped `insufficient_capital` when free cash is ≈0, as in the engine;
12. unchanged signal generation: signals equal the baseline's on the same frame;
13. deterministic replay: identical outputs on two runs;
14. no future-data leakage: the transform/exit for signal k is identical when the frame is truncated after the
    exit bar; no data beyond k+1 is read for the entry decision;
plus: entry-bar (k+1) stop and target hits and the both-hit case (stop wins); last-row signal →
`no_next_session`; and an explicit test that no trade's entry price equals the confirmation close when
`O ≠ C`. Existing tests `tests/test_baseline_data.py`, `tests/test_baseline_report.py`,
`tests/test_breakout_retest_baseline.py`, `tests/test_backtest_portfolio.py`, `tests/test_backtest_engine.py`
stay green.

## 10. Known limitations (stated in advance)

- **Later-bar gap fills stay optimistic** (N7): stops gapped through on bars after the entry bar still fill at
  the stop level, as in the baseline. Changing that would change engine semantics; it is measured, not applied.
- Opening auction prints are taken as fillable at the `bars_all` open with the same 5 bps slippage; no
  open-specific slippage or spread is modelled.
- Fixed target levels mean the planned R:R at the fill drifts with the gap (§4); this is the definition, not a
  defect.
- Baseline limitations carry over unchanged: hindsight 25-ticker universe, data reuse (P2 is a segment, not a
  blind test), alphabetical entry priority, no Sharia screen, daily bars with stop-first intrabar convention.

## 11. Report (sections fixed in advance)

1 identity (experiment ID, date, commit, spec hash, snapshot hashes, strategy/engine version);
2 exact change; 3 results P1/P2; 4 baseline vs experiment table; 5 acceptance decision with exact values vs
0.05 R; 6 integrity results; 7 FACT / OBSERVATION / HYPOTHESIS / LIMITATION, kept separate;
8 exactly ONE next experiment, evidence-backed, not implemented; 9 reproducibility commands.
