# V1 breakout-retest: next-open entry experiment report (2026-11-20)

Labels: **FACT** = read from the run artifacts; **OBSERVATION** = a pattern across facts; **HYPOTHESIS** = an
untested explanation; **LIMITATION** = what the result cannot show. Every number below was read with Python from
`artifacts/next_open_experiment/next-open-v1_20261119T223000Z/` (read-only). Numbers marked *derived* were computed
from those files; the source is named next to them. All breakdowns are diagnostic only. None of them was used to
select trades, tickers or periods.

## 1. Identity

| Item | Value |
|---|---|
| Experiment ID | `next-open-v1` |
| Run ID | `next-open-v1_20261119T223000Z` (`config.json` `created_utc` 2026-11-19T22:30:20 UTC, i.e. 2026-11-20 local) |
| Code commit at run time (`git_commit`) | `1e07b6815d78bae72efc40eee197797a23351d18` |
| Artifacts commit | `dae6607` |
| Spec | `docs/next-open-entry-experiment-spec-2026-11-20.md`, commit `cb3b0b8` (includes pre-run amendment A1), LF SHA-256 `cb7df95308f2688c017aff4388cbfb4c49d34d6c13957d8d1f3508af0d00a6d0` |
| P1 snapshot | `stage_r_20261007T093410Z`, manifest SHA-256 `aefef19d48b80f842bae3c61cc439b9a2a44082189e28733d5ab25a1735006bd`; signals 2016-01-04 .. 2022-12-30 |
| P2 snapshot | `stage_h_20261008T100604Z`, manifest SHA-256 `eff959594658303c9aafeb81d18a159b742071821a4fe081e462691455be4a34`; signals 2023-01-03 .. 2026-06-02 |
| `strategy/breakout_retest.py` (LF SHA-256) | `787ef85b2d1ef5b1ecdda6a8f9456a159a3e2e4722f23f7584473bdd7f48eade` |
| `backtest/engine.py` (LF SHA-256) | `3f245bf7ceecd246591752163bf55cb79e555eb466cce4fe0e5dbd6d9b3ece6c` |
| `backtest/portfolio.py` (LF SHA-256) | `727f1a292614b937b328469257ded465237977bcb5a0d0c4499c91c5b3f04c4c` |
| Baseline compared against | `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z` (report `docs/breakout-retest-baseline-report-2026-11-19.md`) |

## 2. Exact change

**One change:** the entry fills at the **open of the ticker's next data row** (bar `k+1`) instead of the
confirmation bar's close `C` (bar `k`). This executes the next-open rules frozen in the baseline report §6. N1: the
next session is row `k+1` of the same ticker's frame; no calendar arithmetic. N2: a signal stays in the segment of
its confirmation bar; if `k` is the frame's last row it is dropped as `no_next_session` (sample attrition, reported
on its own line). N3/N4: if `O ≤ S` or `O ≥ T` there is no trade and no synthetic fill. N5: otherwise the trade
enters at `O` on bar `k+1`. N6: bar `k+1` is checked for stop and target with its full range (stop first); a
same-bar exit is a valid trade. N7: later bars follow the engine unchanged, so a stop gapped through on bar `k+2…`
still fills at the stop level. N8: the 1.5 R:R gate is not re-applied at the fill. N9: each signal gets one class
(`no_next_session`, `open_at_or_below_stop`, `open_at_or_above_target`, `gap_up`, `flat`, `gap_down`).

**S/T/R relationship (spec §4, amendment A1).** `S` and `T` are the `stop_price` and `target_price` the unchanged
strategy emits for bar `k`, computed with `C` as its reference entry. They are copied unchanged; only `entry_ts`,
`entry_index_pos` and `entry_price` change. R is measured from the new entry: risk per share `O − S`, realized
R `(exit − O)/(O − S)`; sizing is 1% of realized equity / `(O − S)` with the existing caps. The planned R:R at the
fill therefore drifts with the gap (a "2R fallback" target is 2R from `C`, not from `O`). Costs (5 + 5 bps per
side in NET) apply to `O` and to the exit. **Plan ruling R1:** the experiment's reconciliation replaces the strict
`exits_after_entries` (exit_ts > entry_ts) with `exits_not_before_entries` (exit_ts ≥ entry_ts), because N6 makes
an exit on the fill bar valid; every other reconciliation key is unchanged and `backtest/baseline_report.py` was
not modified.

