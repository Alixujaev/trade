# Next-open entry experiment run `next-open-v1_20261119T223000Z` (next-open-v1)

Spec: `docs/next-open-entry-experiment-spec-2026-11-20.md`. Machine summary; the interpreted report is `docs/next-open-entry-experiment-report-2026-11-20.md`.

**Decision (spec §7): `PASS`** — integrity_ok=True; threshold mean net R > 0.05 in both segments; P1 = 0.3878, P2 = 0.4615

| Segment | Side | Trades | Win % | Mean gross R | Mean net R | Net R CI95 | Return % | CAGR % | Max DD % |
|---|---|---|---|---|---|---|---|---|---|
| P1 | baseline | 214 | 46.73 | 0.387 | 0.351 | [0.156, 0.549] | 83.64 | 9.09 | 28.04 |
| P1 | experiment | 222 | 46.85 | 0.425 | 0.388 | [0.172, 0.607] | 108.40 | 11.08 | 23.94 |
| P2 | baseline | 142 | 51.41 | 0.516 | 0.480 | [0.233, 0.726] | 91.15 | 20.92 | 12.05 |
| P2 | experiment | 148 | 51.35 | 0.497 | 0.461 | [0.224, 0.701] | 76.86 | 18.19 | 11.42 |
