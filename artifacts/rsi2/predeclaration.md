# RSI(2) mean reversion on SPY — predeclaration

| Field | Value |
|---|---|
| Written | 2026-11-15, before any RSI(2) signal, return or metric was computed and before any data was read for this study |
| Approval | Owner approved the plan in this session on 2026-11-15 |
| Nature | One historical backtest of a fixed rule. No optimization, no variants, no forward test |
| Integrity | The SHA-256 of this file is recorded in `artifacts/rsi2/run/run_summary.json`. A run against a different hash is not this study |

## 0. Owner decisions and family conflict

1. **Family conflict (acknowledged; test allowed by the owner).**
   - The repository already rejected "Daily RSI(2) oversold mean reversion, frozen 25" as a rename of V2-STR
     (`docs/strategy-candidate-selection-and-forward-protocol-review-2026-10-17.md:153,162`; discovery report F9).
     V2-STR is HOLDOUT-FAILED → STOPPED (DAY-22 §2).
   - This study is a different design: **SPY only**, time-series timing, no ticker selection, with a 200-day trend
     filter.
   - It shares V2-STR's **economic mechanism** (short-horizon reversal). Its result is therefore not independent of
     the V2-STR finding and must not be presented as a new mechanism.
   - V2-STR is not reopened and the 25-stock universe is not used.
2. **RSI definition: Wilder smoothing** (owner decision).

## 1. Rule (immutable)

**Instrument and inputs:**
- SPY is a **research proxy** for a broad US equity index. It is **not** Shariah-screened and is not called halal.
- Inputs: the SPY raw (unadjusted) daily close `C_t` from the existing loaders. This is the same basis the owner chose
  for SW-F.

**Indicators.** Every indicator at session t reads only `C[0..t]`.
- `SMA_n(t) = fsum(C_{t−n+1} … C_t) / n` for n = 5 and n = 200. It is unavailable with fewer than n closes or with a
  missing close in the window.
- `RSI2(t)` is Wilder's RSI with n = 2 on `Δ_k = C_k − C_{k−1}`, where `gain = max(Δ, 0)` and `loss = max(−Δ, 0)`:
  - seed at k = 2: `AG = (gain_1 + gain_2)/2`, `AL = (loss_1 + loss_2)/2`;
  - then `AG_k = (AG_{k−1}·1 + gain_k)/2` and `AL_k = (AL_{k−1}·1 + loss_k)/2`;
  - `RSI = 100 − 100/(1 + AG/AL)`;
  - `AL = 0` and `AG > 0` → 100; both 0 → 50;
  - unavailable for k < 2.
  - The series starts at the first close of the loaded snapshot. The seed's influence halves every session, so it is
    negligible after the ≥ 200-session warm-up.

**State machine.** At each close t from the session before the segment start to the session before the segment end,
there is exactly one evaluation, chosen by the state at that close:

| State at close t | Action |
|---|---|
| FLAT | **ENTER** iff `C_t > SMA200(t)` **and** `RSI2(t) < 10` (both strict; an unavailable indicator means no entry) |
| LONG | **EXIT** iff `C_t > SMA5(t)` **or** `RSI2(t) > 70` (both strict; both true is one exit) |

- After an EXIT signalled at close t, the earliest new ENTER evaluation is at close t+1.
- The entry session's own close is evaluated for exit.
- SMA200 is not an exit condition. No decision is taken at the segment's last close.

**Execution and position:**
- Every action fills at the **next session's raw open** through the frozen `backtest/v2/engine.py::simulate_targets`.
  The target is SPY 100% (cash-capped by the engine's λ rule) on ENTER and 0% on EXIT.
- No same-session fill. No margin, leverage, short sale, options, futures, stops or targets.
- Cash earns 0%. Dividends received while long are credited as cash and invested at the next entry.

**Fixed parameters:** RSI period 2, entry threshold 10, exit threshold 70, SMA 200, SMA 5, daily evaluation,
next-open execution. Nothing else is run.

## 2. Data and period

- **Source:** existing snapshots only, through `load_stage_r` / `load_stage_h`. No network access and no new data.
- **Method:** this follows SW-F Addendum A directly, because the Stage R/H splice is known to fail on one cell (CSCO
  dividend, 2021-01-04).
  - **P1** = Stage R, segment 2016-11-01..2022-12-30; warm-up from 2016-01-04.
  - **P2** = Stage H, segment 2023-01-03..2026-06-02; warm-up from 2021-01-04. P2 starts flat.
  - Full-period figures chain the daily returns of P1 and P2, for the strategy and for both benchmarks alike.
  - `swf.splice` is still run and its report is recorded.
- **Eligible period:** 2016-11-01 → 2026-06-02. The first possible decision is at the 2016-10-31 close.

## 3. Benchmarks and costs

- **B2** (primary): SPY buy-and-hold, existing definition.
- **B1** (secondary): equal-weight 25 buy-and-hold, existing definition. It is a hindsight-selected stock basket.
- **Costs:** 0 / 5 / 10 bps per side through the engine (5 primary, 10 stress). No spread model.

## 4. Decision gate (5 bps, full chained period, vs B2)

| Item | Condition |
|---|---|
| N | closed trades ≥ 30 |
| G1 | `Sharpe(RSI2) ≥ Sharpe(B2)` (`metrics` Sharpe, rf = 0) |
| G2 | `MaxDD(RSI2) ≤ 0.75 × MaxDD(B2)` |
| G3 | G1 also at 10 bps, **and** mean net trade return at 10 bps > 0 |
| G4 | compounded net return of all closed trades excluding the best 5 > 0 |
| G5 | G1 holds in P1 and in P2 separately |

| Decision | Condition |
|---|---|
| **FAIL** | (N met and G1 false) **or** mean net trade return at 10 bps ≤ 0 **or** G4 false |
| **PROMISING** | N met and G1–G5 all true |
| **INCONCLUSIVE** | anything else |

- A trade's net return is engine-episode `inflow/outflow − 1`, including costs and dividends. An episode closed by the
  segment-end liquidation counts as a closed trade.
- The HAC t (Newey–West lag 5) of the daily return difference vs B2 is a diagnostic only.

## 5. Validation required before results are used

- **Look-ahead:** for every evaluated close, the action is unchanged when the data are truncated at that close, and
  unchanged when every later close is perturbed.
- **Execution:** every fill is at the open of the session immediately after an action close, at that raw open.
- **Determinism:** two in-process runs produce identical fills, equity and decisions.

## 6. Backlog (not tested; recorded only)

Other RSI periods (3, 5, 7, 14), entry thresholds (5, 15, 20), exit thresholds (60, 80), filter SMAs (50–250), exit
SMAs (10–21), Cutler RSI, total-return-basis signals, ATR, percentage or trailing stops, take-profit, volume,
volatility, ADX, regime or earnings filters, AI filters, ticker ranking, dynamic sizing, other instruments, and a
Shariah-screened ETF run when real history exists.
