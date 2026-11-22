# Breakout-retest forward regime stratification: frozen protocol (2026-11-22)

> **Status: `FROZEN_PENDING_FORWARD_DATA`.** Frozen before any forward data exists. The canonical protocol is
> `artifacts/designs/breakout-retest-regime-forward-v1.json`. Its protocol hash is
> `dbd755e4e10dfec34e328682aef5daaf3882979082e2c0d9b51fbd89eb65fce0`. The JSON is authoritative; this file only
> describes it. Any change means a new experiment ID.
>
> Governance record: `artifacts/designs/breakout-retest-regime-forward-v1.governance.json`.
>
> Code:
> - `backtest/regime_forward_protocol.py` (pinned hash, `evaluate`, `decide`, `assert_executable`)
> - `scripts/freeze_regime_forward_protocol.py`
> - `tests/test_regime_forward_protocol.py`

## 1. Hypothesis (confirmatory test of an exploratory observation)

The unchanged baseline is expected to have a higher mean NET R when the SPY SMA50/200 regime is BULLISH than when it
is NON_BULLISH.

The observation being tested comes from the exploratory P1 diagnostic `regime-dependence-v1`:

| P1 regime | n | mean NET R |
|---|---|---|
| BULLISH | 142 | +0.540 |
| NON_BULLISH | 72 | about −0.02 |

P2 could not test it: only 13 NON_BULLISH trades. No causal claim is made.

## 2. Frozen regime definition

- **BULLISH:** prior close > SMA200 **and** SMA50 > SMA200.
- **NON_BULLISH:** every other labeled case.
- Only sessions **strictly before** the entry session are used. The entry/signal session's close is excluded.
- Implementation: `backtest.regime_dependence.trend_label`, unchanged; its LF SHA-256 is pinned in the protocol.
- An UNLABELED trade (fewer than 200 prior closes, or a NaN) means `INTEGRITY_FAILURE`.
- The strategy is **not** filtered by regime.

The following are prohibited:
- changing the SMA periods;
- EMA, volatility, RSI, MACD or ADX regimes;
- moving any threshold;
- choosing a "best regime";
- regime-specific stops, targets or sizing.

## 3. Strategy, data and identity hashes

| Item | Value |
|---|---|
| Strategy | `generate_breakout_retest_signals` with default arguments; the baseline NET path (5+5 bps); `PortfolioConfig` defaults; fill at the signal-bar close |
| Strategy SHA (last change) | `f5470b13142d8d48d12cc609ea925c6e11566018` |
| Parameter hash | `38c35e08521d46c548cb2f056ac4203981d457e942d0ab123ad8978d3026489b` |
| Universe hash (25 tickers) | `10689b63e6bd2d5a087f6c8bc6134cd1a175aad335cb5490b120e160012ed2c1` |
| Regime definition hash | `c4f77361eff45f30fa4d4cb8966702f55fbb9c3f5229a2f6ebcd3e5b8fd37f47` |
| Regime implementation (LF SHA-256) | `3429b0cb6565ea1b8374599d806ca8c826e19668b22c33a4e92d0386a5acf429` |
| Data | Alpaca SIP 1Day `bars_all`, one manifest-verified write-once snapshot covering 2024-11-18 to 2030-11-26 (504 lookback sessions plus the window), 25 tickers + SPY |

## 4. Window (outcome-independent)

The window is the **1008 XNYS sessions from 2026-11-23 to 2030-11-26**. It starts at the first session after the
freeze date.

How the length was chosen:
- The pooled pre-existing NON_BULLISH trade rate is (72 + 13) / (1762 + 856) = 0.0325 per session. This uses regime
  counts only, never outcomes.
- 30 trades at that rate need 924 sessions.
- Rounded up to whole 252-session years, that gives 1008 sessions.
- The pre-registered expectation is 15–41 NON_BULLISH trades. An INCONCLUSIVE result is possible.

Acquisition rules:
- Data are acquired **once, after 2030-11-26 16:15 America/New_York**.
- Nothing is acquired or inspected in between.

## 5. Metric and decision rule (first match wins)

The primary metric is Δ = mean NET R(BULLISH) − mean NET R(NON_BULLISH).

Δ gets a 95% percentile bootstrap interval:
- 10,000 resamples;
- the two groups are resampled independently;
- seed `breakout-retest-regime-forward-v1:delta`.

Decision rules, applied in order:

1. **`INTEGRITY_FAILURE`** if any of these is found: lookahead, contamination, a protocol or baseline change, a
   provenance problem, outcome leakage, or any UNLABELED trade.
2. **`INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE`** if n(BULLISH) < 30 or n(NON_BULLISH) < 30.
3. **`REGIME_DEPENDENCE_SUPPORTED`** if Δ > 0 and the Δ CI lower bound > 0.
4. **`REGIME_DEPENDENCE_NOT_SUPPORTED`** otherwise.

Secondary metrics are descriptive only and never change the label:
- per regime: n, mean (with CI), median, p25/p75, win and loss rates, total;
- year × regime;
- cumulative mean and Δ, computed once at the end;
- regime frequency.

## 6. Governance

Every documented seal ends before the earliest acquisition time:

| Seal | Ends |
|---|---|
| `fwd-gate2` | 2026-12-09 |
| v2.1 forward window | 2027-01-07 |
| DAY-22 252-session lockdown | 2027-10-08 |

This protocol was frozen before any forward observation. It acquires no data inside those seals, so it does not
violate DAY-22 §3.2(4).

`assert_executable` re-checks all of the following before any run:
- the pinned hash;
- the time;
- the seals;
- the frozen file hashes.

## 7. Limitations

- Survivorship / hindsight universe.
- The NON_BULLISH sample may stay below 30.
- Daily bars only.
- Regime overlaps with calendar time.
- The two-sample interval is descriptive.
- No causal identification.
