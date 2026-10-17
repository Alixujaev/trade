# DAY-28 — Supersession of the DAY-25 Robustness Report

| Field | Value |
|---|---|
| Task | DAY-28 — DAY-25 supersession |
| Superseded report | `artifacts/day25/day25-robustness-report.md` and its JSON and study files (§7) |
| Nature | Documentation only. No experiment, backtest, statistical test or data acquisition was run for this record |
| Machine-readable record | `artifacts/day28/day25-supersession-adoption.json` (pins the LF-normalised SHA-256 of this file) |
| Original DAY-25 files | Unchanged; kept as historical records |
| Strategy, protocol and forward-gate status | Unchanged |

## 1. Decision

DAY-25 is superseded as a source of V2-MOM robustness evidence. It must not be cited as the authority for baseline metrics that fail to reproduce the official values, or as evidence of statistical significance, cross-regime persistence or survivorship mitigation.

This record does not supersede the official DAY-19 or DAY-21 results, does not declare every DAY-25 observation false, and does not change V2-MOM's status, the protocol, the frozen configuration or any forward gate.

## 2. Official values and the unreproduced DAY-25 baseline

Official values (5 bps):

| Metric | Official value | Source |
|---|---|---|
| Research V2-MOM CAGR | 28.816 % (0.28816164633146335) | `artifacts/day19/day19-research-report.md` §6 |
| Research B1 CAGR | 18.4407 % (0.1844074874473387) | DAY-19 §6 |
| Research V2-MOM total return | 346.9 % | DAY-19 §4 |
| Research HAC (Newey–West lag 5) vs B1 | p = 0.101; Holm p = 0.303 (3 families) | DAY-19 §7.7 |
| Holdout V2-MOM CAGR | 71.246 % (0.7124610715568995) | `artifacts/day21/day21-historical-holdout-report.md` §3 |
| Holdout B1 CAGR | 53.239 % (0.5323880517105726) | DAY-21 §3 |
| Holdout active return vs B1 | +18.01 pp | DAY-21 §2 |
| Holdout HAC (Newey–West lag 5) vs B1 | t = 1.38, p = 0.166; Holm p = 0.166 (m = 2, predeclared) | DAY-21 §4 |

Neither segment's outperformance of B1 is statistically significant (DAY-19 §7.7; DAY-21 §4).

DAY-25 reports different values:

| Metric | DAY-25 value | Source |
|---|---|---|
| Research V2-MOM CAGR | 28.170 % | `artifacts/day25/day25-robustness-report.md` L39; `.json` `reference_runs.research_V2-MOM_5bps_cagr` |
| Research B1 CAGR | 18.396 % | L39; `.json` `reference_runs.research_B1_5bps_cagr` |
| Holdout V2-MOM / B1 CAGR | 71.545 % / 53.883 % | L40; `.json` `reference_runs` |
| Holdout active return | +17.66 pp | L40 |
| Research total return | 333.8 % | `artifacts/day25/study6_cross_segment_summary.json` `summary.research_2017_2022.total_return` |

DAY-25 L43 also states that the official DAY-19 research CAGR is 28.22 %. DAY-19 reports 28.82 % (§4, §6).

The DAY-25B integrity preflight recomputed the official DAY-19/DAY-21 values with exact float64 equality: 36 of 36 comparisons, 0 mismatches (`artifacts/day25b/preflight/preflight_record.json` fields `comparisons_total`, `mismatch_count`). DAY-25's baseline therefore does not reproduce the official values.

**The cause of the DAY-25 discrepancy is unknown.** No cause is adopted here. DAY-25 L43 attributes it to the absence of an in-process determinism second pass; this record does not accept that explanation, because the gap is larger than the "≤0.30 pp" that L43 states.

## 3. Findings

### 3.1 Studies 1–3: parameter grids