## 3. Results P1 / P2

Source: `P*/{NET,GROSS}/metrics.json`; rows marked *derived* from `P*/{NET,GROSS}/trades.csv`.

| Metric | P1 NET | P1 GROSS | P2 NET | P2 GROSS |
|---|---|---|---|---|
| Trades | 222 | 222 | 148 | 148 |
| Win rate | 0.4685 | 0.4685 | 0.5135 | 0.5135 |
| Mean gross R | 0.4248 | 0.4248 | 0.4968 | 0.4968 |
| Mean net R | **0.3878** | 0.4248 | **0.4615** | 0.4968 |
| Mean net R CI95 (bootstrap) | [0.1718, 0.6069] | [0.2081, 0.6446] | [0.2245, 0.7006] | [0.2603, 0.7370] |
| Profit factor, gross R / net R | 1.8005 / 1.7061 | 1.8005 / 1.8005 | 2.0342 / 1.9268 | 2.0342 / 2.0342 |
| Profit factor, USD | 1.5988 | 1.6757 | 1.8146 | 1.9084 |
| Total return % | 108.40 | 123.47 | 76.86 | 84.96 |
| CAGR % | 11.08 | 12.20 | 18.19 | 19.76 |
| Max drawdown % | 23.94 | 23.47 | 11.42 | 11.17 |
| Longest loss streak (trades) | 26 | 26 | 9 | 9 |
| Longest underwater (sessions) | 250 | 250 | 187 | 174 |
| Total cost R (Σ gross R − Σ net R) | 8.2062 | 0.0000 | 5.2303 | 0.0000 |
| Exits stop / target / end_of_data | 117 / 101 / 4 | 117 / 101 / 4 | 71 / 74 / 3 | 71 / 74 / 3 |
| Portfolio skips | insufficient_capital 24, max_concurrent 2, symbol_already_open 164 | same | insufficient_capital 26, symbol_already_open 102 | same |
| Same-bar ambiguous exits (stop and target both inside the exit bar) | 0 | 0 | 0 | 0 |
| Fill-bar exits, exit_ts = entry_ts (*derived*) | 2 (stop 1, target 1) | 2 (stop 1, target 1) | 1 (end_of_data 1) | 1 (end_of_data 1) |
| Gap-through stops on later bars / stop exits | 19 / 117 (16.24%) | 19 / 117 (16.24%) | 19 / 71 (26.76%) | 19 / 71 (26.76%) |
| R shortfall if those stops filled at that bar's open | −4.1045 R (mean −1.2160 R on those trades) | same | −6.1456 R (mean −1.3235 R on those trades) | same |

Gap-through stops (`fill_realism`) are all on later bars by construction: a fill requires `S < O`, so the fill
bar cannot open below the stop. The three fill-bar exits (*derived*) are AMD 2019-08-08 (target, +0.4272 net R),
AMAT 2020-03-16 (stop, −1.0357 net R) and AVGO 2026-06-02 (filled on P2's last session, `end_of_data`,
−0.1066 net R).

**N9 entry classes** (`metrics.json` → `next_open.entries`, identical in NET and GROSS; recomputed from
`entry_transform.csv`, which matches):

| Segment | Signals | gap_up | flat | gap_down | open_at_or_below_stop | open_at_or_above_target | no_next_session | Filled | Fill gap bps (O/C − 1): mean / median / min / max |
|---|---|---|---|---|---|---|---|---|---|
| P1 | 414 | 214 | 7 | 191 | 1 | 0 | 1 | 412 | −20.63 / 2.44 / −1800.83 / 801.64 |
| P2 | 278 | 150 | 4 | 122 | 2 | 0 | 0 | 276 | 20.69 / 10.13 / −514.76 / 1321.59 |

