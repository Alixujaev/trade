"""execution/states.py: the OIM-01 order state model, copied exactly from the canonical JSON.

Source: docs/specs/breakout-retest-live-execution-boundary-v1.json `state_model` (states, transitions, terminal).
tests/test_live_execution_specs_v1.py parses the JSON and fails if this table drifts from it.

Not a transition here: the JSON branch "ORDER_SUBMISSION_UNKNOWN -> (no order found: policy LX-07)". LX-07 is OPEN,
so that branch has no target state and any attempt to leave ORDER_SUBMISSION_UNKNOWN other than to
ORDER_ACKNOWLEDGED / REJECTED fails closed.

KNOWN CONTRACT DISCREPANCY (unresolved, deferred to LX-07; neither spec is modified): the order policy
(breakout-retest-live-execution-order-policy-v1.json, LX-01.5 "ORDER_SUBMISSION_UNKNOWN across the cutoff") says
"not found after the cutoff -> SIGNAL_EXPIRED", but the boundary transition table above does not list
ORDER_SUBMISSION_UNKNOWN -> SIGNAL_EXPIRED. Until an owner-approved amendment resolves it, that move is refused
(temporary fail-closed behavior; pinned by tests/test_execution_core_v1.py::test_scenario_timeout).
"""

from __future__ import annotations

from enum import Enum


class ExecState(str, Enum):
    SIGNAL_DETECTED = "SIGNAL_DETECTED"                    # commit point A
    SIGNAL_NOT_ADMITTED = "SIGNAL_NOT_ADMITTED"
    SIGNAL_EXPIRED = "SIGNAL_EXPIRED"
    ORDER_SUBMISSION_PENDING = "ORDER_SUBMISSION_PENDING"  # commit point B
    ORDER_SUBMITTED = "ORDER_SUBMITTED"
    ORDER_SUBMISSION_UNKNOWN = "ORDER_SUBMISSION_UNKNOWN"
    ORDER_ACKNOWLEDGED = "ORDER_ACKNOWLEDGED"              # commit point C
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


S = ExecState

INITIAL_STATE: ExecState = S.SIGNAL_DETECTED

TRANSITIONS: dict[ExecState, frozenset[ExecState]] = {
    S.SIGNAL_DETECTED: frozenset({S.SIGNAL_NOT_ADMITTED, S.SIGNAL_EXPIRED, S.ORDER_SUBMISSION_PENDING}),
    S.ORDER_SUBMISSION_PENDING: frozenset({S.ORDER_SUBMITTED}),
    S.ORDER_SUBMITTED: frozenset({S.ORDER_ACKNOWLEDGED, S.REJECTED, S.ORDER_SUBMISSION_UNKNOWN}),
    S.ORDER_SUBMISSION_UNKNOWN: frozenset({S.ORDER_ACKNOWLEDGED, S.REJECTED}),
    S.ORDER_ACKNOWLEDGED: frozenset({S.PARTIALLY_FILLED, S.FILLED, S.REJECTED, S.CANCELLED, S.EXPIRED}),
    S.PARTIALLY_FILLED: frozenset({S.FILLED, S.CANCELLED, S.EXPIRED}),
}

TERMINAL: frozenset[ExecState] = frozenset(
    {S.SIGNAL_NOT_ADMITTED, S.SIGNAL_EXPIRED, S.FILLED, S.REJECTED, S.CANCELLED, S.EXPIRED}
)

# restart_contract: these states require reconciliation with the broker by execution_key before any further action
# (mechanism LX-07 / LX-08, OPEN). SIGNAL_DETECTED simply resumes; terminal states never re-enter.
RECONCILE_BEFORE_ANY_ACTION: frozenset[ExecState] = frozenset(
    {S.ORDER_SUBMISSION_PENDING, S.ORDER_SUBMITTED, S.ORDER_SUBMISSION_UNKNOWN}
)
RECONCILE_ORDER_STATUS: frozenset[ExecState] = frozenset({S.ORDER_ACKNOWLEDGED, S.PARTIALLY_FILLED})


class InvalidTransition(RuntimeError):
    """A state change outside the canonical OIM-01 transition table: nothing is written."""


def is_terminal(state: ExecState) -> bool:
    return state in TERMINAL


def check_transition(src: ExecState, dst: ExecState) -> None:
    """Raise InvalidTransition unless src -> dst is in the canonical table (terminal states have no exits)."""
    if dst not in TRANSITIONS.get(src, frozenset()):
        raise InvalidTransition(f"{src.value} -> {dst.value} is not a canonical OIM-01 transition")