- Protocol v2 §16 does not permit parameter grids, alternative lookbacks or alternative selection counts as robustness checks (`artifacts/day16/research-protocol-v2.md` L522).
- DAY-25 Studies 1–3 evaluate lookback, skip and selection-count grids and draw conclusions such as "near-optimal" and "not a cherry-picked extremum" (DAY-25 L102–L103, L199).
- DAY-25 had no predeclaration. `tests/test_day25_robustness.py` L93, L106, L120 and L136 assert "beat B1" outcomes that were chosen after the results were known.
- DAY-25B excludes these studies (`artifacts/day25b/day25b-robustness-predeclaration.md` §7).

### 3.2 Concentration

DAY-25 Study 4 removes one symbol at a time. That does not show insensitivity to concentration across several contributors.

- Top-2 share of absolute P&L at 5 bps: research 0.4653, holdout 0.4325 (`artifacts/day25b/run/d5.json` `results.<segment>.5bps.top2_concentration`). This is consistent with the rounded 0.47 (DAY-19 §7.3) and 0.43 (DAY-21 §4).
- Removing the top two contributors (`artifacts/day25b/run/d2.json`, 5 bps):

| Segment | Removed | Active vs full B1 | Active vs matched B1-sub |
|---|---|---|---|
| Research | TSLA, NVDA | +0.80 pp | +3.21 pp |
| Holdout | MU, AMD | +0.56 pp | +10.75 pp |

The margin over full B1 is small; the margin over the matched B1-sub stays positive. The selection is outcome-dependent by construction (DAY-25B predeclaration §3 D2). Neither comparison establishes significance or future performance.

### 3.3 Study 5: rolling windows

- `scripts/day25_robustness.py` L284 and L287–L288 label each window as 252 sessions but measure it over 251 return intervals (`w_end = i - 1`). The exponent `252.0 / window` equals 1 for `window = 252`, so the reported window "CAGR" is the window's total return, not an annualised rate.
- The maximum active window in `artifacts/day25/study5_rolling_persistence.json` is 2020-03-18 → 2021-03-17, at +75.27 pp. Every window ends on or before 2022-12-30.
- DAY-25 L169 says the best window was likely in the 2023–2024 AI/semiconductor cycle. No window in the data covers 2023–2024, so the statement is contradicted by the study's own output.

### 3.4 Year dependence

- DAY-21 §4: V2-MOM trails B1 in 2023 and 2025; its excess is concentrated in 2024 and partial-2026.
- DAY-25B D4c: excluding partial 2026, holdout active return vs B1 is −2.55 pp at 5 bps (`artifacts/day25b/run/d4.json` `results.holdout.5bps.D4c_leave_one_year_out.2026.active_vs_b1` = −0.025489…). The method splices daily returns without re-simulating (field `method` = "splice (no re-simulation)").
- These results materially qualify DAY-25 L187's statement that the strategy "did not degrade" in the holdout.

### 3.5 Confidence language

DAY-25 runs no significance test, yet describes results "consistent with a genuine persistent factor" (L166) and "strong evidence of factor robustness across regimes" (L186), and rates several dimensions HIGH confidence (L197–L202). No regime classification is defined or tested in DAY-25. Given the official p-values in §2, these claims exceed the evidence.

### 3.6 Survivorship

- The universe is hindsight-selected; "No v2 result may be described as survivorship-safe" (`artifacts/day16/research-protocol-v2.md` L80). DAY-21 §8 states the same.
- DAY-25 L187 says the holdout result "partially mitigates" survivorship concerns. The holdout uses the same selected universe, so it cannot mitigate that bias.
- Neither DAY-25 nor DAY-25B is survivorship-safe.

### 3.7 Data-boundary header

The DAY-25 header and `.json` `governance.last_allowed_session` state "2026-10-07" (L11), while the evaluated holdout ends on 2026-06-02 (L10). The header is misleading. Nothing shows that it changed any numeric output. DAY-25B predeclaration §7 records the same issue.

### 3.8 Forward framing

