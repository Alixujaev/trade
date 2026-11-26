"""execution/: broker-independent execution core for Breakout-Retest (Execution Core v1).

Implements only what the frozen contracts define without a broker decision:
- docs/specs/breakout-retest-live-execution-boundary-v1.json (OIM-01): identity, state model, commit points A/B/C,
  restart rules;
- docs/specs/breakout-retest-live-execution-order-policy-v1.json (LX-01): BUY / MARKET / AT_THE_OPENING / D+1,
  no extended hours, no persistence, signal invalid once the D+1 open has occurred;
- docs/specs/breakout-retest-live-execution-broker-policy-v1.json (LX-12): whole-share quantities, never rounded.

There is NO broker adapter, NO network code and NO order endpoint in this package. `fake_broker.FakeBroker` is a
deterministic test double. Broker-specific behavior (cutoff LX-12.1, order-id mapping LX-07, reconciliation LX-08,
interface LX-14) is behind the `broker.BrokerPort` / `broker.SubmissionGuard` protocols and is not implemented.
"""
