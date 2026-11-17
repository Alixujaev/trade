"""thesis/evaluation.py: deterministic aggregate of resolved outcomes.

Scored outcomes are TARGET_HIT, INVALIDATED and EXPIRED. AMBIGUOUS and unresolved outcomes are counted, never scored.
Results do not depend on input order. Win rate is reported only alongside expectancy (mean R) and median R.
"""

from __future__ import annotations

import math
import statistics
from typing import Iterable

from thesis.model import SCORED_STATUSES, Evaluation, Outcome, OutcomeStatus


def _share(k: int, n: int) -> float | None:
    return k / n if n else None


def _mean(v: list[float]) -> float | None:
    return math.fsum(v) / len(v) if v else None


def evaluate(outcomes: Iterable[Outcome]) -> Evaluation:
    outs = sorted(outcomes, key=lambda o: o.thesis_id)
    ids = [o.thesis_id for o in outs]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate thesis_id in outcomes")
    scored = [o for o in outs if o.status in SCORED_STATUSES]
    r = [o.realized_r for o in scored]
    counts = {s.value: 0 for s in OutcomeStatus}
    for o in outs:
        counts[o.status.value] += 1
    n = len(scored)
    return Evaluation(
        n_total=len(outs), n_scored=n, n_ambiguous=counts[OutcomeStatus.AMBIGUOUS.value],
        n_unresolved=counts[OutcomeStatus.MISSING_DATA.value] + counts[OutcomeStatus.INSUFFICIENT_DATA.value],
        status_counts=tuple(sorted(counts.items())),
        win_rate=_share(sum(x > 0 for x in r), n), loss_rate=_share(sum(x < 0 for x in r), n),
        mean_r=_mean(r), median_r=statistics.median(r) if r else None,
        target_hit_rate=_share(counts[OutcomeStatus.TARGET_HIT.value], n),
        invalidation_rate=_share(counts[OutcomeStatus.INVALIDATED.value], n),
        expiry_rate=_share(counts[OutcomeStatus.EXPIRED.value], n),
        mean_mfe_r=_mean([o.mfe_r for o in scored if o.mfe_r is not None]),
        mean_mae_r=_mean([o.mae_r for o in scored if o.mae_r is not None]))