DAY-25 L170 applies the ~59 % rolling-window rate to a 63-session forward window from the DAY-24 proposal. DAY-24 was a proposed amendment, never effective (`artifacts/day24/day24-forward-oos-duration-amendment-design.md`, header), and was superseded as a historical record (`artifacts/day26b/protocol-v2.1-adoption.md` L25). The statement is not evidence about the blind, not-yet-evaluated 42-session `fwd-gate2` / V2-MOM-F003 gate (`artifacts/day26d/protocol-v2.2-adoption.md`). This record makes no claim about that gate.

## 4. Treatment of the DAY-25 studies

| DAY-25 study | Treatment | Successor evidence |
|---|---|---|
| Studies 1–3 (lookback, skip, selection grids) | Withdrawn as robustness evidence (§3.1) | None claimed |
| Study 4 (leave-one-out) | Superseded | DAY-25B D1 (`d1.json`): matched B1-sub comparator, both segments, 5 and 10 bps |
| Study 5 (rolling windows) | Superseded | DAY-25B D4b (`d4.json`): step 21, non-annualised total-return difference. Not numerically interchangeable with Study 5 |
| Study 6 (cross-segment summary) | Superseded | Official DAY-19/DAY-21 values for official metrics; DAY-25B D6 and D4a (`d6.json`, `d4.json`) for cost and calendar-year detail |

These mappings do not mean every DAY-25 claim was reproduced, or that DAY-25B resolves every issue in DAY-25.

## 5. DAY-25B provenance caveats

DAY-25B is the stronger available source for the checks it implements. These caveats apply:

1. The preflight ran on Python 3.12.10 / Windows-11 (`preflight_record.json` `environment`). The D1–D7 run reports Python 3.13.15 / Windows-10 (`artifacts/day25b/run/run_summary.json` `reproducibility.environment`).
2. Both report the same `distributions_sha256` (`7b47231b…`). A matching distribution fingerprint does not prove the full environments were identical.
3. `run_summary.json` `preflight_record.reused` is `true`.
4. The run authorization `DAY25B-D1-D7-RUN` appears in `run_summary.json` `authorization` and in the message of commit `8ef01f4`. No separate authorization record was found.
5. No standalone DAY-25B narrative report was found under `artifacts/day25b/`.
6. The frozen predeclaration still reads "FROZEN — NOT AUTHORIZED TO RUN". That is consistent with its frozen status and does not settle caveat 4.

These caveats do not show that any DAY-25B number is wrong. DAY-25B is diagnostic analysis on reused historical data; it is not independent or forward evidence, and it does not remove survivorship bias.

## 6. Source hierarchy

1. Official DAY-19/DAY-21 gate-harness metrics (`artifacts/day19/v2/*/metrics.json`, `artifacts/day21/v2/*/metrics.json`, and their reports).
2. DAY-25B artifacts, for the checks they implement, subject to §5.
3. DAY-25 artifacts, as historical records only.

## 7. Superseded files (not edited)

- `artifacts/day25/day25-robustness-report.md`
- `artifacts/day25/day25-robustness-report.json`
- `artifacts/day25/study1_lookback_sensitivity.json`
- `artifacts/day25/study2_skip_sensitivity.json`
- `artifacts/day25/study3_select_sensitivity.json`
- `artifacts/day25/study4_universe_drop_stability.json`
- `artifacts/day25/study5_rolling_persistence.json`
- `artifacts/day25/study6_cross_segment_summary.json`

`scripts/day25_robustness.py` and `tests/test_day25_robustness.py` are also not edited. That test pins the raw-bytes SHA-256 of `day25-robustness-report.json` (L26, L38–L41).

## 8. Non-effects

This record does not:

- change V2-MOM's status, configuration (SHA-256 `62827d70…`), protocol version, risk controls or strategy selection;
- open, evaluate, amend or infer anything about the `fwd-gate2` / V2-MOM-F003 gate or the V2-MOM-P001 paper ledger;
- authorize a backtest, simulation, statistical test, data acquisition, regime hypothesis or strategy variant;
- establish that V2-MOM is statistically significant, survivorship-safe, profitable, or approved for live trading;
- resolve or change Sharia screening, which was outside the scope of this audit.