The N3 drops (`entry_transform.csv`): P1 KO signal 2020-03-06; P2 CRM 2023-05-31 and INTC 2026-01-22.
Filled signals that did not become trades are portfolio skips: P1 412 − 222 = 190, P2 276 − 148 = 128 (*derived*,
equal to the skip totals above).

**Sample attrition (`no_next_session`):** P1 n = 1, share 0.0024 of 414 signals (0.24%): WMT, signal
2022-12-30 (P1's last session). P2 n = 0, share 0.0.

**Cash, resized** (entries opened but shrunk to free cash, with planned-risk shortfall): P1 NET 48 (35,097.09 USD),
P1 GROSS 47 (36,056.81 USD); P2 NET 29 (15,827.47 USD), P2 GROSS 29 (15,949.10 USD).
**Cash, skipped** (`insufficient_capital`): P1 24 (NET and GROSS); P2 26 (NET and GROSS).

**Planned R:R at the fill** (*derived*, `trades.csv` `planned_rr_fill`, NET): P1 16 of 222 trades below 1.5 and 3
below 1.0 (min 0.4411); P2 16 of 148 below 1.5 and 3 below 1.0 (min 0.4857). N8 lets these trade.

**Net R by entry class** (*derived*, `trades.csv` NET, diagnostic only): P1 gap_up n = 113, 0.1983; gap_down
n = 104, 0.5763; flat n = 5, 0.7511. P2 gap_up n = 89, 0.4097; gap_down n = 57, 0.5418; flat n = 2, 0.4759.

## 4. Baseline vs experiment (NET)

Source: `comparison.json`; Δ = experiment − baseline (*derived*).

**P1**

| Metric | baseline | experiment | Δ |
|---|---|---|---|
| Trades | 214 | 222 | +8 |
| Win rate | 0.4673 | 0.4685 | +0.0012 |
| Mean gross R | 0.3871 | 0.4248 | +0.0377 |
| Mean net R | 0.3509 | 0.3878 | +0.0369 |
| Mean net R CI95 | [0.1559, 0.5488] | [0.1718, 0.6069] | lower +0.0158, upper +0.0581 |
| Profit factor, gross R | 1.7340 | 1.8005 | +0.0665 |
| Profit factor, net R | 1.6437 | 1.7061 | +0.0625 |
| Profit factor, USD | 1.4845 | 1.5988 | +0.1143 |
| Total return % | 83.64 | 108.40 | +24.76 |
| CAGR % | 9.09 | 11.08 | +1.99 |
| Max drawdown % | 28.04 | 23.94 | −4.10 |
| Longest loss streak | 26 | 26 | 0 |
| Longest underwater (sessions) | 352 | 250 | −102 |
| Total cost R | 7.7434 | 8.2062 | +0.4628 |
| Exits stop / target / end_of_data | 112 / 98 / 4 | 117 / 101 / 4 | +5 / +3 / 0 |
| Gap-through stops | 20 | 19 | −1 |
| Skips: already open / no cash / risk cap / max positions | 168 / 28 / 3 / 1 | 164 / 24 / 0 / 2 | −4 / −4 / −3 / +1 |
| cash_resized (n; shortfall USD) | 34; 25779.82 | 48; 35097.09 | +14; +9317.27 |
| cash_skipped | 28 | 24 | −4 |
| Same-bar ambiguous exits | 0 | 0 | 0 |

**P2**

| Metric | baseline | experiment | Δ |
|---|---|---|---|
| Trades | 142 | 148 | +6 |
| Win rate | 0.5141 | 0.5135 | −0.0006 |
| Mean gross R | 0.5161 | 0.4968 | −0.0193 |
| Mean net R | 0.4803 | 0.4615 | −0.0188 |
| Mean net R CI95 | [0.2330, 0.7260] | [0.2245, 0.7006] | lower −0.0085, upper −0.0254 |
| Profit factor, gross R | 2.0621 | 2.0342 | −0.0278 |
| Profit factor, net R | 1.9536 | 1.9268 | −0.0268 |
| Profit factor, USD | 1.9868 | 1.8146 | −0.1722 |
| Total return % | 91.15 | 76.86 | −14.29 |
| CAGR % | 20.92 | 18.19 | −2.72 |
| Max drawdown % | 12.05 | 11.42 | −0.64 |
| Longest loss streak | 9 | 9 | 0 |
| Longest underwater (sessions) | 187 | 187 | 0 |
| Total cost R | 5.0814 | 5.2303 | +0.1489 |
| Exits stop / target / end_of_data | 69 / 70 / 3 | 71 / 74 / 3 | +2 / +4 / 0 |
| Gap-through stops | 20 | 19 | −1 |
| Skips: already open / no cash | 100 / 36 | 102 / 26 | +2 / −10 |
| cash_resized (n; shortfall USD) | 28; 15611.15 | 29; 15827.47 | +1; +216.32 |
| cash_skipped | 36 | 26 | −10 |
| Same-bar ambiguous exits | 0 | 0 | 0 |

## 5. Acceptance decision

Frozen rule (spec §7, quoted): "**PASS** iff mean net R (NET case, `metrics.net_r.mean_r`) **> 0.05 R in both P1
and P2**. **FAIL** if it is **≤ 0.05 R in either** segment. A bad result is a valid result."

| Segment | Mean net R (`config.json` `decision_inputs_mean_net_r`) | Threshold | > threshold |
|---|---|---|---|
| P1 | 0.3878277542440032 | 0.05 | yes |
| P2 | 0.4614714948547457 | 0.05 | yes |

`integrity_ok` = True, so the INVALID branch does not apply. Mechanical result: **`PASS`** (`config.json`
`decision`).

A FAIL does not reject the strategy; a PASS does not authorize optimization.

## 6. Integrity results

All keys of `config.json` → `integrity`; every value is `True`. `integrity_ok` = True; `frozen_files_dirty` = ""
(empty).

| Key | P1 | P2 |
|---|---|---|
| `NET.inside_segment_window` / `GROSS.inside_segment_window` | True / True | True / True |
| `NET.reconciliation` / `GROSS.reconciliation` (all 11 keys, incl. R1 `exits_not_before_entries`) | True / True | True / True |
| `NET.trace.entry_price_is_fill_open` / `GROSS.…` | True / True | True / True |
| `NET.trace.entry_ts_differs_from_signal_ts` / `GROSS.…` | True / True | True / True |
| `NET.trace.fill_is_next_row_after_signal` / `GROSS.…` | True / True | True / True |
| `NET.trace.no_fill_at_signal_close_unless_flat` / `GROSS.…` | True / True | True / True |
| `baseline_reproduced.GROSS/equity.csv` | True | True |
| `baseline_reproduced.GROSS/metrics.json` | True | True |
| `baseline_reproduced.GROSS/skipped.csv` | True | True |
| `baseline_reproduced.GROSS/trades.csv` | True | True |
| `baseline_reproduced.NET/equity.csv` | True | True |
| `baseline_reproduced.NET/metrics.json` | True | True |
| `baseline_reproduced.NET/skipped.csv` | True | True |
| `baseline_reproduced.NET/trades.csv` | True | True |
| `data_and_signals_equal_baseline.bars_all_sha256` | True | True |
| `data_and_signals_equal_baseline.entry_start` / `entry_end` | True / True | True / True |
| `data_and_signals_equal_baseline.first_session` / `last_session` | True / True | True / True |
| `data_and_signals_equal_baseline.manifest_sha256` / `tree_sha256` | True / True | True / True |
| `data_and_signals_equal_baseline.n_signals` / `snapshot_id` | True / True | True / True |
| `deterministic_replay` | True | True |
| `signal_set_is_baseline_signal_set` | True | True |

| Global key | Value |
|---|---|
| `baseline_artifacts_unchanged` | True |
| `frozen_files_unchanged_since_spec` | True |
| `parameters_equal_baseline` | True |
| `strategy_engine_hashes_equal_baseline` | True |
| `universe_equals_baseline` | True |

The baseline byte-check per file is also written to `baseline_check.json` (same 8 files × 2 segments, all True).

## 7. What the results tell us

### FACT
- Mean net R with next-open entry is 0.3878 (P1) and 0.4615 (P2); CI95 lower bounds 0.1718 and 0.2245. Both
  segments clear the frozen 0.05 threshold; decision `PASS`, `integrity_ok` True.
- Versus the baseline, mean net R moved +0.0369 in P1 and −0.0188 in P2.
- P2 total return fell from 91.15% to 76.86% (−14.29 pp) and USD profit factor from 1.9868 to 1.8146; P1 total
  return rose from 83.64% to 108.40% and max drawdown fell from 28.04% to 23.94%.
- 19 of 117 (P1) and 19 of 71 (P2) stop exits were gapped through on a later bar and still booked at the stop
  level (N7). Re-priced at that bar's open they would lose a further 4.1045 R (P1) and 6.1456 R (P2).
- Only 3 of 692 signals were dropped for opening at or below the stop (P1 1, P2 2); none opened at or above the
  target; 1 was lost to attrition (P1 WMT 2022-12-30).
- Mean fill gap vs the signal close was −20.63 bps in P1 (median 2.44) and +20.69 bps in P2 (median 10.13).
  In P1, 16 of the 20 fills with a gap below −300 bps come from March 2020 signals; the largest, −1800.83 bps, is
  JPM 2020-03-13 (*derived*, `P1/entry_transform.csv`).
- **P1 decomposition by March-2020 signals** (*derived*: `P1/NET/trades.csv` of this run and of the baseline. The
  month comes from `signal_ts` in the experiment and from `entry_ts` in the baseline, whose entry bar is the
  signal bar.)
  - March-2020 signals: total net R +7.8270 (n = 19) in the experiment vs −6.2909 (n = 18) in the baseline.
  - All other P1 signals: mean net R 0.3856 (n = 203) vs 0.4152 (n = 196), Δ −0.0297; total net R 78.2708 vs
    81.3878.
  - P2 has no March-2020 signals.
- P1 mean fill gap, excluding March-2020 signals, is +15.15 bps (median 6.00, n = 376). The 36 March-2020 fills
  average −394.34 bps (*derived*: `(fill_open / signal_close − 1) × 1e4` over filled rows of
  `P1/entry_transform.csv`, split by `signal_ts` month).
- The 19 P1 March-2020 trades have a mean planned R:R at the fill of 4.2796, against 2.0124 for the other 203
  trades. By class they are 14 gap_down, 4 gap_up and 1 flat (*derived*: `planned_rr_fill` and `entry_class` in
  `P1/NET/trades.csv`).
- Same-bar ambiguous exits (stop and target both inside the exit bar's range) are 0 in all four runs. The engine's
  stop-first rule, which is conservative for long trades, therefore decided no exit.
- The 26-trade loss streak in P1 is unchanged (26 in both runs).

### OBSERVATION
- **P1's +0.0369 comes entirely from March-2020 signals.** Those signals swing from −6.2909 to +7.8270 total net R.
  Outside that month, next-open *lowers* P1 mean net R (0.4152 → 0.3856, Δ −0.0297), which is consistent with P2's
  −0.0188. The baseline report expected next-open to lower mean net R, and that holds in both segments once March
  2020 is set aside. The P1 gain is one episode of deep gap-down opens, not an improvement in the strategy's
  properties. Outside March 2020 the P1 fill is on average *above* the signal close (+15.15 bps); the whole-segment
  mean of −20.63 bps comes from that one month's tail.
- This split is diagnostic only. It was computed after the run, and it is not used, and must not be used, as a
  filter or a date exclusion.
- The change in per-trade edge is small in both segments (|Δ mean net R| ≤ 0.0369), while portfolio outcomes moved
  much more (P1 +24.76 pp return, P2 −14.29 pp). The dollar path is more sensitive to the entry timing than R is.
- The re-priced gap-through shortfall equals 4.77% (P1) and 9.00% (P2) of NET total net R (*derived*:
  `fill_realism.total_r_shortfall` / `net_r.total_r`, 86.0978 and 68.2978). Applied naively it would put mean net R
  near 0.3693 (P1) and 0.4199 (P2) (*derived*: (`net_r.total_r` + shortfall) / n; ignores path and cost effects).
  N7 is the only remaining optimistic fill convention that the existing diagnostics already quantify, and it is
  bigger in P2. The remaining optimistic assumptions, the open-auction fill and the absence of a spread model, are
  not quantified, so their size relative to N7 is unknown. Stop-first intrabar ordering is not among them: it is
  conservative for long trades, and it decided 0 exits (same-bar ambiguous exits = 0 in all four runs).
- In P1, gap_up fills averaged 0.1983 net R (n = 113) vs 0.5763 for gap_down (n = 104); in P2 the gap is
  narrower (0.4097 vs 0.5418). This is a diagnostic only; it is not used, and must not be used, as a filter.
- Cash resizing rose in P1 (34 → 48 trades, shortfall 25779.82 → 35097.09 USD) while cash skips fell (28 → 24).

### HYPOTHESIS (all untested)
- (H-a, untested) *Mechanism only.* That the P1 gain sits in March 2020 is observed above, not hypothesised. What
  is untested is why: after a deep gap-down open, a lower `O` against the fixed `S` and `T` raises the planned R:R
  at the fill and the share count. The observed 4.2796 vs 2.0124 mean planned R:R is consistent with this, but no
  causal attribution was run.
- (H-b, untested) P2's −14.29 pp return with only −0.0188 R per trade reflects a different sequence of filled vs
  cash-skipped trades (path dependence), not a weaker edge.
- (H-c, untested) The 16 + 16 trades whose planned R:R at the fill is below 1.5 (N8, no re-gating) drag the
  gap_up class; this was not measured as a cause.

### LIMITATION
- **N7, later-bar gap fills stay optimistic.** Stops gapped through on bars after the fill bar fill at the stop
  level: 19 of 117 (P1) and 19 of 71 (P2) stops, worth −4.1045 R and −6.1456 R if filled at the open instead. The
  reported mean net R includes that optimism.
- **Open-auction fill assumption.** The `bars_all` open is taken as fillable with the same 5 bps slippage; no
  open-specific slippage, auction size limit or spread is modelled. The fill gap range (−1800.83 to 1321.59 bps)
  shows how far the open can sit from the close.
- **Hindsight universe.** The 25 tickers of `FROZEN_DAY_UNIVERSE` are today's large caps, chosen with hindsight.
- **P2 is not blind.** Both P1 and P2 were seen in the baseline before this spec was frozen; P2 is a later segment,
  not an out-of-sample test. This run reuses the same data a second time.
- **The threshold is a low bar.** 0.05 R is a survival check. Clearing it by a wide margin says the baseline's
  positive mean does not depend on the same-bar close fill. It does not say the strategy is validated, tradeable or
  better than holding the index (baseline report: it returned less than SPY buy-and-hold in both segments).
- Daily bars with the stop-first intrabar convention (conservative; 0 same-bar ambiguous exits here), alphabetical
  entry priority, no Sharia screen and no spread model (baseline limitations carry over). The CI95 intervals are wide (P1 [0.1718, 0.6069]).

## 8. Next experiment (exactly one; not implemented)

**`gapstop-open-v1`: on top of next-open-v1, a stop that is gapped through on a later bar (bar `k+2…`, bar open
≤ `S`) fills at that bar's open instead of at `S`.** One change; everything else, including the next-open entry,
N1–N9 and the frozen data, universe, costs and segments, stays identical.

- **Motivating number:** P2 has 19 of 71 stop exits (26.76%) gapped through on a later bar; re-priced at the open
  they cost −6.1456 R, 9.00% of P2's NET total net R (P1: −4.1045 R, 4.77%). N7 is the only remaining
  optimistic fill convention the existing diagnostics already quantify (§7); it is not shown to be the largest.
- **Mechanism to change:** a new `ExitModel` at the existing `PortfolioConfig.exit_model` extension point, so no
  engine, portfolio or strategy file changes; targets gapped through keep filling at the target level (already
  conservative). Requires its own dated, frozen spec before any run.
- **The 0.05 R gate is near-foregone.** The existing `fill_realism` diagnostic already estimates the outcome:
  naive mean net R 0.3693 (P1) and 0.4199 (P2) (*derived* in §7), 7.39× and 8.40× the 0.05 R bar. PASS/FAIL at
  0.05 R therefore carries little information. It is kept only as the frozen survival gate, and the experiment's
  information comes from the second metric below.
- **Predeclared metric 1 (gate):** NET mean net R per segment (`metrics.net_r.mean_r`), with its CI95; P1 and P2
  never pooled. PASS iff > 0.05 R in both P1 and P2; FAIL if ≤ 0.05 R in either.
- **Predeclared metric 2 (discriminating, frozen):** the realised NET mean net R per segment minus the naive
  diagnostic estimate frozen here, 0.3693 (P1) and 0.4199 (P2). The tolerance is **±0.02 R**, about half of P2's
  naive per-trade shortfall of 0.0415 R (*derived*: −6.1456 / 148; P1 −4.1045 / 222 = 0.0185).
  - **Classification rule (frozen):** each segment is classified separately, as *inside* (|realised − naive|
    ≤ 0.02 R), *shortfall* (realised < naive − 0.02 R, i.e. below 0.3493 in P1 or 0.3999 in P2) or *excess*
    (realised > naive + 0.02 R).
  - **Why P2 decides:** P1's naive effect (−0.0185) is smaller than the ±0.02 R tolerance. P1's band
    (0.3493 .. 0.3893) even contains next-open-v1's own 0.3878, so P1 cannot tell "no effect" from "naive
    effect". P2 is therefore the decisive segment, and any "sufficient proxy" conclusion rests on P2.
  - **Agreement:** P2 inside and P1 inside. The diagnostic is a sufficient proxy for N7 (on P2's evidence), and
    later work can use it without re-running the portfolio.
  - **Shortfall:** P2 shortfall and P1 not excess. The diagnostic understates the cost of N7, and portfolio or
    path effects of the re-priced stops matter.
  - **Excess:** P2 excess and P1 not shortfall. The diagnostic overstates the cost of N7.
  - **Inconclusive:** any other combination. That includes one segment in shortfall and the other in excess, and
    P2 inside while P1 is outside. No conclusion about the diagnostic is drawn.
  - **HYPOTHESIS (untested) for a shortfall:** deeper realised stop losses shrink equity, so later trades get
    smaller. This mechanism is not part of the decision and would need its own check.
  - **Also reported:** Δ vs next-open-v1 (0.3878 / 0.4615). The naive Δ is −0.0185 (P1) and −0.0415 (P2).
- **Scope:** both metrics are predeclared here and change nothing in the experiment's one change. It is still one
  experiment and is not implemented.

## 9. Reproducibility

```bash
git checkout 1e07b6815d78bae72efc40eee197797a23351d18
python scripts/next_open_experiment.py --run-id next-open-v1_20261119T223000Z --out <tmp>
python -m pytest tests/test_next_open_experiment.py -q
```

- The runner needs the pinned `bars_all` snapshots `stage_r_20261007T093410Z` and `stage_h_20261008T100604Z`
  locally; they are verified against the manifest hashes in §1.
- The run re-verifies the baseline in-process: it re-runs `scripts/breakout_retest_baseline.run_segment` and
  byte-compares (LF-normalised) every `metrics.json`, `trades.csv`, `skipped.csv` and `equity.csv` against
  `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/`. It also replays itself a second time and
  requires byte-identical `trades.csv`, `equity.csv`, `skipped.csv` and `metrics.json` for every segment × cost
  (`_serialized` in `scripts/next_open_experiment.py`).
- Compare `<tmp>/next-open-v1_20261119T223000Z/` with the committed run LF-normalised (`core.autocrlf` may rewrite
  line endings on checkout). Run metadata in `config.json` (`created_utc`, `git_commit`) reflects the new run.
- Only the focused test file above is run; the full test suite is never run (project policy).
